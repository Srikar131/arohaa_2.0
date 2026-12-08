"""Two-lane high-concurrency lead dialer (FR-47).

Lane 1 — Realtime Speed-to-Lead (``<30s`` SLA, target ``<5s``):
  Woken immediately by Redis stream ``arohha:leads:due`` (with a 0.5 s Postgres fallback sweep)
  and claims a batch of due lead-inbox rows using ``FOR UPDATE OF d SKIP LOCKED``.

Lane 2 — Bulk Campaign Pacer:
  Claims due rows from running non-inbox campaigns (``NOT c.is_lead_inbox``) up to available
  worker capacity, paced by ``TrunkManager`` CPS limits.

Compliance before dialing:
  * Calling hours: 09:00-21:00 India time.
  * Pre-dial opt-out / DNC guard: skips any number marked ``do_not_call = TRUE`` in
    ``customer_memory`` and records it as ``COMPLIANCE_BLOCKED``.
  * Unanswered leads retry up to 3 attempts (10 minutes apart).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Final

import asyncpg
from phone_calls import DialRefusedError, Lead, PhoneCalls, within_calling_hours
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import RedisError

logger = logging.getLogger("leads")

POLL_SECONDS: Final = 0.5
BULK_POLL_EVERY: Final = 1
MAX_ATTEMPTS: Final = 3
RETRY_AFTER: Final = "10 minutes"
LEAD_STREAM_KEY: Final = "{arohha:leads}:due"
_STUCK_AFTER: Final = "15 minutes"
_SWEEP_EVERY: Final = 60

# Pre-dial opt-out sweep: mark any due lead whose number is in customer_memory with do_not_call=TRUE.
_BLOCK_DNC_SQL: Final = """
    UPDATE campaign_leads AS l
    SET status = 'COMPLIANCE_BLOCKED'
    FROM customer_memory AS m
    WHERE l.tenant_id = m.tenant_id
      AND l.phone_e164 = m.phone_e164
      AND m.do_not_call IS TRUE
      AND m.pii_erased_at IS NULL
      AND l.status = 'PENDING'
      AND l.next_attempt_at <= NOW()
      AND l.pii_erased_at IS NULL
"""

_CLAIM_LANE_SQL: Final = """
    WITH picked AS (
        SELECT d.lead_id, COALESCE(d.agent_id, c.agent_id) AS agent_id,
               c.is_lead_inbox, c.name AS campaign_name
        FROM campaign_leads AS d
        JOIN campaigns AS c ON c.campaign_id = d.campaign_id
        WHERE d.status = 'PENDING'
          AND d.next_attempt_at <= NOW()
          AND d.pii_erased_at IS NULL
          AND c.is_lead_inbox = $1
          AND c.status = 'RUNNING'
          AND (c.calling_window = 'ANYTIME_24X7' OR $3::boolean)
          AND NOT EXISTS (
              SELECT 1 FROM customer_memory AS m
              WHERE m.tenant_id = d.tenant_id
                AND m.phone_e164 = d.phone_e164
                AND m.do_not_call IS TRUE
                AND m.pii_erased_at IS NULL
          )
        ORDER BY d.next_attempt_at
        LIMIT $2
        FOR UPDATE OF d SKIP LOCKED
    )
    UPDATE campaign_leads AS l
    SET status = 'DIALLED', attempts = l.attempts + 1, last_attempt_at = NOW()
    FROM picked
    WHERE l.lead_id = picked.lead_id
    RETURNING l.lead_id, l.tenant_id, l.phone_e164, l.customer_name, l.source,
              l.dynamic_session_facts->>'note' AS note, l.attempts, picked.agent_id,
              picked.is_lead_inbox, picked.campaign_name
"""


class LeadDialer:
    """Two-lane concurrent dialer: priority <30s lead inbox + paced bulk campaigns."""

    def __init__(
        self,
        platform_database_url: str,
        phone: PhoneCalls,
        *,
        max_concurrent_calls: int = 2,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> None:
        self._url = platform_database_url
        self._phone = phone
        self._max_concurrent = max(1, max_concurrent_calls)
        self._redis_url = redis_cluster_url
        self._redis_remap_host = redis_remap_host
        self._connection: asyncpg.Connection | None = None
        self._redis: RedisCluster | None = None
        self._last_stream_id = "$"
        self._calls: set[asyncio.Task[None]] = set()
        self._wakeup = asyncio.Event()

    async def _database(self) -> asyncpg.Connection:
        if self._connection is None or self._connection.is_closed():
            self._connection = await asyncpg.connect(self._url, timeout=10)
        return self._connection

    async def _get_redis(self) -> RedisCluster | None:
        if not self._redis_url:
            return None
        if self._redis is None:
            kwargs: dict[str, Any] = {"decode_responses": True}
            if self._redis_remap_host:
                from billing.runtime import RuntimeConfig, create_redis_cluster

                cfg = RuntimeConfig(
                    database_url=self._url,
                    redis_url=self._redis_url,
                    remap_host=self._redis_remap_host,
                )
                client = create_redis_cluster(cfg)
            else:
                client = RedisCluster.from_url(self._redis_url, **kwargs)
            await client.initialize()
            self._redis = client
        return self._redis

    def available_slots(self) -> int:
        return max(0, self._max_concurrent - len(self._calls))

    async def _sweep_dnc_and_stuck(self) -> None:
        conn = await self._database()
        await conn.execute(_BLOCK_DNC_SQL)
        await conn.execute(
            f"""
            UPDATE campaign_leads
            SET status = CASE WHEN attempts >= $1 THEN 'FAILED' ELSE 'PENDING' END,
                next_attempt_at = NOW() + INTERVAL '{RETRY_AFTER}'
            WHERE status = 'DIALLED' AND last_attempt_at < NOW() - INTERVAL '{_STUCK_AFTER}'
            """,  # noqa: S608 - constant intervals above
            MAX_ATTEMPTS,
        )

    async def _claim_batch(self, *, inbox_only: bool, limit: int, in_trai_window: bool = True) -> list[Lead]:
        if limit <= 0:
            return []
        rows = await (await self._database()).fetch(_CLAIM_LANE_SQL, inbox_only, limit, in_trai_window)
        return [
            Lead(
                lead_id=uuid.UUID(str(row["lead_id"])),
                tenant_id=uuid.UUID(str(row["tenant_id"])),
                phone_e164=str(row["phone_e164"]),
                name=row["customer_name"],
                source=row["source"],
                note=row["note"],
                agent_id=uuid.UUID(str(row["agent_id"])) if row.get("agent_id") else None,
                is_bulk_campaign=not bool(row.get("is_lead_inbox", True)),
                campaign_name=str(row["campaign_name"]) if row.get("campaign_name") else None,
            )
            for row in rows
        ]

    async def _record(self, lead: Lead, outcome: str, call_id: uuid.UUID | None = None) -> None:
        """Write what became of one attempt. ``outcome`` is ANSWERED, NOT_ANSWERED or FAILED."""
        try:
            connection = await asyncpg.connect(self._url, timeout=10)
            try:
                if outcome == "ANSWERED":
                    await connection.execute(
                        """
                        UPDATE campaign_leads
                        SET status = 'ANSWERED',
                            call_id = (SELECT c.call_id FROM call_sessions AS c WHERE c.call_id = $2)
                        WHERE lead_id = $1
                        """,
                        lead.lead_id,
                        call_id,
                    )
                else:
                    await connection.execute(
                        f"""
                        UPDATE campaign_leads
                        SET status = CASE WHEN attempts >= $2 THEN $3::varchar ELSE 'PENDING' END,
                            next_attempt_at = NOW() + INTERVAL '{RETRY_AFTER}'
                        WHERE lead_id = $1
                        """,  # noqa: S608 - constant interval above
                        lead.lead_id,
                        MAX_ATTEMPTS,
                        outcome,
                    )
            finally:
                await connection.close()
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.error("the outcome of lead %s was not saved: %s", lead.lead_id, type(error).__name__)

    async def _call(self, lead: Lead) -> None:
        started = asyncio.get_running_loop().time()
        try:
            call_id = await self._phone.call_lead(lead)
        except DialRefusedError as error:
            logger.info("lead %s was not reached: %s", lead.lead_id, error)
            await self._record(lead, "NOT_ANSWERED")
        except Exception:
            logger.exception("the call to lead %s failed", lead.lead_id)
            await self._record(lead, "FAILED")
        else:
            seconds = round(asyncio.get_running_loop().time() - started)
            logger.info("lead %s was called, %d s from ring to end", lead.lead_id, seconds)
            await self._record(lead, "ANSWERED", call_id)
        finally:
            self._wakeup.set()

    def _dispatch(self, leads: list[Lead]) -> None:
        for lead in leads:
            task = asyncio.create_task(self._call(lead))
            self._calls.add(task)
            task.add_done_callback(self._calls.discard)

    async def _watch_stream(self) -> None:
        """Listen to Redis lead wakeup stream so new leads fire immediately (<100 ms)."""
        while True:
            try:
                redis = await self._get_redis()
                if redis is None:
                    return
                response: Any = await redis.xread(
                    {LEAD_STREAM_KEY: self._last_stream_id}, count=32, block=2000
                )
                if isinstance(response, dict):
                    for entries in response.values():
                        for entry in entries:
                            if isinstance(entry, (list, tuple)) and entry:
                                self._last_stream_id = str(entry[0])
                    self._wakeup.set()
                elif isinstance(response, list):
                    for stream_item in response:
                        if isinstance(stream_item, (list, tuple)) and len(stream_item) >= 2:
                            for entry in stream_item[1]:
                                if isinstance(entry, (list, tuple)) and entry:
                                    self._last_stream_id = str(entry[0])
                    self._wakeup.set()
            except asyncio.CancelledError:
                raise
            except (RedisError, OSError, TimeoutError):
                await asyncio.sleep(2.0)

    async def run(self) -> None:
        watcher: asyncio.Task[None] | None = None
        if self._redis_url:
            watcher = asyncio.create_task(self._watch_stream())
        tick = 0
        try:
            while True:
                self._wakeup.clear()
                try:
                    if tick % _SWEEP_EVERY == 0:
                        await self._sweep_dnc_and_stuck()
                    ready = self._phone.can_dial and not self._phone.busy and self.available_slots() > 0
                    if ready:
                        in_trai_window = within_calling_hours(datetime.now(timezone.utc))  # noqa: UP017
                        # Lane 1: Priority <30s Speed-to-Lead Inbox
                        slots = self.available_slots()
                        inbox_leads = await self._claim_batch(
                            inbox_only=True, limit=slots, in_trai_window=in_trai_window
                        )
                        if inbox_leads:
                            self._dispatch(inbox_leads)
                        # Lane 2: Bulk Campaign Pacer (uses remaining capacity)
                        remaining = self.available_slots()
                        if remaining > 0 and tick % BULK_POLL_EVERY == 0:
                            bulk_leads = await self._claim_batch(
                                inbox_only=False, limit=remaining, in_trai_window=in_trai_window
                            )
                            if bulk_leads:
                                self._dispatch(bulk_leads)
                    tick += 1
                except (asyncpg.PostgresError, OSError, TimeoutError) as error:
                    logger.warning("the lead queue could not be read: %s", type(error).__name__)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wakeup.wait(), timeout=POLL_SECONDS)
        finally:
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)

    async def aclose(self) -> None:
        for task in list(self._calls):
            task.cancel()
        await asyncio.gather(*self._calls, return_exceptions=True)
        if self._connection is not None and not self._connection.is_closed():
            await self._connection.close()
        if self._redis is not None:
            await self._redis.aclose()
