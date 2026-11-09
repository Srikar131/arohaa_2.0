"""Settles abandoned calls, trues up rebuilt wallets and checks for drift (ADR-005).

Runs every 30 seconds:

* Dead workers: open calls whose heartbeat is older than 45 seconds are settled from the lease.
* Lost settlements: unsettled calls that could still be billed, with no lease and no recent sign
  of life, are billed from the recorded ``ended_at`` or the carrier's call record. With neither,
  or with no persisted pulses, the call is not charged and is flagged in A04, because a charge is
  never guessed. That covers a finished call whose worker never persisted a pulse (SC-284).
* True-up: a tenant with the rebuilt flag and nothing in flight gets the exact ledger balance.
  An unsettled call that could still be billed is in flight, whatever its status: truing up over
  it would hand back the money the rebuild held for it. Statuses a call only reaches without ever
  being answered (queued, blocked, no answer, missed, refused for funds) cannot end in a charge
  and are not waited for, so a row left in one of them cannot hold a true-up back for ever.
* Drift: ``redis balance - (ledger balance - open reservations)``.

Run with ``python -m billing.reconciler`` (see ``billing.runtime`` for the environment it reads).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import asyncpg
from redis.asyncio.cluster import RedisCluster

from arohha_contracts.generated.billing_v1 import CallSettlement
from billing.journal import (
    ledger_balance_paise,
    post_call_settlement,
    undelivered_credit_event_ids,
)
from billing.keyspace import (
    TENANTS_WITH_ACTIVITY_KEY,
    lease_key,
    open_calls_key,
    settlements_key,
    wallet_key,
    wallet_rebuilt_key,
)
from billing.money import billed_pulses, charge_paise
from billing.runtime import create_platform_pool, create_redis_cluster, load_runtime_config
from billing.scripts import BillingScripts
from billing.wallet import settle_call, true_up_wallet

logger = logging.getLogger(__name__)

RECONCILE_INTERVAL_SECONDS = 30
STALE_HEARTBEAT_MS = 45_000
# A call with no lease must not be declared lost while its worker is still alive: renewing, or
# just finished and about to settle. Workers sync to PostgreSQL after each renewal, every 30
# seconds, and the silence is measured from the latest sign of life the row records.
ORPHAN_SILENCE_SECONDS = 120

TrueUpStatus = Literal[
    "NOT_REBUILT",
    "OPEN_CALLS_IN_REDIS",
    "SETTLEMENTS_IN_FLIGHT",
    "OPEN_CALLS_IN_POSTGRES",
    "COUNTER_CHANGED",
    "TRUED_UP",
]


@dataclass(frozen=True, slots=True)
class TrueUpResult:
    status: TrueUpStatus
    balance_paise: int | None


@dataclass(frozen=True, slots=True)
class DriftReport:
    tenant_id: str
    drift_paise: int | None
    in_flight: bool
    alerted: bool


@dataclass(slots=True)
class ReconcileReport:
    dead_workers_settled: list[str] = field(default_factory=list)
    orphan_calls_billed: list[str] = field(default_factory=list)
    orphan_calls_flagged: list[str] = field(default_factory=list)
    true_ups: dict[str, TrueUpStatus] = field(default_factory=dict)
    drift_alerts: list[DriftReport] = field(default_factory=list)


def _ms_to_iso(epoch_ms: int) -> str:
    """Whole-millisecond ISO 8601 UTC timestamp. Integer arithmetic only."""
    moment = datetime.fromtimestamp(epoch_ms // 1000, tz=UTC)
    return moment.replace(microsecond=(epoch_ms % 1000) * 1000).isoformat()


def _ceil_seconds(milliseconds: int) -> int:
    return (milliseconds + 999) // 1000


class Reconciler:
    def __init__(
        self,
        client: RedisCluster,
        scripts: BillingScripts,
        pool: asyncpg.Pool,
        *,
        stale_heartbeat_ms: int = STALE_HEARTBEAT_MS,
        orphan_silence_seconds: int = ORPHAN_SILENCE_SECONDS,
    ) -> None:
        self._client = client
        self._scripts = scripts
        self._pool = pool
        self._stale_heartbeat_ms = stale_heartbeat_ms
        self._orphan_silence_seconds = orphan_silence_seconds
        self._previous_drift: dict[str, int] = {}

    async def _redis_now_ms(self, key_for_node: str) -> int:
        """Server time from the node that serves this tenant, the same clock as the heartbeats."""
        node = self._client.get_node_from_key(key_for_node)
        response: Any = await self._client.execute_command("TIME", target_nodes=node)
        seconds, microseconds = response
        return int(seconds) * 1000 + int(microseconds) // 1000

    async def settle_dead_workers(self, tenant_id: str) -> list[str]:
        """Settles every open call of a tenant whose last heartbeat is too old."""
        open_key = open_calls_key(tenant_id)
        cutoff = await self._redis_now_ms(open_key) - self._stale_heartbeat_ms
        # The cluster client is created with decode_responses=True, so replies are text.
        stale_call_ids = cast("list[str]", await self._client.zrangebyscore(open_key, "-inf", cutoff))

        settled: list[str] = []
        for call_id in stale_call_ids:
            lease = cast("dict[str, str]", await self._client.hgetall(lease_key(tenant_id, call_id)))
            if not lease:
                await self._client.zrem(open_key, call_id)
                continue
            heartbeat_ms = lease["heartbeat_ms"]
            first_reservation_ms = int(lease.get("pulse_1", heartbeat_ms))
            answered_ms = max(int(heartbeat_ms) - first_reservation_ms, 0)
            outcome = await settle_call(
                self._scripts,
                tenant_id=tenant_id,
                call_id=call_id,
                event_id=str(uuid4()),
                answered_seconds=_ceil_seconds(answered_ms),
                ended_at=_ms_to_iso(int(heartbeat_ms)),
                settled_by="RECONCILER",
                expected_heartbeat_ms=heartbeat_ms,
            )
            if outcome.code == "SETTLED":
                settled.append(call_id)
            elif outcome.code == "LEASE_RECOVERED":
                logger.warning(
                    "closed recovered lease for call %s; the lost-settlement pass bills it", call_id
                )
        return settled

    async def reconcile_orphan_calls(self, tenant_id: UUID) -> tuple[list[str], list[str]]:
        """Calls PostgreSQL shows as open with no lease and no recent sync (ADR-005)."""
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT call_id, reserved_pulses, pulse_cost_paise, started_at, ended_at,
                       carrier_answered_seconds
                FROM call_sessions
                WHERE tenant_id = $1
                  AND settled_at IS NULL
                  AND (reserved_pulses > 0 OR call_status NOT IN ('QUEUED_COMPLIANCE_VERIFIED',
                       'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER', 'MISSED_1601_WA_SENT',
                       'REJECTED_INSUFFICIENT_FUNDS'))
                  AND GREATEST(last_billing_sync_at, ended_at, started_at)
                      < NOW() - ($2::int * INTERVAL '1 second')
                """,
                tenant_id,
                self._orphan_silence_seconds,
            )
            account = await conn.fetchrow(
                "SELECT billing_mode, pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1",
                tenant_id,
            )
        billed: list[str] = []
        flagged: list[str] = []
        if account is None:
            return billed, flagged

        for row in rows:
            call_id = str(row["call_id"])
            lease_state = cast(
                "list[str | None]",
                await self._client.hmget(lease_key(str(tenant_id), call_id), ["heartbeat_ms", "settled"]),
            )
            heartbeat_ms, settled_by = lease_state
            if heartbeat_ms is not None and settled_by != "RECOVERED":
                # A live lease belongs to the heartbeat path. A settled one has a stream entry
                # on its way to the settler. Only a lost or recovered lease is handled here.
                continue
            answered_seconds = self._evidence_seconds(row)
            reserved = row["reserved_pulses"]
            if answered_seconds is None or reserved == 0:
                # Neither when the call happened nor what it reserved can be proven, so it is
                # not charged. A04 shows the flag. A charge is never guessed.
                await self._flag_unbilled(row["call_id"], tenant_id)
                flagged.append(call_id)
                continue

            pulse_cost = row["pulse_cost_paise"] or account["pulse_cost_paise"]
            billed_count = billed_pulses(answered_seconds, reserved)
            settlement = CallSettlement(
                event_id=uuid4(),
                tenant_id=tenant_id,
                call_id=row["call_id"],
                billing_mode=account["billing_mode"],
                pulse_cost_paise=pulse_cost,
                reserved_pulses=reserved,
                billed_pulses=billed_count,
                charged_paise=charge_paise(billed_count, pulse_cost),
                refund_paise=0,
                answered_seconds=answered_seconds,
                ended_at=row["ended_at"] or datetime.now(tz=UTC),
                settled_by="RECONCILER",
            )
            async with self._pool.acquire() as conn:
                await post_call_settlement(conn, settlement)
            billed.append(call_id)
        return billed, flagged

    @staticmethod
    def _evidence_seconds(row: asyncpg.Record) -> int | None:
        """The carrier record wins. Without it, the recorded end time. Otherwise, no evidence."""
        carrier_seconds: int | None = row["carrier_answered_seconds"]
        if carrier_seconds is not None:
            return carrier_seconds
        if row["ended_at"] is not None:
            elapsed: timedelta = row["ended_at"] - row["started_at"]
            # Rounded up to whole seconds with timedelta arithmetic, which stays integral.
            return max(-(-elapsed // timedelta(seconds=1)), 0)
        return None

    async def _flag_unbilled(self, call_id: UUID, tenant_id: UUID) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE call_sessions
                SET billing_flag = 'UNBILLED_NO_EVIDENCE',
                    settled_at = NOW(),
                    settled_by = 'RECONCILER',
                    call_status = CASE
                        WHEN call_status IN ('RINGING', 'IN_PROGRESS') THEN 'FAILED'
                        ELSE call_status
                    END
                WHERE tenant_id = $1 AND call_id = $2 AND settled_at IS NULL
                """,
                tenant_id,
                call_id,
            )

    async def true_up(self, tenant_id: str) -> TrueUpResult:
        """Sets a rebuilt wallet to the exact ledger balance once nothing is in flight.

        Reads the flag counter first, then the conditions, then the ledger. Any reservation,
        settlement or credit after the counter read changes the counter, and the Lua step refuses.
        """
        rebuilt_key = wallet_rebuilt_key(tenant_id)
        counter = cast("str | None", await self._client.get(rebuilt_key))
        if counter is None:
            return TrueUpResult("NOT_REBUILT", None)
        if await self._client.zcard(open_calls_key(tenant_id)) > 0:
            return TrueUpResult("OPEN_CALLS_IN_REDIS", None)
        if await self._client.xlen(settlements_key(tenant_id)) > 0:
            return TrueUpResult("SETTLEMENTS_IN_FLIGHT", None)

        tenant_uuid = UUID(tenant_id)
        async with self._pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
            open_in_postgres: int = await conn.fetchval(
                """
                SELECT count(*)::int
                FROM call_sessions
                WHERE tenant_id = $1
                  AND settled_at IS NULL
                  AND (reserved_pulses > 0 OR call_status NOT IN ('QUEUED_COMPLIANCE_VERIFIED',
                       'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER', 'MISSED_1601_WA_SENT',
                       'REJECTED_INSUFFICIENT_FUNDS'))
                """,
                tenant_uuid,
            )
            if open_in_postgres > 0:
                return TrueUpResult("OPEN_CALLS_IN_POSTGRES", None)
            ledger = await ledger_balance_paise(conn, tenant_uuid)
            counted = await undelivered_credit_event_ids(conn, tenant_uuid)

        outcome = await true_up_wallet(
            self._scripts,
            tenant_id=tenant_id,
            expected_counter=counter,
            ledger_balance_paise=ledger,
            counted_credit_event_ids=counted,
        )
        return TrueUpResult(outcome.code, outcome.balance_paise)

    async def check_drift(self, tenant_id: str) -> DriftReport:
        """``drift = redis balance - (ledger balance - open reservations)`` (ADR-005).

        Non-zero drift on two consecutive checks with nothing in flight raises an alert.
        """
        raw_balance = cast("str | None", await self._client.get(wallet_key(tenant_id)))
        if raw_balance is None:
            return DriftReport(tenant_id, None, False, False)
        stream_length: int = await self._client.xlen(settlements_key(tenant_id))
        flag_set = await self._client.exists(wallet_rebuilt_key(tenant_id))
        open_call_ids = cast("list[str]", await self._client.zrange(open_calls_key(tenant_id), 0, -1))
        open_reservations = 0
        for call_id in open_call_ids:
            reserved = cast(
                "str | None", await self._client.hget(lease_key(tenant_id, call_id), "reserved_paise")
            )
            open_reservations += int(reserved or "0")

        tenant_uuid = UUID(tenant_id)
        async with self._pool.acquire() as conn:
            ledger = await ledger_balance_paise(conn, tenant_uuid)
            pending_credits = await undelivered_credit_event_ids(conn, tenant_uuid)

        in_flight = stream_length > 0 or bool(flag_set) or bool(pending_credits)
        if in_flight:
            self._previous_drift.pop(tenant_id, None)
            return DriftReport(tenant_id, None, True, False)

        drift = int(raw_balance) - (ledger - open_reservations)
        alerted = drift != 0 and self._previous_drift.get(tenant_id) == drift
        if alerted:
            logger.error("wallet drift for tenant %s: %d paise on two consecutive checks", tenant_id, drift)
        if drift != 0:
            self._previous_drift[tenant_id] = drift
        else:
            self._previous_drift.pop(tenant_id, None)
        return DriftReport(tenant_id, drift, False, alerted)

    async def run_once(self) -> ReconcileReport:
        report = ReconcileReport()
        tenants = set(cast("set[str]", await self._client.smembers(TENANTS_WITH_ACTIVITY_KEY)))
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT DISTINCT tenant_id
                FROM call_sessions
                WHERE settled_at IS NULL
                  AND (reserved_pulses > 0 OR call_status NOT IN ('QUEUED_COMPLIANCE_VERIFIED',
                       'BLOCKED_BY_COMPLIANCE', 'NO_ANSWER', 'MISSED_1601_WA_SENT',
                       'REJECTED_INSUFFICIENT_FUNDS'))
                """
            )
        tenants.update(str(row["tenant_id"]) for row in rows)

        for tenant_id in sorted(tenants):
            try:
                report.dead_workers_settled.extend(await self.settle_dead_workers(tenant_id))
                billed, flagged = await self.reconcile_orphan_calls(UUID(tenant_id))
                report.orphan_calls_billed.extend(billed)
                report.orphan_calls_flagged.extend(flagged)
                result = await self.true_up(tenant_id)
                report.true_ups[tenant_id] = result.status
                drift = await self.check_drift(tenant_id)
                if drift.alerted:
                    report.drift_alerts.append(drift)
            except Exception:
                logger.exception("reconcile pass failed for tenant %s", tenant_id)
        return report

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=RECONCILE_INTERVAL_SECONDS)
            except TimeoutError:
                continue


async def _main() -> None:
    config = load_runtime_config()
    client = create_redis_cluster(config)
    await client.initialize()
    pool = await create_platform_pool(config)
    try:
        reconciler = Reconciler(client, BillingScripts(client), pool)
        await reconciler.run_forever(asyncio.Event())
    finally:
        await pool.close()
        await client.aclose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_main())
