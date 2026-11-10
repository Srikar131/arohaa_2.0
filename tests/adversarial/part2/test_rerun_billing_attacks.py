"""Red-Team re-run on Phase 0 (P0-R4): attacks on the second round of billing fixes.

Real PostgreSQL 16 and the real Redis Cluster, through the Part 2 fixtures. The fixes under attack are
SC-284 (the rebuild holds back every unsettled call that could have reserved a pulse, through the one
definition ``arohha_call_could_have_reserved``) and SC-285 (a prepaid call's ``pulse_cost_paise`` is
exactly 300, held by ``trg_call_pulse_cost_guard``).

A failing test here is a finding in ``engineering/red-team/P0-rerun-report.md`` under the ID in its
comment, and is not marked as an expected failure. A test labelled characterisation records a limit,
asserting today's behaviour so that it stays visible and flips when the limit is closed. Tests under
"Could not break" are the counted evidence for what held.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable

import asyncpg
import pytest
from billing.journal import (
    SettlementRejectedError,
    open_call_reservations_paise,
    post_call_settlement,
    settle_direct,
)
from billing.money import billed_pulses, charge_paise
from billing.rebuild import rebuild_wallet
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from part2_support import (
    POSTPAID,
    PREPAID,
    PULSE_PAISE,
    Tenant,
    Tracked,
    create_tenant,
    drop_tenant_redis_state,
    insert_call,
    reserve,
    wallet_int,
)
from redis.asyncio.cluster import RedisCluster
from seed import GA_VOICE_MODEL_ID
from test_billing_attacks import ledger_of, load_wallet_from_ledger, topup

from arohha_contracts.generated.billing_v1 import CallSettlement

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

ENDED_AT = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)
CALL_COST_BLOCKED = "AH005"

# The five statuses SC-284 names as never answered, and every other status in the schema.
NEVER_ANSWERED = (
    "QUEUED_COMPLIANCE_VERIFIED",
    "BLOCKED_BY_COMPLIANCE",
    "NO_ANSWER",
    "MISSED_1601_WA_SENT",
    "REJECTED_INSUFFICIENT_FUNDS",
)
COULD_HAVE_RESERVED = (
    "RINGING",
    "IN_PROGRESS",
    "COMPLETED_RESOLVED",
    "ESCALATED_NEEDS_YOU",
    "BYPASSED_TO_HUMAN",
    "FAILED",
)
# 56 seconds into a call the schedule allows 1 + floor((56 + 5) / 30) = 3 pulses, so the rebuild holds
# back (max(persisted, 3) + 1) x 300 = 1,200 paise for any persisted count up to 3 (SC-266, SC-276).
ON_SCHEDULE_SECONDS = 56
HELD_BACK_AT_56_SECONDS = 4 * PULSE_PAISE


async def _start_on_schedule(superuser: asyncpg.Connection, call_id: uuid.UUID) -> None:
    await superuser.execute(
        "UPDATE call_sessions SET started_at = NOW() - make_interval(secs => $2) WHERE call_id = $1",
        call_id,
        ON_SCHEDULE_SECONDS,
    )


async def _funded_tenant(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
    paise: int,
) -> tuple[Tenant, Tracked]:
    """A prepaid tenant whose ledger holds ``paise``, loaded into Redis the way production does."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, paise)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
    assert await wallet_int(cluster, tenant.key) == paise
    return tenant, tracked


async def _as_app(
    app_connection: asyncpg.Connection, tenant: Tenant, statement: str, *arguments: object
) -> str:
    """Run one statement as the runtime role, inside the tenant's row-level security context."""
    try:
        async with app_connection.transaction():
            await app_connection.execute(
                "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant.tenant_id)
            )
            status: str = await app_connection.execute(statement, *arguments)
    except asyncpg.PostgresError as error:
        return f"refused: {error.sqlstate} {error.__class__.__name__}"
    return f"accepted ({status})"


async def _as_platform(
    platform_pool: asyncpg.Pool, tenant: Tenant, statement: str, *arguments: object
) -> str:
    """Run one statement as the settlement and platform role, in the tenant's context."""
    try:
        async with platform_pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant.tenant_id))
            status: str = await conn.execute(statement, *arguments)
    except asyncpg.PostgresError as error:
        return f"refused: {error.sqlstate} {error.__class__.__name__}"
    return f"accepted ({status})"


# ---------------------------------------------------------------------------------------------
# SG4-1. MAJOR. SPEC GAP. SC-284, SC-266 ("No overdraft is accepted"), Doc 13:67. Characterisation.
# SC-284's set rests on the status meaning "never answered", and nothing in the database holds it to
# that. The runtime role may write any status and any persisted count: a call that has reserved pulses
# can be written as REJECTED_INSUFFICIENT_FUNDS (a reasonable label for a call ended mid-way because the
# next pulse could not be reserved, FR-17) or moved from IN_PROGRESS back to NO_ANSWER (an out-of-order
# carrier event). With the pulse count not yet persisted, the rebuild then holds back nothing, as RT3-10
# did. The written Wave 1 obligation is only that the first pulse waits for the answer (STATUS, SC-284).
# These assert today's behaviour, so they flip when an obligation and a guard close the gap.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status",
    ["REJECTED_INSUFFICIENT_FUNDS", "NO_ANSWER"],
    ids=["ended_for_funds_mid_call", "late_no_answer_event"],
)
async def test_characterisation_a_call_that_reserved_can_be_written_into_a_never_answered_status(
    status: str,
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    app_connection: asyncpg.Connection,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant, tracked = await _funded_tenant(cluster, scripts, superuser, platform_pool, redis_tracker, 900)
    call_a = await insert_call(superuser, tenant, pulse_cost_paise=None)
    tracked.call_ids.add(str(call_a))
    await _start_on_schedule(superuser, call_a)
    for pulse in (1, 2, 3):
        assert (await reserve(scripts, tenant.key, str(call_a), pulse)).code == "PULSE_RESERVED_OK"
    assert await wallet_int(cluster, tenant.key) == 0

    # The runtime role writes the end of the call. No reserved_pulses write has landed yet.
    written = await _as_app(
        app_connection,
        tenant,
        "UPDATE call_sessions SET call_status = $2, ended_at = NOW() WHERE call_id = $1",
        call_a,
        status,
    )
    assert written.startswith("accepted"), written

    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant.key)

    call_b = await insert_call(superuser, tenant, pulse_cost_paise=None)
    tracked.call_ids.add(str(call_b))
    outcome = await reserve(scripts, tenant.key, str(call_b), 1)
    async with platform_pool.acquire() as conn:
        await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode=PREPAID,
            pulse_cost_paise=PULSE_PAISE,
            reserved_pulses=3,
            answered_seconds=90,
            ended_at=ENDED_AT,
        )
        if outcome.code == "PULSE_RESERVED_OK":
            await settle_direct(
                conn,
                tenant_id=tenant.tenant_id,
                call_id=call_b,
                billing_mode=PREPAID,
                pulse_cost_paise=PULSE_PAISE,
                reserved_pulses=1,
                answered_seconds=30,
                ended_at=ENDED_AT,
            )
    ledger = await ledger_of(platform_pool, tenant)
    print(
        f"\n3 pulses reserved, 0 persisted, the runtime role writes {status}: {written}; held back "
        f"{result.open_reservations_paise}, rebuilt {rebuilt}, true spendable 0; a new call: {outcome.code}; "
        f"ledger after both calls settle: {ledger}"
    )
    assert result.open_reservations_paise == 0
    assert rebuilt == 900
    assert outcome.code == "PULSE_RESERVED_OK"
    assert ledger == -PULSE_PAISE


async def test_characterisation_the_runtime_role_can_lower_a_persisted_pulse_count_and_end_unanswered(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
) -> None:
    """The same gap with a persisted count: the runtime role can set it back to 0 and end the call."""
    tenant = await create_tenant(superuser)
    call = await insert_call(
        superuser, tenant, status="IN_PROGRESS", reserved_pulses=2, pulse_cost_paise=None
    )
    await _start_on_schedule(superuser, call)
    before = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)
    written = await _as_app(
        app_connection,
        tenant,
        "UPDATE call_sessions SET reserved_pulses = 0, call_status = 'NO_ANSWER' WHERE call_id = $1",
        call,
    )
    after = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)
    print(
        f"\nIN_PROGRESS with 2 persisted pulses, held back {before}; runtime role writes 0 and NO_ANSWER: {written}; held back {after}"
    )
    assert before == HELD_BACK_AT_56_SECONDS
    assert written.startswith("accepted"), written
    assert after == 0


# ---------------------------------------------------------------------------------------------
# RT4-17. MINOR. DEFECT. SC-285 ("A prepaid call's pulse_cost_paise is exactly 300, enforced by the
# database"), FR-01. trg_call_pulse_cost_guard checks a call's price only when the call row's price is
# written, against the account's mode at that moment. Moving the account to prepaid afterwards is not
# checked against its unsettled calls. A postpaid tenant converted to prepaid keeps a call at its old
# price, and arohha_platform can do the same on purpose in three writes. The rebuild then holds back at
# that price, and the journal refuses the call's settlement, so the reconciler can never close it.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("starts_prepaid", "call_price", "label"),
    [(False, 225, "postpaid_contract_converted"), (True, 1, "platform_flips_the_mode_around_a_write")],
    ids=["postpaid_contract_converted", "platform_flips_the_mode_around_a_write"],
)
async def test_rt4_17_a_prepaid_accounts_unsettled_call_is_held_to_300_paise(
    starts_prepaid: bool,
    call_price: int,
    label: str,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    if starts_prepaid:
        # A prepaid tenant: the platform role moves it to postpaid at the same rate first.
        tenant = await create_tenant(superuser)
        flipped = await _as_platform(
            platform_pool,
            tenant,
            "UPDATE billing_accounts SET billing_mode = 'POSTPAID_ENTERPRISE' WHERE tenant_id = $1",
            tenant.tenant_id,
        )
        print(f"\n{label}: prepaid account moved to postpaid at 600 paise a minute: {flipped}")
    else:
        # An enterprise contract at 450 paise a minute, 225 a pulse (Doc 05:13), later moved to prepaid.
        tenant = await create_tenant(superuser, billing_mode=POSTPAID, rate_per_minute_paise=450)
    call = await insert_call(
        superuser, tenant, status="COMPLETED_RESOLVED", reserved_pulses=2, pulse_cost_paise=None
    )
    await _start_on_schedule(superuser, call)
    priced = await _as_platform(
        platform_pool,
        tenant,
        "UPDATE call_sessions SET pulse_cost_paise = $2 WHERE call_id = $1",
        call,
        call_price,
    )
    converted = await _as_platform(
        platform_pool,
        tenant,
        "UPDATE billing_accounts SET billing_mode = 'PREPAID_WALLET', rate_per_minute_paise = 600, "
        "credit_limit_paise = 0 WHERE tenant_id = $1",
        tenant.tenant_id,
    )
    mode = await superuser.fetchval(
        "SELECT billing_mode FROM billing_accounts WHERE tenant_id = $1", tenant.tenant_id
    )
    stored = await superuser.fetchval("SELECT pulse_cost_paise FROM call_sessions WHERE call_id = $1", call)
    held_back = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)

    # What the reconciler's lost-settlement pass would post: the account's mode, the row's price.
    billed = billed_pulses(45, 2)
    settlement = CallSettlement(
        event_id=uuid.uuid4(),
        tenant_id=tenant.tenant_id,
        call_id=call,
        billing_mode=mode,
        pulse_cost_paise=stored,
        reserved_pulses=2,
        billed_pulses=billed,
        charged_paise=charge_paise(billed, stored),
        refund_paise=0,
        answered_seconds=45,
        ended_at=ENDED_AT,
        settled_by="RECONCILER",
    )
    try:
        async with platform_pool.acquire() as conn:
            await post_call_settlement(conn, settlement)
        settled = "settled"
    except SettlementRejectedError as error:
        settled = f"refused: {error}"
    print(
        f"\n{label}: call priced at {call_price} while postpaid: {priced}; account moved to prepaid: "
        f"{converted}; mode now {mode}; call row now {stored} paise a pulse; rebuild holds back "
        f"{held_back} (1,200 at 300 paise); settlement as the reconciler would post it: {settled}"
    )
    assert converted.startswith("refused") or stored in (PULSE_PAISE, None), (
        f"a prepaid account holds an unsettled call at {stored} paise a pulse (SC-285, FR-01)"
    )


# ---------------------------------------------------------------------------------------------
# Could not break.
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", COULD_HAVE_RESERVED)
async def test_could_not_break_every_status_that_could_have_reserved_is_held_back_with_nothing_persisted(
    status: str, superuser: asyncpg.Connection
) -> None:
    """SC-284: whatever the persisted count, an unsettled call that could have reserved is held back."""
    tenant = await create_tenant(superuser)
    call = await insert_call(superuser, tenant, status=status, reserved_pulses=0, pulse_cost_paise=None)
    await _start_on_schedule(superuser, call)
    held_back = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)
    print(f"\n{status}, 0 persisted, 56 s old: held back {held_back}")
    assert held_back == HELD_BACK_AT_56_SECONDS


@pytest.mark.parametrize("status", NEVER_ANSWERED)
async def test_could_not_break_a_never_answered_status_holds_back_only_what_it_persisted(
    status: str, superuser: asyncpg.Connection
) -> None:
    """SC-284: nothing for a never-answered call with no pulses, and the full schedule once one is saved."""
    tenant = await create_tenant(superuser)
    empty = await insert_call(superuser, tenant, status=status, reserved_pulses=0, pulse_cost_paise=None)
    await _start_on_schedule(superuser, empty)
    nothing = await open_call_reservations_paise(superuser, tenant.tenant_id, PULSE_PAISE)
    other = await create_tenant(superuser)
    persisted = await insert_call(superuser, other, status=status, reserved_pulses=2, pulse_cost_paise=None)
    await _start_on_schedule(superuser, persisted)
    held = await open_call_reservations_paise(superuser, other.tenant_id, PULSE_PAISE)
    print(f"\n{status}: 0 persisted holds back {nothing}; 2 persisted holds back {held}")
    assert nothing == 0
    assert held == HELD_BACK_AT_56_SECONDS


@pytest.mark.parametrize("status", ["ESCALATED_NEEDS_YOU", "BYPASSED_TO_HUMAN", "FAILED"])
async def test_could_not_break_rt3_10_with_every_other_finished_status(
    status: str,
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """RT3-10 used COMPLETED_RESOLVED. The other finished statuses are held back the same way."""
    tenant, tracked = await _funded_tenant(cluster, scripts, superuser, platform_pool, redis_tracker, 900)
    call_a = await insert_call(superuser, tenant, pulse_cost_paise=None)
    tracked.call_ids.add(str(call_a))
    await _start_on_schedule(superuser, call_a)
    for pulse in (1, 2, 3):
        assert (await reserve(scripts, tenant.key, str(call_a), pulse)).code == "PULSE_RESERVED_OK"
    await superuser.execute(
        "UPDATE call_sessions SET call_status = $2, ended_at = NOW() WHERE call_id = $1", call_a, status
    )
    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant.key)
    call_b = await insert_call(superuser, tenant, pulse_cost_paise=None)
    tracked.call_ids.add(str(call_b))
    outcome = await reserve(scripts, tenant.key, str(call_b), 1)
    print(
        f"\n{status}, 3 reserved, 0 persisted: held back {result.open_reservations_paise}, "
        f"rebuilt {rebuilt}; a new call: {outcome.code}"
    )
    assert rebuilt <= 0
    assert outcome.code == "INSUFFICIENT_FUNDS"


async def test_could_not_break_the_runtime_role_cannot_insert_a_call_with_a_price(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection
) -> None:
    """SC-285: arohha_app holds no grant on the column, for INSERT as well as UPDATE (RT3-11)."""
    tenant = await create_tenant(superuser)
    outcome = await _as_app(
        app_connection,
        tenant,
        """
        INSERT INTO call_sessions (call_id, tenant_id, fact_graph_id, voice_model_id, direction, caller_e164,
            did_or_trunk_e164, trai_series_route, call_status, pulse_cost_paise)
        VALUES ($1, $2, $3, $4, 'INBOUND', '+919800001111', '+914047362901',
            'INBOUND_DEDICATED_DID', 'IN_PROGRESS', 1)
        """,
        uuid.uuid4(),
        tenant.tenant_id,
        tenant.fact_graph_id,
        GA_VOICE_MODEL_ID,
    )
    print(f"\narohha_app inserts a call priced at 1 paisa: {outcome}")
    assert outcome.startswith("refused: 42501")


async def test_could_not_break_replica_mode_does_not_switch_the_price_guard_off(
    superuser: asyncpg.Connection,
) -> None:
    """The guard is ENABLE ALWAYS, so a session in replica mode, which skips ordinary triggers, is held too."""
    tenant = await create_tenant(superuser)
    call = await insert_call(superuser, tenant, pulse_cost_paise=None)
    async with superuser.transaction():
        await superuser.execute("SET LOCAL session_replication_role = replica")
        try:
            await superuser.execute("UPDATE call_sessions SET pulse_cost_paise = 1 WHERE call_id = $1", call)
            outcome = "accepted"
        except asyncpg.PostgresError as error:
            outcome = f"refused: {error.sqlstate}"
    stored = await superuser.fetchval("SELECT pulse_cost_paise FROM call_sessions WHERE call_id = $1", call)
    print(f"\nsuperuser in replica mode sets a prepaid call to 1 paisa: {outcome}; stored {stored}")
    assert outcome == f"refused: {CALL_COST_BLOCKED}"
    assert stored is None
