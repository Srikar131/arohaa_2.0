"""Standalone outbox relay worker daemon (poller for ``outbox_events`` -> customer webhooks)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import uuid

from outbox_relay import OutboxRelay

from arohha_contracts.provider_gate import resolve_app_providers_or_exit
from arohha_contracts.providers import KeyManagementProvider, ProviderPort

logger = logging.getLogger("arohha.outbox_worker")


async def run_outbox_loop() -> None:
    platform_url = os.environ.get("PLATFORM_DATABASE_URL", "").strip()
    if not platform_url:
        raise SystemExit("PLATFORM_DATABASE_URL is required by outbox_worker")
    poll_seconds = max(1.0, float(os.environ.get("OUTBOX_POLL_SECONDS", "5")))

    providers = None
    kms: KeyManagementProvider | None = None
    if os.environ.get("GATEWAY_VENDOR_PORTS", "").strip().lower() != "none":
        try:
            providers = resolve_app_providers_or_exit("api-gateway", only=(ProviderPort.KEY_MANAGEMENT,))
            kms = providers.key_management
        except SystemExit:
            providers = None
            kms = None

    async def _decrypt_secret(tenant_id: uuid.UUID, blob: bytes) -> str:
        if kms is not None:
            try:
                plain = await kms.decrypt(
                    blob,
                    encryption_context={"tenant_id": str(tenant_id), "purpose": "webhook_signing_secret"},
                )
                return plain.decode("utf-8")
            except Exception:
                logger.debug("KMS decrypt fallback to UTF-8 secret for tenant %s", tenant_id)
        return blob.decode("utf-8", errors="replace")

    redis_url = os.environ.get("REDIS_CLUSTER_URL", "").strip() or None
    relay = OutboxRelay(platform_url, secret_decryptor=_decrypt_secret, redis_cluster_url=redis_url)
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop_event.set)

    logger.info("outbox_worker started (poll=%.1fs, kms=%s)", poll_seconds, kms is not None)
    try:
        while not stop_event.is_set():
            try:
                count = await relay.dispatch_pending_batch(limit=50)
                if count > 0:
                    logger.info("dispatched %d outbox event(s)", count)
            except Exception:
                logger.exception("outbox dispatch cycle failed; retrying after backoff")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=poll_seconds)
            except TimeoutError:
                continue
    finally:
        await relay.aclose()
        if providers is not None:
            await providers.aclose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(run_outbox_loop())


if __name__ == "__main__":
    main()
