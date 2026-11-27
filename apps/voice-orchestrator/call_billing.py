"""Meters one call in 30-second pulses (FR-17, ADR-005). ₹6.00 a minute is 300 paise a pulse.

What a call does with money:

* Once the call is answered, pulse 1 is reserved from the tenant's live balance in Redis. If the
  balance cannot cover it, the call is not taken: no model and no voice are started.
* Pulses 2, 3, ... are reserved 5 seconds before each 30-second boundary (25 s, 55 s, 85 s).
  If one cannot be reserved, the agent says one closing sentence and the call ends.
* At the end ``settle_call`` returns the pulses that never started and hands the call to the
  settler, which writes the journal entry outside the call (``billing.settler``).

Two rules decide what happens when our own systems fail. A call that cannot be metered at its
start is not taken. A call that is already metered is never cut off because Redis or the database
stumbled: the worker keeps its own count and settles through the database directly.

The call row exists before the first reservation, and the worker reserves on the schedule above
and never ahead of it. The balance rebuild after a Redis loss relies on both (ADR-005).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import sys
import time as time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Final

_DB_DIR = Path(__file__).resolve().parents[2] / "packages" / "database"
if _DB_DIR.is_dir() and str(_DB_DIR) not in sys.path:
    sys.path.insert(0, str(_DB_DIR))

import asyncpg  # noqa: E402
from billing.journal import settle_direct  # noqa: E402
from billing.money import PULSE_SECONDS, RENEWAL_LEAD_SECONDS  # noqa: E402
from billing.rebuild import rebuild_wallet  # noqa: E402
from billing.relay import deliver_wallet_credit  # noqa: E402
from billing.runtime import RuntimeConfig, create_redis_cluster  # noqa: E402
from billing.scripts import BillingScripts  # noqa: E402
from billing.wallet import (  # noqa: E402
    BillingMode,
    heartbeat,
    register_tenant_activity,
    reserve_pulse,
    settle_call,
)
from redis.asyncio.cluster import RedisCluster  # noqa: E402
from redis.exceptions import RedisError  # noqa: E402

logger = logging.getLogger("billing")

# How often the worker tells Redis the call is alive. The reconciler treats a call as abandoned
# after 45 seconds of silence.
HEARTBEAT_SECONDS: Final = 10.0
# After a failed renewal the call may run to the end of the pulse it has paid for, plus up to
# five seconds so the closing sentence is not cut off (ADR-005). The renewal is tried five
# seconds before the boundary, so the closing has ten seconds in all.
LOW_BALANCE_CLOSE_SECONDS: Final = float(RENEWAL_LEAD_SECONDS + 5)
_RETRY_SECONDS: Final = 2.0
_REBUILD_TRIES: Final = 3
_POOL_MAX_SIZE: Final = 4
_FAILURES: Final = (RedisError, asyncpg.PostgresError, OSError, TimeoutError)


class BillingUnavailableError(RuntimeError):
    """The call cannot be metered right now. It is a fault of ours, not an empty wallet."""


class Billing:
    """The worker's connections to the live balance and the ledger, shared by its calls."""

    def __init__(
        self, redis_url: str, remap_host: str | None, platform_database_url: str, worker_address: str
    ) -> None:
        self._config = RuntimeConfig(
            database_url=platform_database_url, redis_url=redis_url, remap_host=remap_host
        )
        self.worker_address = worker_address
        self._client: RedisCluster | None = None
        self._scripts: BillingScripts | None = None
        self._pool: asyncpg.Pool | None = None
        self._opening = asyncio.Lock()

    async def connect(self) -> tuple[RedisCluster, BillingScripts, asyncpg.Pool]:
        """Open the connections on first use, so the worker can start before Redis is up."""
        async with self._opening:
            if self._client is None or self._scripts is None:
                client = create_redis_cluster(self._config)
                await client.initialize()
                self._client, self._scripts = client, BillingScripts(client)
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._config.database_url, min_size=0, max_size=_POOL_MAX_SIZE, timeout=10
                )
            return self._client, self._scripts, self._pool

    def meter(self, tenant_id: uuid.UUID, call_id: uuid.UUID) -> CallMeter:
        return CallMeter(self, tenant_id, call_id)

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.close()
        if self._client is not None:
            await self._client.aclose()


class CallMeter:
    """The pulses of one call."""

    def __init__(self, billing: Billing, tenant_id: uuid.UUID, call_id: uuid.UUID) -> None:
        self._billing = billing
        self._tenant_id = tenant_id
        self._call_id = call_id
        self._mode: BillingMode = "PREPAID_WALLET"
        self._pulse_cost_paise = 0
        self._credit_limit_paise = 0
        self._answered_at: float | None = None
        self._reserved = 0
        self._turns = 0
        self._renewal_failed = False
        self._refused = False
        # The reconciler closed the call while the worker was still on it. Nothing more can be
        # reserved on a closed lease, and the call must not be settled twice.
        self._closed_elsewhere = False
        self._finished = False
        self.billed_pulses = 0
        self.charged_paise = 0
        self._writes: set[asyncio.Task[None]] = set()

    @property
    def reserved_pulses(self) -> int:
        return self._reserved

    def turns(self, count: int) -> None:
        """How many turns the call has had, reported with the heartbeat."""
        self._turns = count

    # -- reserving ------------------------------------------------------------

    async def start(self) -> bool:
        """Reserve pulse 1 now that the call is answered. False when the balance cannot cover it."""
        try:
            _, _, pool = await self._billing.connect()
            account = await pool.fetchrow(
                "SELECT billing_mode, pulse_cost_paise, credit_limit_paise "
                "FROM billing_accounts WHERE tenant_id = $1",
                self._tenant_id,
            )
            if account is None:
                raise BillingUnavailableError("this business has no billing account")
            self._mode = account["billing_mode"]
            self._pulse_cost_paise = account["pulse_cost_paise"]
            self._credit_limit_paise = account["credit_limit_paise"]
            client, _, _ = await self._billing.connect()
            await register_tenant_activity(client, str(self._tenant_id))
            answered_at = time.monotonic()
            admitted = await self._reserve(1)
        except _FAILURES as error:
            raise BillingUnavailableError(f"{type(error).__name__}: {error}") from error
        if admitted:
            self._answered_at = answered_at
        else:
            self._refused = True
        return admitted

    async def _reserve(self, pulse_number: int) -> bool:
        client, scripts, pool = await self._billing.connect()
        for _ in range(_REBUILD_TRIES):
            outcome = await reserve_pulse(
                scripts,
                tenant_id=str(self._tenant_id),
                call_id=str(self._call_id),
                pulse_number=pulse_number,
                pulse_cost_paise=self._pulse_cost_paise,
                billing_mode=self._mode,
                credit_limit_paise=self._credit_limit_paise,
                worker_address=self._billing.worker_address,
            )
            if outcome.code != "WALLET_NOT_LOADED":
                break
            # Redis has no balance for this tenant: load it from the ledger, then try again.
            async with pool.acquire() as connection:
                await rebuild_wallet(client, scripts, connection, self._tenant_id)
        else:
            raise BillingUnavailableError("the balance could not be loaded from the ledger")

        if outcome.code == "INSUFFICIENT_FUNDS":
            async with pool.acquire() as connection:
                pending = await connection.fetch(
                    "SELECT event_id FROM outbox_events "
                    "WHERE tenant_id = $1 AND event_type = 'WALLET_CREDIT' AND status = 'PENDING' "
                    "ORDER BY created_at ASC",
                    self._tenant_id,
                )
                if pending:
                    for row in pending:
                        await deliver_wallet_credit(
                            scripts, connection, self._tenant_id, row["event_id"]
                        )
                    outcome = await reserve_pulse(
                        scripts,
                        tenant_id=str(self._tenant_id),
                        call_id=str(self._call_id),
                        pulse_number=pulse_number,
                        pulse_cost_paise=self._pulse_cost_paise,
                        billing_mode=self._mode,
                        credit_limit_paise=self._credit_limit_paise,
                        worker_address=self._billing.worker_address,
                    )

        if outcome.code in ("PULSE_RESERVED_OK", "PULSE_ALREADY_RESERVED"):
            self._reserved = max(self._reserved, pulse_number)
            self._write(self._persist_pulses(self._reserved))
            return True
        if outcome.code == "LEASE_SETTLED":
            logger.error("call %s was closed by the reconciler while it was still running", self._call_id)
            self._closed_elsewhere = True
            return True
        return False

    def _write(self, work: Awaitable[None]) -> None:
        task = asyncio.ensure_future(work)
        self._writes.add(task)
        task.add_done_callback(self._writes.discard)

    async def _persist_pulses(self, pulses: int) -> None:
        """Copy the count to the call row, off the call path. The rebuild never depends on it."""
        try:
            _, _, pool = await self._billing.connect()
            await pool.execute(
                """
                UPDATE call_sessions
                SET reserved_pulses = GREATEST(reserved_pulses, $1), last_billing_sync_at = NOW()
                WHERE tenant_id = $2 AND call_id = $3 AND settled_at IS NULL
                """,
                pulses,
                self._tenant_id,
                self._call_id,
            )
        except _FAILURES as error:
            logger.warning("pulse count of call %s was not saved: %s", self._call_id, type(error).__name__)

    def _due_pulses(self, elapsed: float) -> int:
        """How many pulses the schedule allows by now: one at the start, then at 25 s, 55 s, ..."""
        return 1 + int((elapsed + RENEWAL_LEAD_SECONDS) // PULSE_SECONDS)

    async def run(self, on_low_balance: Callable[[], Awaitable[None]]) -> None:
        """Renew on the schedule until cancelled. Calls ``on_low_balance`` when a pulse is refused."""
        if self._answered_at is None:
            raise RuntimeError("the meter was not started")
        while not self._closed_elsewhere:
            elapsed = time.monotonic() - self._answered_at
            due = self._due_pulses(elapsed)
            if self._reserved < due:
                try:
                    renewed = await self._reserve(self._reserved + 1)
                except (BillingUnavailableError, *_FAILURES) as error:
                    # Our fault, not the caller's: keep the call, keep counting, try again.
                    self._renewal_failed = True
                    logger.warning(
                        "a pulse of call %s was not reserved: %s", self._call_id, type(error).__name__
                    )
                    await asyncio.sleep(_RETRY_SECONDS)
                    continue
                if not renewed:
                    logger.info(
                        "call %s: the balance cannot cover pulse %d", self._call_id, self._reserved + 1
                    )
                    await on_low_balance()
                    break
                continue
            next_renewal = due * PULSE_SECONDS - RENEWAL_LEAD_SECONDS
            wait = next_renewal - elapsed
            if wait > HEARTBEAT_SECONDS:
                await asyncio.sleep(HEARTBEAT_SECONDS)
                await self._heartbeat()
            else:
                await asyncio.sleep(max(wait, 0.05))
        # Nothing more to reserve. Stay idle until the call ends and this task is cancelled.
        await asyncio.Event().wait()

    async def _heartbeat(self) -> None:
        try:
            _, scripts, _ = await self._billing.connect()
            beat = await heartbeat(
                scripts, tenant_id=str(self._tenant_id), call_id=str(self._call_id), turn_count=self._turns
            )
        except _FAILURES as error:
            logger.warning("heartbeat of call %s failed: %s", self._call_id, type(error).__name__)
            return
        if beat.code == "LEASE_SETTLED":
            logger.error("call %s was closed by the reconciler while it was still running", self._call_id)
            self._closed_elsewhere = True

    # -- closing --------------------------------------------------------------

    async def finish(self, ended_at: dt.datetime) -> None:
        """Settle the call. Safe to call once, whatever happened before."""
        if self._finished:
            return
        self._finished = True
        if self._writes:
            await asyncio.gather(*self._writes, return_exceptions=True)
        try:
            if self._answered_at is None:
                await self._close_unbilled()
            elif not self._closed_elsewhere:
                await self._settle(ended_at)
        except _FAILURES as error:
            # The reconciler bills an unsettled call from its row and its lease.
            logger.error("call %s was not settled by the worker: %s", self._call_id, type(error).__name__)

    async def _close_unbilled(self) -> None:
        """A call that reserved nothing: record that its money is final, and why if it was refused."""
        _, _, pool = await self._billing.connect()
        await pool.execute(
            """
            UPDATE call_sessions
            SET settled_at = NOW(), settled_by = 'WORKER', ended_at = COALESCE(ended_at, NOW()),
                call_status = CASE WHEN $3 THEN 'REJECTED_INSUFFICIENT_FUNDS' ELSE call_status END
            WHERE tenant_id = $1 AND call_id = $2 AND settled_at IS NULL AND reserved_pulses = 0
            """,
            self._tenant_id,
            self._call_id,
            self._refused,
        )

    async def _settle(self, ended_at: dt.datetime) -> None:
        assert self._answered_at is not None
        answered_seconds = max(1, math.ceil(time.monotonic() - self._answered_at))
        _, scripts, pool = await self._billing.connect()
        try:
            outcome = await settle_call(
                scripts,
                tenant_id=str(self._tenant_id),
                call_id=str(self._call_id),
                event_id=str(uuid.uuid4()),
                answered_seconds=answered_seconds,
                ended_at=ended_at.astimezone(dt.UTC).isoformat(timespec="seconds"),
                settled_by="WORKER",
            )
        except (RedisError, OSError, TimeoutError) as error:
            logger.warning("call %s could not be settled in Redis: %s", self._call_id, type(error).__name__)
        else:
            if outcome.code in ("SETTLED", "ALREADY_SETTLED"):
                self.billed_pulses = outcome.billed_pulses
                self.charged_paise = outcome.charged_paise
                logger.info(
                    "call %s settled: %d s, %d of %d pulses billed, %d paise",
                    self._call_id,
                    answered_seconds,
                    outcome.billed_pulses,
                    self._reserved,
                    outcome.charged_paise,
                )
                return
            logger.warning(
                "call %s: Redis answered %s, settling through the database", self._call_id, outcome.code
            )

        # The lease is gone or unreachable: bill from the worker's own count (ADR-005, step 4).
        # Pulses that fell due while Redis could not be reached are counted, because the caller
        # was served for that time.
        pulses = self._reserved
        if self._renewal_failed:
            pulses = max(pulses, (answered_seconds + PULSE_SECONDS - 1) // PULSE_SECONDS)
        async with pool.acquire() as connection:
            result = await settle_direct(
                connection,
                tenant_id=self._tenant_id,
                call_id=self._call_id,
                billing_mode=self._mode,
                pulse_cost_paise=self._pulse_cost_paise,
                reserved_pulses=pulses,
                answered_seconds=answered_seconds,
                ended_at=ended_at,
            )
        direct_pulses = min(pulses, max(1, (answered_seconds + PULSE_SECONDS - 1) // PULSE_SECONDS))
        self.billed_pulses = direct_pulses
        self.charged_paise = direct_pulses * self._pulse_cost_paise
        logger.info(
            "call %s settled through the database: %d s, %d pulses held, journal entry %s",
            self._call_id,
            answered_seconds,
            pulses,
            "written" if result.journal_entry_written else "already there",
        )
