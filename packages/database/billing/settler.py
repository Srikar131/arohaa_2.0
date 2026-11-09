"""Turns settlement stream entries into journal entries, outside the call loop (ADR-005, FR-17).

A consumer group reads each tenant's ``billing:{<tenant>}:settlements`` stream. One PostgreSQL
transaction writes the journal entry and updates ``call_sessions`` and the reporting balance.
Only after that commits is the stream entry acknowledged and removed. A crash between commit
and acknowledgement redelivers the entry, and the journal's UNIQUE constraint absorbs it.

Run with ``python -m billing.settler`` (see ``billing.runtime`` for the environment it reads).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast
from uuid import UUID

import asyncpg
from pydantic import ValidationError
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import ResponseError

from arohha_contracts.generated.billing_v1 import CallSettlement
from billing.journal import SettlementRejectedError, post_call_settlement
from billing.keyspace import TENANTS_WITH_ACTIVITY_KEY, settlements_key
from billing.runtime import create_platform_pool, create_redis_cluster, load_runtime_config
from billing.scripts import BillingScripts
from billing.wallet import ack_settlement

logger = logging.getLogger(__name__)

GROUP_NAME = "billing-settlers"
DEFAULT_CONSUMER = "settler-1"
DEFAULT_BATCH_SIZE = 100
# A delivered entry that nobody has acknowledged for this long belongs to a dead consumer.
DEFAULT_CLAIM_IDLE_MS = 30_000
POLL_INTERVAL_SECONDS = 1


class Settler:
    def __init__(
        self,
        client: RedisCluster,
        scripts: BillingScripts,
        pool: asyncpg.Pool,
        *,
        consumer_name: str = DEFAULT_CONSUMER,
        batch_size: int = DEFAULT_BATCH_SIZE,
        claim_idle_ms: int = DEFAULT_CLAIM_IDLE_MS,
        after_commit_before_ack: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._scripts = scripts
        self._pool = pool
        self._consumer_name = consumer_name
        self._batch_size = batch_size
        self._claim_idle_ms = claim_idle_ms
        self._after_commit_before_ack = after_commit_before_ack

    async def ensure_group(self, tenant_id: str) -> None:
        try:
            await self._client.xgroup_create(settlements_key(tenant_id), GROUP_NAME, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def _pending_for_this_consumer(self, stream_key: str) -> list[tuple[str, dict[str, str]]]:
        """Entries delivered to this consumer name and not yet acknowledged, for a restart."""
        response: Any = await self._client.xreadgroup(
            GROUP_NAME, self._consumer_name, {stream_key: "0"}, count=self._batch_size
        )
        return _entries_from_xread(response)

    async def _claim_from_dead_consumers(self, stream_key: str) -> list[tuple[str, dict[str, str]]]:
        response: Any = await self._client.xautoclaim(
            stream_key,
            GROUP_NAME,
            self._consumer_name,
            self._claim_idle_ms,
            start_id="0-0",
            count=self._batch_size,
        )
        return [(entry_id, fields) for entry_id, fields in response[1] if fields]

    async def _new_entries(self, stream_key: str) -> list[tuple[str, dict[str, str]]]:
        response: Any = await self._client.xreadgroup(
            GROUP_NAME, self._consumer_name, {stream_key: ">"}, count=self._batch_size
        )
        return _entries_from_xread(response)

    async def settle_tenant(self, tenant_id: str) -> int:
        """Processes every entry currently available for one tenant. Returns how many."""
        stream_key = settlements_key(tenant_id)
        await self.ensure_group(tenant_id)
        entries: list[tuple[str, dict[str, str]]] = []
        entries.extend(await self._pending_for_this_consumer(stream_key))
        entries.extend(await self._claim_from_dead_consumers(stream_key))
        entries.extend(await self._new_entries(stream_key))

        processed = 0
        seen: set[str] = set()
        for entry_id, fields in entries:
            if entry_id in seen:
                continue
            seen.add(entry_id)
            if await self._process_entry(tenant_id, entry_id, fields):
                processed += 1
        return processed

    async def _process_entry(self, tenant_id: str, entry_id: str, fields: dict[str, str]) -> bool:
        raw_event = fields.get("event")
        try:
            if raw_event is None:
                raise ValueError("stream entry has no event field")
            settlement = CallSettlement.model_validate_json(raw_event)
            if settlement.tenant_id != UUID(tenant_id):
                raise ValueError("stream entry belongs to a different tenant")
        except (ValueError, ValidationError):
            # Left unacknowledged on purpose: it stays visible and blocks the true-up, which is
            # safer than guessing. The event body can hold no secrets but is not logged.
            logger.exception("malformed settlement entry %s for tenant %s", entry_id, tenant_id)
            return False

        try:
            async with self._pool.acquire() as conn:
                await post_call_settlement(conn, settlement)
        except SettlementRejectedError:
            logger.exception("settlement refused for entry %s, tenant %s", entry_id, tenant_id)
            return False

        if self._after_commit_before_ack is not None:
            await self._after_commit_before_ack(entry_id)

        await ack_settlement(self._scripts, tenant_id=tenant_id, group=GROUP_NAME, entry_id=entry_id)
        return True

    async def run_once(self) -> int:
        tenants = cast("set[str]", await self._client.smembers(TENANTS_WITH_ACTIVITY_KEY))
        processed = 0
        for tenant_id in sorted(tenants):
            try:
                processed += await self.settle_tenant(tenant_id)
            except Exception:
                # PostgreSQL may be down: entries wait in the stream (ADR-005).
                logger.exception("settlement pass failed for tenant %s", tenant_id)
        return processed

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=POLL_INTERVAL_SECONDS)
            except TimeoutError:
                continue


def _entries_from_xread(response: Any) -> list[tuple[str, dict[str, str]]]:
    """Flattens the XREADGROUP reply for a single stream."""
    if not response:
        return []
    entries: list[tuple[str, dict[str, str]]] = []
    for _stream, stream_entries in response:
        entries.extend(stream_entries)
    return entries


async def _main() -> None:
    config = load_runtime_config()
    client = create_redis_cluster(config)
    await client.initialize()
    pool = await create_platform_pool(config)
    try:
        settler = Settler(client, BillingScripts(client), pool)
        await settler.run_forever(asyncio.Event())
    finally:
        await pool.close()
        await client.aclose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())
