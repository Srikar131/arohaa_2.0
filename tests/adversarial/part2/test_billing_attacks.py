"""Billing attacks on real PostgreSQL 16 and the real Redis Cluster (Red-Team Part 2, scope item 2).

Requirements under attack: FR-01 (300 paise per 30-second pulse, whole paise), FR-17 (return unused
reserved paise), FR-24 (GST stays off the wallet), SC-026/SC-028, Doc 05 sections 1 and 4, ADR-005.
Redis loss is simulated by deleting one tenant's keys, never by FLUSHALL, because the cluster is
shared. Every test starts from a real ledger and goes through the real scripts, settler and reconciler.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import random
import uuid
from collections.abc import Callable
from typing import Any

import asyncpg
import pytest
from billing.journal import (
    SettlementRejectedError,
    ledger_balance_paise,
    post_call_settlement,
    post_wallet_topup,
    settle_direct,
)
from billing.keyspace import (
    credit_applied_key,
    lease_key,
    open_calls_key,
    settlements_key,
    wallet_key,
    wallet_rebuilt_key,
)
from billing.rebuild import rebuild_wallet
from billing.reconciler import Reconciler
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from billing.settler import Settler
from billing.wallet import register_tenant_activity, settle_call
from part2_support import (
    PULSE_PAISE,
    Tenant,
    Tracked,
    backdate_heartbeat,
    create_tenant,
    drop_tenant_redis_state,
    insert_call,
    reserve,
    wallet_int,
)
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import ResponseError

from arohha_contracts.generated.billing_v1 import CallSettlement

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

ENDED_AT = "2026-11-09T12:00:00+00:00"
ENDED_AT_TIME = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)
LONG_AGO = dt.datetime(2026, 11, 8, 10, 0, tzinfo=dt.UTC)


async def topup(
    pool: asyncpg.Pool, tenant: Tenant, paise: int, *, payment_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    pay_id = payment_id or uuid.uuid4()
    async with pool.acquire() as conn:
        return await post_wallet_topup(
            conn,
            tenant_id=tenant.tenant_id,
            payment_id=pay_id,
            amount_paise=paise,
            provider="MOCK_PROVIDER_NOT_FOR_PROD",
            provider_payment_id=f"pay_rt2_{pay_id.hex}",
        )


async def load_wallet_from_ledger(
    cluster: RedisCluster,
    scripts: BillingScripts,
    pool: asyncpg.Pool,
    tenant: Tenant,
    track: Callable[..., Tracked],
) -> Tracked:
    """Loads Redis the only way production does: a rebuild from the ledger."""
    tracked = track(tenant.key)
    async with pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    assert result.status == "LOADED", result
    return tracked


async def journal_rows(superuser: asyncpg.Connection, tenant: Tenant) -> list[dict[str, Any]]:
    rows = await superuser.fetch(
        """
        SELECT entry_seq, reference_type, reference_id, debit_account, credit_account, amount_paise,
               balance_after_paise, metadata
        FROM ledger_journal_entries
        WHERE tenant_id = $1
        ORDER BY entry_seq
        """,
        tenant.tenant_id,
    )
    return [dict(row) for row in rows]


async def ledger_of(pool: asyncpg.Pool, tenant: Tenant) -> int:
    async with pool.acquire() as conn:
        return await ledger_balance_paise(conn, tenant.tenant_id)


# -------------------------------------------------------------------------------------------------
# Whole paise and exactly 300 paise per pulse (FR-01, Doc 05 section 1)
# -------------------------------------------------------------------------------------------------

_ALLOWED_FRACTIONAL_COLUMNS = {
    ("voice_model_registry", "mos_overall"),
    ("voice_model_registry", "mos_code_switch"),
    ("voice_model_registry", "mos_8khz_cellular"),
    ("voice_model_registry", "caller_repeat_ask_rate_pct"),
    ("voice_model_registry", "caller_hangup_under_5s_pct"),
    ("call_sessions", "live_mos_estimate"),
    ("call_cogs_audit", "asr_audio_seconds"),
    ("call_cogs_audit", "asr_speech_seconds"),
    ("call_cogs_audit", "infra_worker_seconds"),
    ("call_cogs_audit", "gross_margin_percentage"),
}


async def test_money_is_stored_as_bigint_paise_and_no_float_type_exists_in_the_schema(
    superuser: asyncpg.Connection,
) -> None:
    rows = await superuser.fetch(
        """
        SELECT c.relname::text AS table_name, a.attname::text AS column_name,
               format_type(a.atttypid, a.atttypmod) AS type_name
        FROM pg_attribute AS a
        JOIN pg_class AS c ON c.oid = a.attrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
        """
    )
    money = [row for row in rows if "paise" in row["column_name"] or row["column_name"] == "subpaise"]
    assert len(money) >= 17, "the catalog query must find the money columns"
    not_bigint = [dict(row) for row in money if row["type_name"] != "bigint"]
    float_types = [
        dict(row)
        for row in rows
        if row["type_name"] in ("real", "double precision", "money", "float4", "float8")
    ]
    fractional = {
        (row["table_name"], row["column_name"]) for row in rows if row["type_name"].startswith("numeric")
    }
    print(f"\nmoney columns checked: {len(money)}; not BIGINT: {not_bigint}")
    print(f"float or money types anywhere in the schema: {float_types}")
    print(f"NUMERIC columns (exact, none hold money): {sorted(fractional)}")
    assert not_bigint == []
    assert float_types == []
    assert fractional == _ALLOWED_FRACTIONAL_COLUMNS, (
        f"unreviewed fractional columns: {fractional - _ALLOWED_FRACTIONAL_COLUMNS}"
    )


BAD_AMOUNTS = [
    "1.5",
    "300.0",
    "3e2",
    "-300",
    "0x12C",
    " 300",
    "300 ",
    "",
    "1" * 16,
    "NaN",
    "Infinity",
    "300\n",
]


@pytest.mark.parametrize("bad", BAD_AMOUNTS)
async def test_every_script_refuses_anything_but_exact_whole_paise(
    cluster: RedisCluster, scripts: BillingScripts, redis_tracker: Callable[..., Tracked], bad: str
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    event = str(uuid.uuid4())
    redis_tracker(tenant, calls=(call,), events=(event,))
    await cluster.set(wallet_key(tenant), "900")
    await reserve(scripts, tenant, call, 1)  # a valid lease to settle against

    attempts: list[tuple[str, tuple[str, ...], tuple[object, ...]]] = [
        (
            "credit_wallet",
            (wallet_key(tenant), credit_applied_key(tenant, event), wallet_rebuilt_key(tenant)),
            (bad, 3600),
        ),
        (
            "reserve_pulse",
            (
                wallet_key(tenant),
                lease_key(tenant, str(uuid.uuid4())),
                open_calls_key(tenant),
                wallet_rebuilt_key(tenant),
            ),
            (str(uuid.uuid4()), 1, bad, "PREPAID_WALLET", 0, 3600, "w"),
        ),
        ("load_wallet", (wallet_key(tenant), wallet_rebuilt_key(tenant)), (bad, 3600)),
        ("true_up_wallet", (wallet_key(tenant), wallet_rebuilt_key(tenant)), ("0", bad, 3600)),
        (
            "settle_call",
            (
                wallet_key(tenant),
                lease_key(tenant, call),
                open_calls_key(tenant),
                settlements_key(tenant),
                wallet_rebuilt_key(tenant),
            ),
            (str(uuid.uuid4()), tenant, call, bad, ENDED_AT, "WORKER", 3600, ""),
        ),
    ]
    before = await cluster.get(wallet_key(tenant))
    for name, keys, args in attempts:
        # load_wallet and true_up_wallet take a signed balance on purpose (a postpaid wallet can be
        # negative), so a negative number is a valid input for them and is not an attack.
        if bad == "-300" and name in {"load_wallet", "true_up_wallet"}:
            continue
        with pytest.raises(ResponseError):
            await scripts.call(name, keys, args)
        assert await cluster.get(wallet_key(tenant)) == before, f"{name} changed the wallet on {bad!r}"


async def test_a_prepaid_tenant_cannot_be_rated_at_anything_but_600_paise_per_minute(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection
) -> None:
    """FR-01, Doc 05:4 and 05:10: prepaid retail is exactly ₹6.00/min, 300 paise per pulse."""
    tenant = await create_tenant(superuser)
    outcomes: list[str] = []
    for rate in (500, 700):
        try:
            await platform_connection.execute(
                "UPDATE billing_accounts SET rate_per_minute_paise = $1 WHERE tenant_id = $2",
                rate,
                tenant.tenant_id,
            )
            outcomes.append(f"rate {rate}: ACCEPTED")
        except asyncpg.CheckViolationError:
            outcomes.append(f"rate {rate}: refused")
    print(f"\nprepaid rate change as arohha_platform: {outcomes}")
    assert all(outcome.endswith("refused") for outcome in outcomes), outcomes


@pytest.mark.parametrize(
    ("answered", "billed"),
    [(0, 0), (1, 1), (29, 1), (30, 1), (31, 2), (48, 2), (60, 2), (61, 3), (120, 4), (121, 4), (999999, 4)],
)
async def test_billing_is_per_started_pulse_exact_and_unused_paise_return(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
    answered: int,
    billed: int,
) -> None:
    """SC-028: billed = ceil(answered/30), minimum 1 for an answered call, capped at reserved."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    await topup(platform_pool, tenant, 3000)
    async with platform_pool.acquire() as conn:
        event = await conn.fetchval(
            "SELECT event_id FROM outbox_events WHERE tenant_id = $1 AND status = 'PENDING' ORDER BY created_at LIMIT 1",
            tenant.tenant_id,
        )
        tracked.credit_events.add(str(event))
        assert await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    await register_tenant_activity(cluster, tenant.key)

    call = await insert_call(superuser, tenant, reserved_pulses=0)
    call_key = str(call)
    tracked.call_ids.add(call_key)
    for pulse in range(1, 5):
        outcome = await reserve(scripts, tenant.key, call_key, pulse)
        assert outcome.code == "PULSE_RESERVED_OK", outcome
    await superuser.execute("UPDATE call_sessions SET reserved_pulses = 4 WHERE call_id = $1", call)
    assert await wallet_int(cluster, tenant.key) == 1800

    settled = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=call_key,
        event_id=str(uuid.uuid4()),
        answered_seconds=answered,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED", settled
    assert settled.billed_pulses == billed
    assert settled.charged_paise == billed * PULSE_PAISE
    assert settled.refund_paise == (4 - billed) * PULSE_PAISE
    assert await wallet_int(cluster, tenant.key) == 3000 - billed * PULSE_PAISE

    settler = Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-{uuid.uuid4().hex[:8]}")
    assert await settler.settle_tenant(tenant.key) == 1

    ledger = await ledger_of(platform_pool, tenant)
    assert ledger == 3000 - billed * PULSE_PAISE, "journal and wallet disagree"
    assert await wallet_int(cluster, tenant.key) == ledger
    row = await superuser.fetchrow(
        "SELECT billed_pulses, charged_amount_paise, settled_by FROM call_sessions WHERE call_id = $1", call
    )
    assert row is not None
    assert row["billed_pulses"] == billed
    assert row["charged_amount_paise"] == billed * PULSE_PAISE
    assert row["settled_by"] == "WORKER"
    entries = await journal_rows(superuser, tenant)
    settlement_rows = [entry for entry in entries if entry["reference_type"] == "CALL_SETTLEMENT"]
    assert len(settlement_rows) == (0 if billed == 0 else 1)
    if billed:
        entry = settlement_rows[0]
        assert entry["amount_paise"] == billed * PULSE_PAISE
        assert entry["debit_account"] == "CUSTOMER_WALLET"
        assert entry["credit_account"] == "REVENUE_VOICE_PULSES"


# -------------------------------------------------------------------------------------------------
# Double entry, idempotency and duplicates (Doc 05 section 4, SC-015, SC-023, ADR-005)
# -------------------------------------------------------------------------------------------------


def _check_double_entry(entries: list[dict[str, Any]]) -> int:
    """Every entry balances itself and the running balance is consistent. Returns the final balance."""
    running = 0
    for entry in entries:
        assert entry["debit_account"] != entry["credit_account"], entry
        assert entry["amount_paise"] > 0, entry
        if entry["credit_account"] == "CUSTOMER_WALLET":
            running += entry["amount_paise"]
        elif entry["debit_account"] == "CUSTOMER_WALLET":
            running -= entry["amount_paise"]
        else:
            raise AssertionError(f"an entry that does not touch the wallet: {entry}")
        assert entry["balance_after_paise"] == running, f"balance_after chain broke at {entry}"
    return running


async def test_double_entry_invariants_under_concurrent_settlers_top_ups_and_replays(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    await register_tenant_activity(cluster, tenant.key)

    # Five top-ups of 6000 paise, each posted twice at once, as a replayed webhook would.
    payment_ids = [uuid.uuid4() for _ in range(5)]
    posted = await asyncio.gather(
        *(topup(platform_pool, tenant, 6000, payment_id=payment) for payment in payment_ids for _ in range(2))
    )
    events = [event for event in posted if event is not None]
    assert len(events) == 5, f"each payment must post once, got {len(events)} of 10"
    tracked.credit_events.update(str(event) for event in events)

    async def deliver(event_id: uuid.UUID) -> str:
        async with platform_pool.acquire() as conn:
            return await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event_id)

    delivered = await asyncio.gather(
        *(deliver(event) for event in events), *(deliver(event) for event in events)
    )
    assert delivered.count("DELIVERED") >= 5
    assert await wallet_int(cluster, tenant.key) == 30000
    assert await ledger_of(platform_pool, tenant) == 30000

    # Twenty concurrent calls, reserved and settled, consumed by two settlers at once.
    rng = random.Random(20251109)  # noqa: S311 - reproducible test data
    call_ids = [await insert_call(superuser, tenant) for _ in range(20)]
    tracked.call_ids.update(str(call) for call in call_ids)

    async def one_call(call: uuid.UUID) -> int:
        pulses = rng.randrange(1, 4)
        for pulse in range(1, pulses + 1):
            outcome = await reserve(scripts, tenant.key, str(call), pulse)
            assert outcome.code == "PULSE_RESERVED_OK", outcome
        answered = rng.choice([1, 15, 30, 31, 59, 60, 61, 89, 90])
        settled = await settle_call(
            scripts,
            tenant_id=tenant.key,
            call_id=str(call),
            event_id=str(uuid.uuid4()),
            answered_seconds=answered,
            ended_at=ENDED_AT,
            settled_by="WORKER",
        )
        assert settled.code == "SETTLED", settled
        return settled.charged_paise

    charged = await asyncio.gather(*(one_call(call) for call in call_ids))

    settlers = [
        Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-a-{uuid.uuid4().hex[:6]}"),
        Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-b-{uuid.uuid4().hex[:6]}"),
    ]
    await asyncio.gather(settlers[0].settle_tenant(tenant.key), settlers[1].settle_tenant(tenant.key))
    while await cluster.xlen(settlements_key(tenant.key)) > 0:
        await asyncio.gather(*(settler.settle_tenant(tenant.key) for settler in settlers))
    print(
        f"\nsettlement entries still in the stream after two settlers: {await cluster.xlen(settlements_key(tenant.key))}"
    )

    entries = await journal_rows(superuser, tenant)
    final = _check_double_entry(entries)
    settlement_rows = [entry for entry in entries if entry["reference_type"] == "CALL_SETTLEMENT"]
    topup_rows = [entry for entry in entries if entry["reference_type"] == "WALLET_TOPUP"]
    print(
        f"journal: {len(entries)} entries ({len(settlement_rows)} settlements, {len(topup_rows)} top-ups), "
        f"total charged {sum(charged)} paise, final balance {final}"
    )
    assert len(settlement_rows) == len([amount for amount in charged if amount > 0])
    assert len({entry["reference_id"] for entry in settlement_rows}) == len(settlement_rows), (
        "a call was journalled twice"
    )
    assert len(topup_rows) == 5, "a replayed payment was journalled twice"
    assert sum(entry["amount_paise"] for entry in settlement_rows) == sum(charged)

    ledger = await ledger_of(platform_pool, tenant)
    reporting = await superuser.fetchval(
        "SELECT wallet_balance_paise FROM billing_accounts WHERE tenant_id = $1", tenant.tenant_id
    )
    charged_in_calls = await superuser.fetchval(
        "SELECT COALESCE(SUM(charged_amount_paise), 0)::bigint FROM call_sessions WHERE tenant_id = $1",
        tenant.tenant_id,
    )
    assert ledger == final == 30000 - sum(charged)
    assert reporting == ledger, "the reporting copy drifted"
    assert await wallet_int(cluster, tenant.key) == ledger
    assert charged_in_calls == sum(charged)


async def test_settlement_replays_and_retries_change_nothing(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 3000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
    await register_tenant_activity(cluster, tenant.key)

    call = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call))
    await reserve(scripts, tenant.key, str(call), 1)
    await reserve(scripts, tenant.key, str(call), 2)
    first = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call),
        event_id=str(uuid.uuid4()),
        answered_seconds=40,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert first.code == "SETTLED"
    # A retried settle with a new event id, and a retry of a reservation on the closed call.
    retried = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call),
        event_id=str(uuid.uuid4()),
        answered_seconds=90,
        ended_at=ENDED_AT,
        settled_by="RECONCILER",
    )
    assert retried.code == "ALREADY_SETTLED"
    assert (retried.billed_pulses, retried.charged_paise) == (first.billed_pulses, first.charged_paise)
    assert await cluster.xlen(settlements_key(tenant.key)) == 1, (
        "a retried settle wrote a second stream entry"
    )
    late = await reserve(scripts, tenant.key, str(call), 1)
    assert late.code == "LEASE_SETTLED"

    settler = Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-{uuid.uuid4().hex[:8]}")
    assert await settler.settle_tenant(tenant.key) == 1

    balance_before_replay = await ledger_of(platform_pool, tenant)
    settlement = CallSettlement(
        event_id=uuid.uuid4(),
        tenant_id=tenant.tenant_id,
        call_id=call,
        billing_mode="PREPAID_WALLET",
        pulse_cost_paise=PULSE_PAISE,
        reserved_pulses=2,
        billed_pulses=2,
        charged_paise=600,
        refund_paise=0,
        answered_seconds=40,
        ended_at=ENDED_AT_TIME,
        settled_by="WORKER",
    )
    async with platform_pool.acquire() as conn:
        for _ in range(3):
            result = await post_call_settlement(conn, settlement)
            assert result.journal_entry_written is False
    assert await ledger_of(platform_pool, tenant) == balance_before_replay
    entries = await journal_rows(superuser, tenant)
    assert len([entry for entry in entries if entry["reference_type"] == "CALL_SETTLEMENT"]) == 1
    _check_double_entry(entries)


async def test_top_up_replay_from_ten_connections_credits_once(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    payment = uuid.uuid4()
    results = await asyncio.gather(
        *(topup(platform_pool, tenant, 60000, payment_id=payment) for _ in range(10))
    )
    events = [result for result in results if result is not None]
    print(f"\nsame payment posted 10 times at once: {len(events)} journal entries")
    assert len(events) == 1, results
    tracked.credit_events.add(str(events[0]))

    async def deliver() -> str:
        async with platform_pool.acquire() as conn:
            return await deliver_wallet_credit(scripts, conn, tenant.tenant_id, events[0])

    deliveries = await asyncio.gather(*(deliver() for _ in range(6)))
    assert await wallet_int(cluster, tenant.key) == 60000, deliveries
    assert await ledger_of(platform_pool, tenant) == 60000
    assert len(await journal_rows(superuser, tenant)) == 1


async def test_same_gateway_payment_with_a_new_internal_id_cannot_double_credit(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    async with platform_pool.acquire() as conn:
        first = await post_wallet_topup(
            conn,
            tenant_id=tenant.tenant_id,
            payment_id=uuid.uuid4(),
            amount_paise=60000,
            provider="MOCK_PROVIDER_NOT_FOR_PROD",
            provider_payment_id="pay_replay_same_gateway_id",
        )
        assert first is not None
        with pytest.raises(asyncpg.UniqueViolationError):
            await post_wallet_topup(
                conn,
                tenant_id=tenant.tenant_id,
                payment_id=uuid.uuid4(),
                amount_paise=60000,
                provider="MOCK_PROVIDER_NOT_FOR_PROD",
                provider_payment_id="pay_replay_same_gateway_id",
            )
    assert await ledger_of(platform_pool, tenant) == 60000


async def test_a_settlement_whose_arithmetic_does_not_hold_is_refused(
    superuser: asyncpg.Connection, platform_pool: asyncpg.Pool
) -> None:
    tenant = await create_tenant(superuser)
    call = await insert_call(superuser, tenant)
    base: dict[str, object] = {
        "event_id": uuid.uuid4(),
        "tenant_id": tenant.tenant_id,
        "call_id": call,
        "billing_mode": "PREPAID_WALLET",
        "pulse_cost_paise": PULSE_PAISE,
        "reserved_pulses": 2,
        "billed_pulses": 2,
        "charged_paise": 600,
        "refund_paise": 0,
        "answered_seconds": 40,
        "ended_at": ENDED_AT_TIME,
        "settled_by": "WORKER",
    }
    forged = [
        {**base, "billed_pulses": 3, "charged_paise": 900},  # billed exceeds reserved
        {**base, "charged_paise": 599},  # charge is not billed x cost
        {
            **base,
            "billed_pulses": 1,
            "charged_paise": 300,
            "refund_paise": 301,
        },  # refund exceeds unstarted pulses
    ]
    async with platform_pool.acquire() as conn:
        for fields in forged:
            with pytest.raises(SettlementRejectedError):
                await post_call_settlement(conn, CallSettlement(**fields))
    assert (
        await superuser.fetchval(
            "SELECT count(*) FROM ledger_journal_entries WHERE tenant_id = $1", tenant.tenant_id
        )
        == 0
    )


# -------------------------------------------------------------------------------------------------
# Reservation expiry and the return of unused paise (FR-17, SC-028, ADR-005 reconciler)
# -------------------------------------------------------------------------------------------------


async def test_a_dead_workers_call_is_billed_from_the_lease_and_the_rest_refunded(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 3000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
    await register_tenant_activity(cluster, tenant.key)

    call = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call))
    for pulse in (1, 2, 3):
        await reserve(scripts, tenant.key, str(call), pulse)
    await superuser.execute("UPDATE call_sessions SET reserved_pulses = 3 WHERE call_id = $1", call)
    assert await wallet_int(cluster, tenant.key) == 2100
    # The worker's last heartbeat was 60 s ago, 31 s into the call: two started pulses, one unused.
    await backdate_heartbeat(cluster, tenant.key, str(call), heartbeat_age_ms=60_000, answered_ms=31_000)

    reconciler = Reconciler(cluster, scripts, platform_pool)
    settled = await reconciler.settle_dead_workers(tenant.key)
    assert settled == [str(call)]
    assert await wallet_int(cluster, tenant.key) == 2400, "the one unused pulse must come back"
    settler = Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-{uuid.uuid4().hex[:8]}")
    assert await settler.settle_tenant(tenant.key) == 1
    assert await ledger_of(platform_pool, tenant) == 2400
    row = await superuser.fetchrow(
        "SELECT billed_pulses, settled_by, call_status FROM call_sessions WHERE call_id = $1", call
    )
    assert row is not None
    assert row["billed_pulses"] == 2
    assert row["settled_by"] == "RECONCILER"


async def test_an_expired_lease_leaves_reserved_paise_stranded_and_only_the_drift_alarm_says_so(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """Characterization (SPEC GAP, see the report): nothing returns paise when a lease outlives its reconciler.

    Reconciler down past the 3600 s lease TTL, or the lease lost alone. FR-17 and ADR-005 define the
    return of unused paise for the settle and dead-worker paths only, so this states what happens.
    """
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 3000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
    # Clears the rebuilt flag, as the reconciler does after a rebuild, so a true-up cannot help.
    reconciler = Reconciler(cluster, scripts, platform_pool, orphan_silence_seconds=0)
    assert (await reconciler.true_up(tenant.key)).status == "TRUED_UP"

    call = await insert_call(superuser, tenant, started_at=LONG_AGO, last_billing_sync_at=LONG_AGO)
    tracked.call_ids.add(str(call))
    await reserve(scripts, tenant.key, str(call), 1)
    await reserve(scripts, tenant.key, str(call), 2)
    await superuser.execute("UPDATE call_sessions SET reserved_pulses = 2 WHERE call_id = $1", call)
    assert await wallet_int(cluster, tenant.key) == 2400

    await cluster.delete(lease_key(tenant.key, str(call)))  # the lease TTL elapsed with no settlement

    assert await reconciler.settle_dead_workers(tenant.key) == []
    billed, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    drift_first = await reconciler.check_drift(tenant.key)
    drift_second = await reconciler.check_drift(tenant.key)
    wallet_after = await wallet_int(cluster, tenant.key)
    ledger_after = await ledger_of(platform_pool, tenant)
    print(
        f"\nlease expired before settlement: billed={billed} flagged={flagged} wallet={wallet_after} "
        f"ledger={ledger_after} drift={drift_first.drift_paise}/{drift_second.drift_paise} alerted={drift_second.alerted}"
    )
    assert flagged == [str(call)], "no evidence, so the call is flagged and not charged"
    assert ledger_after == 3000, "the customer was not charged"
    assert wallet_after == 2400, "characterization: 600 paise stay out of the wallet"
    assert drift_second.drift_paise == -600
    assert drift_second.alerted is True, "the drift alarm is the only thing that notices"


# -------------------------------------------------------------------------------------------------
# Losing Redis during a live call (ADR-005 "Rebuild if Redis loses a balance")
# -------------------------------------------------------------------------------------------------


async def test_redis_loss_mid_call_recovers_exactly_with_no_overdraft_and_no_double_charge(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 3000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        assert await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    pending = await topup(platform_pool, tenant, 1000)  # committed, not yet delivered
    assert pending is not None
    tracked.credit_events.add(str(pending))
    await register_tenant_activity(cluster, tenant.key)

    call_a = await insert_call(superuser, tenant)
    call_b = await insert_call(superuser, tenant)
    tracked.call_ids.update({str(call_a), str(call_b)})
    await reserve(scripts, tenant.key, str(call_a), 1)
    await reserve(scripts, tenant.key, str(call_a), 2)
    await reserve(scripts, tenant.key, str(call_b), 1)
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = 2, last_billing_sync_at = NOW() WHERE call_id = $1",
        call_a,
    )
    true_spendable = 4000 - 900  # ledger minus the 3 pulses really reserved

    await drop_tenant_redis_state(cluster, tracked)

    renewal = await reserve(scripts, tenant.key, str(call_a), 3)
    assert renewal.code == "WALLET_NOT_LOADED", (
        "a lost wallet must trigger a rebuild, not low-balance routing"
    )
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    assert result.status == "LOADED"
    rebuilt = await wallet_int(cluster, tenant.key)
    print(
        f"\nrebuilt balance {rebuilt}, true spendable {true_spendable}, open reservations {result.open_reservations_paise}"
    )
    assert rebuilt <= true_spendable, "a rebuild can understate but must never overstate"
    # SC-266 and SC-276: (max(persisted, scheduled) + 1) x 300 per open call. Both calls are a few
    # milliseconds old, so scheduled is 1. Call A holds back (2 + 1) pulses, call B (1 + 1), 1,500
    # paise. Before the ruling this number was 2800, from (persisted + 1) alone (FR-37).
    assert result.open_reservations_paise == 1500
    assert rebuilt == 2500

    async with platform_pool.acquire() as conn:
        assert await deliver_wallet_credit(scripts, conn, tenant.tenant_id, pending) == "DELIVERED"
    assert await wallet_int(cluster, tenant.key) == rebuilt, "the pending top-up was counted twice"

    renewal = await reserve(scripts, tenant.key, str(call_a), 3)
    assert renewal.code == "PULSE_RESERVED_OK"
    closed = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call_a),
        event_id=str(uuid.uuid4()),
        answered_seconds=62,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert closed.code == "LEASE_RECOVERED"
    gone = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call_b),
        event_id=str(uuid.uuid4()),
        answered_seconds=20,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert gone.code == "LEASE_NOT_FOUND"

    async with platform_pool.acquire() as conn:
        direct_a = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_PAISE,
            reserved_pulses=3,
            answered_seconds=62,
            ended_at=ENDED_AT_TIME,
        )
        direct_b = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_b,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_PAISE,
            reserved_pulses=1,
            answered_seconds=20,
            ended_at=ENDED_AT_TIME,
        )
        # The same direct settlement again, as a retried worker would: a second call charges nothing.
        again = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_PAISE,
            reserved_pulses=3,
            answered_seconds=62,
            ended_at=ENDED_AT_TIME,
        )
    assert direct_a.journal_entry_written
    assert direct_b.journal_entry_written
    assert again.journal_entry_written is False
    ledger = await ledger_of(platform_pool, tenant)
    assert ledger == 4000 - 900 - 300

    reconciler = Reconciler(cluster, scripts, platform_pool)
    true_up = await reconciler.true_up(tenant.key)
    print(f"true-up: {true_up}, ledger {ledger}")
    assert true_up.status == "TRUED_UP"
    assert await wallet_int(cluster, tenant.key) == ledger
    assert await cluster.exists(wallet_rebuilt_key(tenant.key)) == 0
    entries = await journal_rows(superuser, tenant)
    assert _check_double_entry(entries) == ledger


async def _backdate_start_so_three_pulses_are_on_schedule(
    superuser: asyncpg.Connection, call: uuid.UUID
) -> None:
    """Moves a call's start 56 seconds back on the database's clock, so three pulses are possible.

    These two tests come from RT2-01, written when the rebuild read only the persisted copy. They
    reserved three pulses on a call whose row was milliseconds old. SC-266 and SC-276 bound the
    rebuild by what the renewal schedule allows for the elapsed time, so a state the schedule
    cannot produce no longer models a worker that is behind on its persistence (FR-37). The state
    itself is kept as ``test_a_worker_ahead_of_the_schedule_still_defeats_the_rebuild``.
    """
    await superuser.execute(
        "UPDATE call_sessions SET started_at = NOW() - INTERVAL '56 seconds' WHERE call_id = $1", call
    )


@pytest.mark.parametrize("lag", [0, 1, 2], ids=["persist_lag_0", "persist_lag_1", "persist_lag_2"])
async def test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
    lag: int,
) -> None:
    """ADR-005 rebuild step 2: "a rebuild can understate the balance but can never overstate it."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 1200)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)

    call = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call))
    await _backdate_start_so_three_pulses_are_on_schedule(superuser, call)
    for pulse in (1, 2, 3):
        outcome = await reserve(scripts, tenant.key, str(call), pulse)
        assert outcome.code == "PULSE_RESERVED_OK"
    persisted = 3 - lag
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = $1, last_billing_sync_at = NOW() WHERE call_id = $2",
        persisted,
        call,
    )
    true_spendable = 1200 - 3 * PULSE_PAISE

    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant.key)
    print(
        f"\npersist lag {lag}: persisted {persisted} of 3 reserved; ledger 1200; open reservations charged by the "
        f"rebuild {result.open_reservations_paise}; rebuilt {rebuilt}; true spendable {true_spendable}"
    )
    assert result.open_reservations_paise == 4 * PULSE_PAISE, "scheduled 3 at 56 s, plus one, at every lag"
    assert rebuilt <= true_spendable, (
        f"the rebuilt balance {rebuilt} exceeds the true spendable balance {true_spendable} "
        "(ADR-005: 'a rebuild can understate the balance but can never overstate it')"
    )


async def test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """Doc 13:67: a prepaid wallet must not overdraft. Persist lag of two renewals, then a Redis loss."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 900)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)

    call_a = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call_a))
    await _backdate_start_so_three_pulses_are_on_schedule(superuser, call_a)
    for pulse in (1, 2, 3):
        await reserve(scripts, tenant.key, str(call_a), pulse)
    # Reserved three pulses (all 900 paise). Only one renewal reached PostgreSQL before the loss.
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = 1, last_billing_sync_at = NOW() WHERE call_id = $1",
        call_a,
    )

    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)

    # A new call arrives while Redis believes 300 paise are spendable.
    call_b = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call_b))
    outcome = await reserve(scripts, tenant.key, str(call_b), 1)
    print(f"\na new call after the rebuild: {outcome}")
    assert outcome.code == "INSUFFICIENT_FUNDS", "nothing is spendable once 4 pulses are held back"

    async with platform_pool.acquire() as conn:
        await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_PAISE,
            reserved_pulses=3,
            answered_seconds=90,
            ended_at=ENDED_AT_TIME,
        )
    if outcome.code == "PULSE_RESERVED_OK":
        async with platform_pool.acquire() as conn:
            await settle_direct(
                conn,
                tenant_id=tenant.tenant_id,
                call_id=call_b,
                billing_mode="PREPAID_WALLET",
                pulse_cost_paise=PULSE_PAISE,
                reserved_pulses=1,
                answered_seconds=30,
                ended_at=ENDED_AT_TIME,
            )
    ledger = await ledger_of(platform_pool, tenant)
    print(f"ledger after both calls: {ledger}")
    assert ledger >= 0, f"a prepaid wallet went to {ledger} paise (Doc 13:67: no overdraft)"


async def test_a_worker_ahead_of_the_schedule_still_defeats_the_rebuild(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """Characterisation. Records the assumption SC-266 rests on, so it stays visible.

    ADR-005 says the guarantee depends on the worker renewing on the schedule and that
    ``reserve_pulse.lua`` does not check it. STATUS carries this into Wave 1. This is RT2-01's
    original state: three pulses reserved on a call whose row is milliseconds old. Today the rebuild
    overstates by one pulse. When Wave 1 enforces the schedule, this test must flip.
    """
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 900)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)

    call_a = await insert_call(superuser, tenant)
    tracked.call_ids.add(str(call_a))
    for pulse in (1, 2, 3):
        assert (await reserve(scripts, tenant.key, str(call_a), pulse)).code == "PULSE_RESERVED_OK"
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = 1, last_billing_sync_at = NOW() WHERE call_id = $1",
        call_a,
    )

    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    rebuilt = await wallet_int(cluster, tenant.key)
    print(f"\nthree pulses reserved at 0 s, one persisted: rebuilt {rebuilt}, true spendable 0")
    assert rebuilt == 300, "characterisation: the bound assumes the worker follows the schedule"


async def test_a_settled_call_whose_stream_entry_died_with_redis_is_billed_once_from_postgres_evidence(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 3000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)

    call = await insert_call(
        superuser,
        tenant,
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=48),
        last_billing_sync_at=LONG_AGO,
        reserved_pulses=2,
    )
    tracked.call_ids.add(str(call))
    await reserve(scripts, tenant.key, str(call), 1)
    await reserve(scripts, tenant.key, str(call), 2)
    settled = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call),
        event_id=str(uuid.uuid4()),
        answered_seconds=48,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED"

    # Redis is lost with the stream entry unread.
    await drop_tenant_redis_state(cluster, tracked)
    async with platform_pool.acquire() as conn:
        rebuilt = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    assert rebuilt.balance_paise <= 3000 - 600, f"rebuild overstated: {rebuilt}"

    reconciler = Reconciler(cluster, scripts, platform_pool, orphan_silence_seconds=0)
    billed, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    assert billed == [str(call)], (billed, flagged)
    assert await ledger_of(platform_pool, tenant) == 3000 - 600
    # Running the pass again must not charge a second time.
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [])
    assert await ledger_of(platform_pool, tenant) == 3000 - 600
    true_up = await reconciler.true_up(tenant.key)
    assert true_up.status == "TRUED_UP", true_up
    assert await wallet_int(cluster, tenant.key) == 3000 - 600


async def test_a_lost_wallet_key_with_a_surviving_lease_never_overdrafts_and_trues_up_exactly(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """Only the wallet key disappears. The surviving lease must not produce a phantom refund."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 1200)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
    await register_tenant_activity(cluster, tenant.key)
    call = await insert_call(superuser, tenant, reserved_pulses=2)
    tracked.call_ids.add(str(call))
    await reserve(scripts, tenant.key, str(call), 1)
    await reserve(scripts, tenant.key, str(call), 2)

    await cluster.delete(wallet_key(tenant.key))
    assert (await reserve(scripts, tenant.key, str(call), 3)).code == "WALLET_NOT_LOADED"
    async with platform_pool.acquire() as conn:
        rebuild = await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)
    # Ledger 1200 minus (2 persisted + 1 safety) x 300 = 300, and true spendable is 600.
    assert rebuild.balance_paise == 300

    settled = await settle_call(
        scripts,
        tenant_id=tenant.key,
        call_id=str(call),
        event_id=str(uuid.uuid4()),
        answered_seconds=20,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED"
    assert (settled.billed_pulses, settled.charged_paise, settled.refund_paise) == (1, 300, 300)
    assert await wallet_int(cluster, tenant.key) == 600, "the refund reached the rebuilt wallet"

    settler = Settler(cluster, scripts, platform_pool, consumer_name=f"rt2-{uuid.uuid4().hex[:8]}")
    assert await settler.settle_tenant(tenant.key) == 1
    assert await ledger_of(platform_pool, tenant) == 900
    # Until the true-up the wallet (600) understates the ledger (900); it is never above it.
    reconciler = Reconciler(cluster, scripts, platform_pool, orphan_silence_seconds=0)
    true_up = await reconciler.true_up(tenant.key)
    assert true_up.status == "TRUED_UP", true_up
    assert await wallet_int(cluster, tenant.key) == 900


# -------------------------------------------------------------------------------------------------
# GST (FR-24)
# -------------------------------------------------------------------------------------------------


async def test_a_600_rupee_top_up_credits_60000_paise_and_gst_never_moves_the_wallet(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    redis_tracker: Callable[..., Tracked],
) -> None:
    """FR-24: ₹600 of credit costs ₹708 paid; 60,000 paise reach the wallet and GST never does."""
    tenant = await create_tenant(superuser)
    tracked = await load_wallet_from_ledger(cluster, scripts, platform_pool, tenant, redis_tracker)
    event = await topup(platform_pool, tenant, 60000)
    assert event is not None
    tracked.credit_events.add(str(event))
    async with platform_pool.acquire() as conn:
        assert await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    assert await wallet_int(cluster, tenant.key) == 60000
    assert await ledger_of(platform_pool, tenant) == 60000

    # The tax is an invoice concern: the check holds the arithmetic and the wallet does not move.
    await superuser.execute(
        """
        INSERT INTO gst_invoices (
            tenant_id, invoice_number, period_start, period_end, place_of_supply,
            taxable_value_paise, cgst_paise, sgst_paise, total_paise
        )
        VALUES ($1, $2, DATE '2026-11-01', DATE '2026-11-30', 'Telangana', 60000, 5400, 5400, 70800)
        """,
        tenant.tenant_id,
        f"RT2-{uuid.uuid4().hex[:10]}",
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            """
            INSERT INTO gst_invoices (
                tenant_id, invoice_number, period_start, period_end, place_of_supply,
                taxable_value_paise, cgst_paise, sgst_paise, total_paise
            )
            VALUES ($1, $2, DATE '2026-11-01', DATE '2026-11-30', 'Telangana', 60000, 5400, 5400, 60000)
            """,
            tenant.tenant_id,
            f"RT2-{uuid.uuid4().hex[:10]}",
        )
    assert await wallet_int(cluster, tenant.key) == 60000, "an invoice must never touch the wallet"
    entries = await journal_rows(superuser, tenant)
    accounts = {account for entry in entries for account in (entry["debit_account"], entry["credit_account"])}
    print(f"\njournal accounts after a 600 rupee top-up and its GST invoice: {sorted(accounts)}")
    assert accounts == {"PAYMENT_GATEWAY_CLEARING", "CUSTOMER_WALLET"}


# -------------------------------------------------------------------------------------------------
# Redis cross-tenant isolation (ADR-006)
# -------------------------------------------------------------------------------------------------


async def test_the_same_call_id_in_two_tenants_never_shares_a_wallet_or_a_lease(
    cluster: RedisCluster, scripts: BillingScripts, redis_tracker: Callable[..., Tracked]
) -> None:
    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    call = str(uuid.uuid4())
    redis_tracker(tenant_a, calls=(call,))
    redis_tracker(tenant_b, calls=(call,))
    await cluster.set(wallet_key(tenant_a), "900")
    await cluster.set(wallet_key(tenant_b), "300")

    assert (await reserve(scripts, tenant_a, call, 1)).code == "PULSE_RESERVED_OK"
    assert (await reserve(scripts, tenant_b, call, 1)).code == "PULSE_RESERVED_OK"
    assert await cluster.get(wallet_key(tenant_a)) == "600"
    assert await cluster.get(wallet_key(tenant_b)) == "0"
    # B cannot reserve again on A's money.
    assert (await reserve(scripts, tenant_b, call, 2)).code == "INSUFFICIENT_FUNDS"
    settled = await settle_call(
        scripts,
        tenant_id=tenant_a,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=10,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED"
    assert await cluster.exists(lease_key(tenant_b, call)) == 1
    assert await cluster.hget(lease_key(tenant_b, call), "settled") is None
    assert await cluster.get(wallet_key(tenant_b)) == "0"
