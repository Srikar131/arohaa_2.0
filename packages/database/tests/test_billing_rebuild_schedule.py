"""The rebuild's schedule bound (RT2-01, SC-266, ADR-005 rebuild step 2).

A rebuild holds back, for each open call, ``(GREATEST(reserved_pulses, scheduled_pulses) + 1)``
pulses, where ``scheduled_pulses`` is what the renewal schedule allows for the call's elapsed time
on the database's clock: one pulse at call start and renewals at 25 s, 55 s, 85 s and so on. Every
lag test here uses a start time the schedule makes possible for the pulses the call really
reserved, so that a real worker behind on its persistence is what is being modelled. All runs are
against real PostgreSQL 16 and the real Redis Cluster.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid

import asyncpg
import pytest
from billing.journal import ledger_balance_paise, open_call_reservations_paise, settle_direct
from billing.keyspace import (
    credit_applied_key,
    lease_key,
    open_calls_key,
    settlements_key,
    wallet_key,
    wallet_rebuilt_key,
)
from billing.money import PULSE_SECONDS, RENEWAL_LEAD_SECONDS
from billing.rebuild import rebuild_wallet
from billing.reconciler import Reconciler
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from billing.wallet import reserve_pulse
from billing_support import (
    PULSE_COST,
    RESERVE_DEFAULTS,
    BillingTenant,
    committed_topup,
    create_billing_tenant,
    open_call_row,
    wallet_balance,
)
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack

ENDED_AT_TIME = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)
# (elapsed on the database clock, persisted pulses, pulses the rebuild must hold back)
SCHEDULE_CASES = [
    ("0 seconds", 0, 2),  # the pulse at call start, plus one
    ("24.999 seconds", 0, 2),
    ("25 seconds", 0, 3),  # the first renewal
    ("54.999 seconds", 0, 3),
    ("55 seconds", 0, 4),
    ("84.999 seconds", 0, 4),
    ("85 seconds", 0, 5),
    ("600 seconds", 0, 22),  # 1 + floor(605 / 30) = 21 scheduled, plus one
    ("-30 seconds", 0, 2),  # a start time in the future counts as just started
    ("0 seconds", 5, 6),  # the persisted copy wins when it is the larger
    ("90 seconds", 1, 5),  # the schedule wins when the persisted copy lags: 4 scheduled, plus one
    ("120 seconds", 6, 7),  # a worker ahead of the schedule is believed
]


def scheduled_pulses_for(elapsed_seconds: int) -> int:
    """The schedule: one pulse at call start, then a renewal at 25 s, 55 s, 85 s and so on."""
    return 1 + (elapsed_seconds + RENEWAL_LEAD_SECONDS) // PULSE_SECONDS


async def wallet_int(cluster: RedisCluster, tenant: BillingTenant) -> int:
    value = await wallet_balance(cluster, tenant.tenant)
    assert value is not None
    return int(value)


async def backdate_call_start(superuser: asyncpg.Connection, call: uuid.UUID, elapsed: str) -> None:
    """Moves the row's start this long before the database's NOW(). Text interval, no float."""
    await superuser.execute(
        "UPDATE call_sessions SET started_at = NOW() - ($1::text)::interval WHERE call_id = $2",
        elapsed,
        call,
    )


async def load_funded_wallet(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    pool: asyncpg.Pool,
    paise: int,
) -> tuple[BillingTenant, uuid.UUID]:
    """A prepaid tenant with this ledger balance and a wallet loaded through the real rebuild."""
    tenant = await create_billing_tenant(superuser)
    async with pool.acquire() as conn:
        event = await committed_topup(conn, tenant, paise)
        loaded = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
        assert loaded.status == "LOADED"
        assert await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    assert await wallet_int(cluster, tenant) == paise
    return tenant, event


async def lose_redis(
    cluster: RedisCluster, tenant: BillingTenant, event: uuid.UUID, *calls: uuid.UUID
) -> None:
    """The per-tenant effect of losing Redis, for this tenant's keys only."""
    keys = [
        wallet_key(tenant.tenant),
        wallet_rebuilt_key(tenant.tenant),
        open_calls_key(tenant.tenant),
        settlements_key(tenant.tenant),
        credit_applied_key(tenant.tenant, str(event)),
        *(lease_key(tenant.tenant, str(call)) for call in calls),
    ]
    await cluster.delete(*keys)


async def reserve_pulses(
    scripts: BillingScripts, tenant: BillingTenant, call: uuid.UUID, pulses: range | tuple[int, ...]
) -> None:
    for pulse in pulses:
        outcome = await reserve_pulse(
            scripts, tenant_id=tenant.tenant, call_id=str(call), pulse_number=pulse, **RESERVE_DEFAULTS
        )
        assert outcome.code == "PULSE_RESERVED_OK"


async def test_the_schedule_constants_are_the_ones_the_rule_names() -> None:
    assert (PULSE_SECONDS, RENEWAL_LEAD_SECONDS) == (30, 5)
    expected = {0: 1, 24: 1, 25: 2, 54: 2, 55: 3, 84: 3, 85: 4, 115: 5, 120: 5}
    assert {seconds: scheduled_pulses_for(seconds) for seconds in expected} == expected


@pytest.mark.parametrize(("elapsed", "persisted", "pulses_held_back"), SCHEDULE_CASES)
async def test_the_reservation_follows_the_schedule_to_the_exact_boundary(
    superuser: asyncpg.Connection, elapsed: str, persisted: int, pulses_held_back: int
) -> None:
    """Inside one transaction, so NOW() is the same value for the insert, the update and the read."""
    tenant = await create_billing_tenant(superuser)
    async with superuser.transaction():
        call = await open_call_row(superuser, tenant, reserved_pulses=persisted)
        await backdate_call_start(superuser, call, elapsed)
        total = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_COST)
    print(f"\nelapsed {elapsed}, persisted {persisted}: held back {total} paise")
    assert total == pulses_held_back * PULSE_COST


async def test_a_call_with_no_recorded_cost_uses_the_account_cost_and_a_recorded_cost_wins(
    superuser: asyncpg.Connection,
) -> None:
    tenant = await create_billing_tenant(
        superuser, billing_mode="POSTPAID_ENTERPRISE", credit_limit_paise=5000
    )
    async with superuser.transaction():
        await open_call_row(superuser, tenant, pulse_cost_paise=None)
        await open_call_row(superuser, tenant, pulse_cost_paise=450)
        total = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_COST)
    assert total == 2 * PULSE_COST + 2 * 450


NEVER_ANSWERED_STATUSES = [
    "QUEUED_COMPLIANCE_VERIFIED",
    "BLOCKED_BY_COMPLIANCE",
    "NO_ANSWER",
    "MISSED_1601_WA_SENT",
    "REJECTED_INSUFFICIENT_FUNDS",
]
ANSWERED_OR_LIVE_STATUSES = [
    "RINGING",
    "IN_PROGRESS",
    "COMPLETED_RESOLVED",
    "ESCALATED_NEEDS_YOU",
    "BYPASSED_TO_HUMAN",
    "FAILED",
]


async def test_the_hold_back_covers_every_call_that_could_have_reserved_a_pulse(
    superuser: asyncpg.Connection,
) -> None:
    """SC-284 as amended: a never-answered status with no persisted pulses holds back nothing."""
    tenant = await create_billing_tenant(superuser)
    async with superuser.transaction():
        await open_call_row(superuser, tenant)  # live: 1 scheduled + 1
        settled = await open_call_row(superuser, tenant, reserved_pulses=2)
        await superuser.execute(
            "UPDATE call_sessions SET settled_at = NOW(), settled_by = 'WORKER' WHERE call_id = $1", settled
        )
        # Finished, unsettled, nothing persisted (RT3-10): 1 scheduled + 1.
        await open_call_row(superuser, tenant, status="COMPLETED_RESOLVED", reserved_pulses=0)
        # Finished and unsettled with pulses persisted: 2 persisted + 1.
        await open_call_row(superuser, tenant, status="COMPLETED_RESOLVED", reserved_pulses=2)
        # Never answered and nothing persisted: holds back nothing.
        await open_call_row(superuser, tenant, status="NO_ANSWER", reserved_pulses=0)
        await open_call_row(superuser, tenant, status="QUEUED_COMPLIANCE_VERIFIED", reserved_pulses=0)
        # A persisted pulse says one really was reserved, whatever the status: 1 persisted + 1.
        await open_call_row(superuser, tenant, status="NO_ANSWER", reserved_pulses=1)
        total = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_COST)
    assert total == (2 + 2 + 3 + 2) * PULSE_COST


@pytest.mark.parametrize("status", NEVER_ANSWERED_STATUSES + ANSWERED_OR_LIVE_STATUSES)
async def test_the_one_definition_of_could_have_reserved_covers_every_status(
    superuser: asyncpg.Connection, status: str
) -> None:
    """The set the rebuild, the true-up and the lost-settlement pass all use (SC-284)."""
    never_persisted = await superuser.fetchval("SELECT arohha_call_could_have_reserved($1, 0)", status)
    persisted_one = await superuser.fetchval("SELECT arohha_call_could_have_reserved($1, 1)", status)
    assert never_persisted is (status in ANSWERED_OR_LIVE_STATUSES)
    assert persisted_one is True


async def test_every_call_status_in_the_schema_is_decided_for_the_hold_back(
    superuser: asyncpg.Connection,
) -> None:
    """A new status fails here until someone decides whether it can have reserved a pulse."""
    definition: str = await superuser.fetchval(
        """
        SELECT pg_get_constraintdef(c.oid)
        FROM pg_constraint AS c
        WHERE c.conrelid = 'public.call_sessions'::regclass
          AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) LIKE '%call_status%'
          AND pg_get_constraintdef(c.oid) LIKE '%QUEUED_COMPLIANCE_VERIFIED%'
        """
    )
    in_the_schema = set(re.findall(r"'([A-Z0-9_]+)'::", definition))
    assert in_the_schema == set(NEVER_ANSWERED_STATUSES) | set(ANSWERED_OR_LIVE_STATUSES)


async def test_only_the_settlement_role_can_run_the_definition(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT r.rolname,
               has_function_privilege(r.oid, 'arohha_call_could_have_reserved(varchar, integer)', 'EXECUTE')
                   AS may_execute
        FROM pg_roles AS r
        WHERE r.rolname IN ('arohha_app', 'arohha_platform')
        """
    )
    assert {row["rolname"]: row["may_execute"] for row in rows} == {
        "arohha_app": False,
        "arohha_platform": True,
    }


async def test_elapsed_time_is_measured_with_exact_numeric_arithmetic(superuser: asyncpg.Connection) -> None:
    """EXTRACT is numeric on PostgreSQL 14 and later, so the schedule never touches a float."""
    extract_type = await superuser.fetchval("SELECT pg_typeof(EXTRACT(EPOCH FROM NOW() - NOW()))::text")
    floor_type = await superuser.fetchval(
        "SELECT pg_typeof(floor((EXTRACT(EPOCH FROM INTERVAL '26 seconds') + 5::int) / 30::int))::text"
    )
    print(f"\nEXTRACT(EPOCH ...) is {extract_type}; floor of the schedule is {floor_type}")
    assert extract_type == "numeric"
    assert floor_type == "numeric"


async def test_started_at_is_never_null_and_defaults_to_the_database_clock(
    superuser: asyncpg.Connection,
) -> None:
    """The rebuild's elapsed time starts here (SC-266), so it must always exist."""
    column = await superuser.fetchrow(
        """
        SELECT is_nullable, column_default, data_type
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'call_sessions' AND column_name = 'started_at'
        """
    )
    assert column is not None
    print(f"\ncall_sessions.started_at: {dict(column)}")
    assert column["is_nullable"] == "NO"
    assert column["column_default"] == "now()"
    assert column["data_type"] == "timestamp with time zone"


@pytest.mark.parametrize("lag", [0, 1, 2, 3, 4, 5])
async def test_the_rebuild_never_overstates_at_any_persist_lag_with_a_realistic_start_time(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    lag: int,
) -> None:
    """A 120-second-old call with five reserved pulses, which the schedule allows, at every lag."""
    tenant, event = await load_funded_wallet(cluster, billing_scripts, superuser, platform_pool, 3000)

    call = await open_call_row(superuser, tenant, reserved_pulses=0)
    await backdate_call_start(superuser, call, "120 seconds")
    await reserve_pulses(billing_scripts, tenant, call, range(1, 6))
    persisted = 5 - lag
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = $1, last_billing_sync_at = NOW() WHERE call_id = $2",
        persisted,
        call,
    )
    true_spendable = 3000 - 5 * PULSE_COST

    await lose_redis(cluster, tenant, event, call)
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant)

    old_rule = 3000 - (persisted + 1) * PULSE_COST
    print(
        f"\npersist lag {lag}: persisted {persisted} of 5; rebuild held back "
        f"{result.open_reservations_paise}; rebuilt {rebuilt}; true spendable {true_spendable}; "
        f"the old rule would have rebuilt {old_rule}"
    )
    assert result.status == "LOADED"
    assert result.open_reservations_paise == 6 * PULSE_COST, "schedule allows 5 at 120 s, plus one"
    assert rebuilt == 3000 - 6 * PULSE_COST
    assert rebuilt <= true_spendable, f"rebuilt {rebuilt} exceeds true spendable {true_spendable}"


async def test_a_lagging_worker_cannot_overdraft_a_prepaid_wallet_with_a_realistic_start_time(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """RT2-01's overdraft with a start time the schedule allows: 56 s in, three pulses reserved."""
    tenant, event = await load_funded_wallet(cluster, billing_scripts, superuser, platform_pool, 900)

    call_a = await open_call_row(superuser, tenant, reserved_pulses=0)
    await backdate_call_start(superuser, call_a, "56 seconds")
    await reserve_pulses(billing_scripts, tenant, call_a, (1, 2, 3))
    # Two renewals behind: the database still says one pulse, as in RT2-01's attack.
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = 1, last_billing_sync_at = NOW() WHERE call_id = $1",
        call_a,
    )

    await lose_redis(cluster, tenant, event, call_a)
    async with platform_pool.acquire() as conn:
        rebuild = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    print(f"\nrebuild of a 900 paise wallet with 900 reserved and 300 persisted: {rebuild}")
    assert rebuild.status == "LOADED"
    assert await wallet_int(cluster, tenant) == 0, "(GREATEST(1, 3) + 1) x 300 floors at 0"

    # A new call arrives. Nothing is spendable, so it takes low-balance routing (FR-17).
    call_b = await open_call_row(superuser, tenant, reserved_pulses=0)
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_b), pulse_number=1, **RESERVE_DEFAULTS
    )
    print(f"a new call after the rebuild: {outcome}")
    assert outcome.code == "INSUFFICIENT_FUNDS"

    # Call A finishes on its reserved pulses and is billed all three.
    async with platform_pool.acquire() as conn:
        direct = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_COST,
            reserved_pulses=3,
            answered_seconds=90,
            ended_at=ENDED_AT_TIME,
        )
        assert direct.journal_entry_written
        ledger = await ledger_balance_paise(conn, tenant.tenant_id)
    print(f"ledger after call A's three pulses: {ledger}")
    assert ledger == 0, "a prepaid wallet must not overdraft (Doc 13:67)"


# ---------------------------------------------------------------------------------------------
# RT3-10 (SC-284): a finished, unsettled call with no persisted pulses, and what happens after.
# ---------------------------------------------------------------------------------------------


async def finished_unsettled_call(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    pool: asyncpg.Pool,
    paise: int,
) -> tuple[BillingTenant, uuid.UUID, uuid.UUID]:
    """A 56-second call, three pulses really reserved, final status written, no pulse persisted."""
    tenant, event = await load_funded_wallet(cluster, scripts, superuser, pool, paise)
    call = await open_call_row(superuser, tenant, reserved_pulses=0)
    await backdate_call_start(superuser, call, "56 seconds")
    await reserve_pulses(scripts, tenant, call, (1, 2, 3))
    await superuser.execute(
        "UPDATE call_sessions SET call_status = 'COMPLETED_RESOLVED', ended_at = NOW() WHERE call_id = $1",
        call,
    )
    return tenant, event, call


async def test_a_finished_unsettled_call_is_held_back_and_the_true_up_waits_for_it(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """The hold-back must survive the reconciler's next pass, or the money comes back 30 s later."""
    tenant, event, call = await finished_unsettled_call(
        cluster, billing_scripts, superuser, platform_pool, 900
    )

    await lose_redis(cluster, tenant, event, call)
    async with platform_pool.acquire() as conn:
        rebuild = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    print(f"\nfinished unsettled call, 3 reserved, 0 persisted: {rebuild}")
    assert rebuild.status == "LOADED"
    assert rebuild.open_reservations_paise == (3 + 1) * PULSE_COST
    assert await wallet_int(cluster, tenant) == 0

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    waiting = await reconciler.true_up(tenant.tenant)
    print(f"true-up while the call can still be billed: {waiting}")
    assert waiting.status == "OPEN_CALLS_IN_POSTGRES"
    assert await wallet_int(cluster, tenant) == 0, "the true-up must not hand the money back"


@pytest.mark.parametrize("worker", ["alive", "dead"])
async def test_the_true_up_ends_at_the_exact_ledger_for_a_finished_unsettled_call(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    worker: str,
) -> None:
    """Alive: the worker settles directly. Dead: the reconciler closes the call without guessing."""
    tenant, event, call = await finished_unsettled_call(
        cluster, billing_scripts, superuser, platform_pool, 900
    )
    await lose_redis(cluster, tenant, event, call)
    async with platform_pool.acquire() as conn:
        await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool, orphan_silence_seconds=0)
    if worker == "alive":
        async with platform_pool.acquire() as conn:
            direct = await settle_direct(
                conn,
                tenant_id=tenant.tenant_id,
                call_id=call,
                billing_mode="PREPAID_WALLET",
                pulse_cost_paise=PULSE_COST,
                reserved_pulses=3,
                answered_seconds=56,
                ended_at=ENDED_AT_TIME,
            )
        assert direct.journal_entry_written
    else:
        billed, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
        print(f"\ndead worker: billed {billed}, flagged {flagged}")
        assert (billed, flagged) == ([], [str(call)]), (
            "no persisted pulses, so the call is flagged, not billed"
        )
        row = await superuser.fetchrow(
            "SELECT billing_flag, settled_at, call_status FROM call_sessions WHERE call_id = $1", call
        )
        assert row is not None
        assert row["billing_flag"] == "UNBILLED_NO_EVIDENCE"
        assert row["settled_at"] is not None
        assert row["call_status"] == "COMPLETED_RESOLVED", "the worker's outcome is kept"

    async with platform_pool.acquire() as conn:
        ledger = await ledger_balance_paise(conn, tenant.tenant_id)
    assert ledger == (300 if worker == "alive" else 900)

    true_up = await reconciler.true_up(tenant.tenant)
    balance = await wallet_int(cluster, tenant)
    print(f"worker {worker}: true-up {true_up}; wallet {balance}; ledger {ledger}")
    assert true_up.status == "TRUED_UP"
    assert balance == ledger, "the true-up must end at the exact ledger balance"


@pytest.mark.parametrize("status", NEVER_ANSWERED_STATUSES)
async def test_an_old_never_answered_row_holds_back_nothing_and_cannot_empty_a_wallet(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    status: str,
) -> None:
    """Forty days unsettled: by the schedule alone that would hold back far more than the wallet."""
    tenant, event = await load_funded_wallet(cluster, billing_scripts, superuser, platform_pool, 1000)
    call = await open_call_row(superuser, tenant, status=status, reserved_pulses=0)
    await backdate_call_start(superuser, call, "40 days")

    await lose_redis(cluster, tenant, event, call)
    async with platform_pool.acquire() as conn:
        rebuild = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    print(f"\n{status}, 40 days old: {rebuild}")
    assert rebuild.status == "LOADED"
    assert rebuild.open_reservations_paise == 0
    assert await wallet_int(cluster, tenant) == 1000, "an old row must not empty the wallet"

    # The reconciler leaves the row alone and it does not hold the true-up back.
    reconciler = Reconciler(cluster, billing_scripts, platform_pool, orphan_silence_seconds=0)
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [])
    row = await superuser.fetchrow(
        "SELECT billing_flag, settled_at, call_status FROM call_sessions WHERE call_id = $1", call
    )
    assert row is not None
    assert row["billing_flag"] is None
    assert row["settled_at"] is None
    assert row["call_status"] == status

    true_up = await reconciler.true_up(tenant.tenant)
    assert true_up.status == "TRUED_UP"
    assert await wallet_int(cluster, tenant) == 1000

    # A new call can still spend the balance the old row left alone.
    new_call = await open_call_row(superuser, tenant, reserved_pulses=0)
    await reserve_pulses(billing_scripts, tenant, new_call, (1,))
    assert await wallet_int(cluster, tenant) == 700


async def test_a_never_billable_status_with_persisted_pulses_still_waits_and_is_reconciled(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """A persisted count says a pulse really was reserved, whatever the status claims."""
    tenant, event = await load_funded_wallet(cluster, billing_scripts, superuser, platform_pool, 1000)
    call = await open_call_row(superuser, tenant, status="NO_ANSWER", reserved_pulses=1)
    await lose_redis(cluster, tenant, event, call)
    async with platform_pool.acquire() as conn:
        rebuild = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    assert rebuild.open_reservations_paise == 2 * PULSE_COST, "the persisted pulse, plus one"

    reconciler = Reconciler(cluster, billing_scripts, platform_pool, orphan_silence_seconds=0)
    assert (await reconciler.true_up(tenant.tenant)).status == "OPEN_CALLS_IN_POSTGRES"
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [str(call)])
    true_up = await reconciler.true_up(tenant.tenant)
    assert true_up.status == "TRUED_UP"
    assert await wallet_int(cluster, tenant) == 1000
