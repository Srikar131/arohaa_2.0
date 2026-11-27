"""SSRF-safe transactional outbox relay delivering signed customer webhooks."""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import sys
import time
import urllib.parse
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import asyncpg
from providers.gcp_auth import HttpJsonResponse, http_request

logger = logging.getLogger("outbox-relay")

_DB_PKG = Path(__file__).resolve().parents[2] / "packages" / "database"


def _ensure_db_on_path() -> None:
    if _DB_PKG.is_dir() and str(_DB_PKG) not in sys.path:
        sys.path.insert(0, str(_DB_PKG))


class UnsafeWebhookTargetError(ValueError):
    """Raised when a webhook target violates HTTPS or private-IP SSRF guards."""


async def validate_webhook_url_safe(url: str) -> None:
    """Enforce HTTPS and reject loopback, link-local, or RFC1918 targets."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise UnsafeWebhookTargetError("webhook URL must use https:// with a valid host")
    hostname = parsed.hostname.lower()
    if hostname in {"localhost", "metadata.google.internal"}:
        raise UnsafeWebhookTargetError(f"forbidden webhook host: {hostname}")

    def _resolve() -> list[str]:
        infos = socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM)
        return [str(item[4][0]) for item in infos]

    try:
        ips = await asyncio.to_thread(_resolve)
    except OSError as err:
        raise UnsafeWebhookTargetError(f"unable to resolve webhook host {hostname!r}") from err
    if not ips:
        raise UnsafeWebhookTargetError(f"no DNS results for webhook host {hostname!r}")
    for ip_str in ips:
        addr = ipaddress.ip_address(ip_str)
        if not addr.is_global or addr.is_multicast or addr.is_unspecified:
            raise UnsafeWebhookTargetError(f"webhook host {hostname!r} resolved to non-public IP {ip_str}")


def sign_outbox_payload(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute ``X-Arohha-Signature`` as ``v1=<hmac_sha256(secret, f'{timestamp}.{body}')>``."""
    signed_input = f"{timestamp}.".encode() + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_input, hashlib.sha256).hexdigest()
    return f"v1={digest}"


class OutboxRelay:
    """Polls ``outbox_events`` as ``arohha_platform`` and delivers signed customer webhooks."""

    def __init__(
        self,
        platform_database_url: str,
        *,
        transport: Callable[..., Any] | None = None,
        secret_decryptor: Callable[[uuid.UUID, bytes], Any] | None = None,
        redis_cluster_url: str | None = None,
    ) -> None:
        self._database_url = platform_database_url
        self._transport = transport or http_request
        self._secret_decryptor = secret_decryptor
        self._redis_cluster_url = redis_cluster_url
        self._pool: asyncpg.Pool | None = None
        self._redis_client: Any = None
        self._billing_scripts: Any = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=4)
        return self._pool

    async def _get_redis_scripts(self) -> tuple[Any, Any]:
        if self._redis_client is None or self._billing_scripts is None:
            _ensure_db_on_path()
            from billing.runtime import RuntimeConfig, create_redis_cluster
            from billing.scripts import BillingScripts

            assert self._redis_cluster_url is not None
            client = create_redis_cluster(
                RuntimeConfig(
                    database_url=self._database_url,
                    redis_url=self._redis_cluster_url,
                    remap_host=None,
                )
            )
            await client.initialize()
            self._redis_client = client
            self._billing_scripts = BillingScripts(client)
        return self._redis_client, self._billing_scripts

    async def _decode_secret(self, tenant_id: uuid.UUID, raw: bytes) -> str:
        if self._secret_decryptor is not None:
            result = await self._secret_decryptor(tenant_id, bytes(raw))
            return str(result)
        return bytes(raw).decode("utf-8", errors="replace")

    async def dispatch_pending_batch(self, *, limit: int = 50) -> int:
        """Deliver one batch of pending webhook/billing outbox events. Returns count processed."""
        pool = await self._get_pool()
        processed = 0
        query = (
            "SELECT event_id, tenant_id, event_type, payload, attempts, max_attempts "
            "FROM outbox_events "
            "WHERE status = 'PENDING' AND next_attempt_at <= NOW() "
            "ORDER BY next_attempt_at ASC LIMIT $1"
            if self._redis_cluster_url
            else "SELECT event_id, tenant_id, event_type, payload, attempts, max_attempts "
            "FROM outbox_events "
            "WHERE status = 'PENDING' AND event_type <> 'WALLET_CREDIT' AND next_attempt_at <= NOW() "
            "ORDER BY next_attempt_at ASC LIMIT $1"
        )
        async with pool.acquire() as conn:
            events = await conn.fetch(query, limit)
            for ev in events:
                processed += 1
                tenant_id: uuid.UUID = ev["tenant_id"]
                event_id: uuid.UUID = ev["event_id"]
                event_type = str(ev["event_type"])
                if event_type == "WALLET_CREDIT":
                    if self._redis_cluster_url:
                        _ensure_db_on_path()
                        from billing.rebuild import rebuild_wallet
                        from billing.relay import deliver_wallet_credit

                        try:
                            redis_client, scripts = await self._get_redis_scripts()
                            status_res = await deliver_wallet_credit(scripts, conn, tenant_id, event_id)
                            if status_res == "RETRY":
                                rebuilt = await rebuild_wallet(redis_client, scripts, conn, tenant_id)
                                if rebuilt.status in ("LOADED", "ALREADY_LOADED"):
                                    await conn.execute(
                                        "UPDATE outbox_events "
                                        "SET status = 'DELIVERED', delivered_at = NOW(), last_error = NULL "
                                        "WHERE event_id = $1",
                                        event_id,
                                    )
                        except Exception as exc:
                            logger.warning(
                                "WALLET_CREDIT sync failed for tenant %s event %s: %s: %s",
                                tenant_id,
                                event_id,
                                type(exc).__name__,
                                exc,
                            )
                    continue
                raw_payload = ev["payload"]
                payload_dict: Mapping[str, Any] = (
                    json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
                )
                endpoints = await conn.fetch(
                    "SELECT webhook_endpoint_id, url, events, signing_secret_encrypted "
                    "FROM webhook_endpoints "
                    "WHERE tenant_id = $1 AND is_active = TRUE AND disabled_at IS NULL",
                    tenant_id,
                )
                matching = [ep for ep in endpoints if not ep["events"] or event_type in ep["events"]]
                if not matching:
                    await conn.execute(
                        "UPDATE outbox_events SET status = 'DELIVERED', delivered_at = NOW() "
                        "WHERE event_id = $1",
                        event_id,
                    )
                    continue

                attempt_num = int(ev["attempts"]) + 1
                all_ok = True
                last_err: str | None = None
                body_bytes = json.dumps(
                    {"event_id": str(event_id), "event_type": event_type, "data": payload_dict},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")

                for ep in matching:
                    endpoint_id: uuid.UUID = ep["webhook_endpoint_id"]
                    url = str(ep["url"])
                    ts = int(dt.datetime.now(dt.UTC).timestamp())
                    started = time.perf_counter()
                    status_code: int | None = None
                    err_text: str | None = None
                    delivered_at: dt.datetime | None = None
                    try:
                        await validate_webhook_url_safe(url)
                        secret = await self._decode_secret(tenant_id, ep["signing_secret_encrypted"])
                        sig = sign_outbox_payload(secret, ts, body_bytes)
                        resp: HttpJsonResponse = await self._transport(
                            "POST",
                            url,
                            headers={
                                "Content-Type": "application/json",
                                "X-Arohha-Event": event_type,
                                "X-Arohha-Event-Id": str(event_id),
                                "X-Arohha-Timestamp": str(ts),
                                "X-Arohha-Signature": sig,
                            },
                            body=body_bytes,
                            timeout_seconds=10.0,
                        )
                        status_code = resp.status
                        if 200 <= resp.status < 300:
                            delivered_at = dt.datetime.now(dt.UTC)
                        else:
                            all_ok = False
                            err_text = f"HTTP {resp.status}"
                            last_err = err_text
                    except Exception as exc:
                        all_ok = False
                        err_text = str(exc)[:500]
                        last_err = err_text

                    latency_ms = int((time.perf_counter() - started) * 1000)
                    await conn.execute(
                        "INSERT INTO webhook_deliveries "
                        "(tenant_id, webhook_endpoint_id, event_id, attempt, signature_timestamp, "
                        "response_status, latency_ms, error, delivered_at) "
                        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                        "ON CONFLICT (webhook_endpoint_id, event_id, attempt) DO NOTHING",
                        tenant_id,
                        endpoint_id,
                        event_id,
                        attempt_num,
                        ts,
                        status_code,
                        latency_ms,
                        err_text,
                        delivered_at,
                    )

                if all_ok:
                    await conn.execute(
                        "UPDATE outbox_events SET status = 'DELIVERED', attempts = $2, "
                        "  delivered_at = NOW(), last_error = NULL "
                        "WHERE event_id = $1",
                        event_id,
                        attempt_num,
                    )
                else:
                    max_attempts = int(ev["max_attempts"])
                    if attempt_num >= max_attempts:
                        await conn.execute(
                            "UPDATE outbox_events SET status = 'FAILED', attempts = $2, last_error = $3 "
                            "WHERE event_id = $1",
                            event_id,
                            attempt_num,
                            last_err,
                        )
                    else:
                        backoff_sec = min(3600, 30 * (2 ** (attempt_num - 1)))
                        next_at = dt.datetime.now(dt.UTC) + dt.timedelta(seconds=backoff_sec)
                        await conn.execute(
                            "UPDATE outbox_events SET attempts = $2, next_attempt_at = $3, last_error = $4 "
                            "WHERE event_id = $1",
                            event_id,
                            attempt_num,
                            next_at,
                            last_err,
                        )
        return processed

    async def aclose(self) -> None:
        client, self._redis_client = self._redis_client, None
        if client is not None:
            await client.aclose()
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()
