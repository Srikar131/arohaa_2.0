"""P0-B3 acceptance tests 4 and 6: full call settlement and worker death."""

from __future__ import annotations

import json
import uuid

import asyncpg
import pytest
from billing.journal import ledger_balance_paise
from billing.keyspace import open_calls_key, settlements_key
from billing.reconciler import Reconciler
from billing.scripts import BillingScripts
from billing.settler import GROUP_NAME, Settler
from billing.wallet import SettleOutcome, register_tenant_activity, reserve_pulse, settle_call
from billing_support import (
    PULSE_COST,
    RESERVE_DEFAULTS,
    BillingTenant,
    backdate_lease,
    committed_topup,
    create_billing_tenant,
    open_call_row,
    set_wallet,
    stream_entries,
    wallet_balance,
)
from redis.asyncio.cluster import RedisCluster

from arohha_contracts.generated.billing_v1 import CallSettlement

pytestmark = pytest.mark.stack

ENDED_AT = "2026-11-08T17:00:00+00:00"


async def _reserve_and_settle(
    cluster: RedisCluster,
    scripts: BillingScripts,
    *,
    tenant: str,
    call: str,
    pulses_to_reserve: int,
    answered_seconds: int,
) -> SettleOutcome:
    for pulse in range(1, pulses_to_reserve + 1):
        outcome = await reserve_pulse(
            scripts, tenant_id=tenant, call_id=call, pulse_number=pulse, **RESERVE_DEFAULTS
        )
        assert outcome.code == "PULSE_RESERVED_OK", outcome
    return await settle_call(
        scripts,
        tenant_id=tenant,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=answered_seconds,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )


async def _stream_event(cluster: RedisCluster, tenant: str) -> CallSettlement:
    entries = await stream_entries(cluster, settlements_key(tenant))
    assert len(entries) == 1
    return CallSettlement.model_validate_json(entries[0][1]["event"])


@pytest.mark.parametrize(
    ("answered_seconds", "pulses_reserved", "billed", "charged", "refund", "balance_after"),
    [
        # 48-second call: pulse 1 at start, pulse 2 at 25 s. 2 pulses billed, no refund.
        (48, 2, 2, 600, 0, 3000 - 600),
        # Ended at 28 s: pulse 2 was reserved at 25 s but never started. 1 billed, 300 refunded.
        (28, 2, 1, 300, 300, 3000 - 300),
        # Ended at 31 s: a second pulse has started, billed as a whole pulse.
        (31, 2, 2, 600, 0, 3000 - 600),
        # Exactly at the boundary: 30 s is one pulse.
        (30, 2, 1, 300, 300, 3000 - 300),
        # Answered for one second still bills one pulse.
        (1, 1, 1, 300, 0, 3000 - 300),
        # Never answered: nothing billed, everything refunded.
        (0, 1, 0, 0, 300, 3000),
    ],
)
async def test_call_settlement_figures(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    answered_seconds: int,
    pulses_reserved: int,
    billed: int,
    charged: int,
    refund: int,
    balance_after: int,
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 3000)

    outcome = await _reserve_and_settle(
        cluster,
        billing_scripts,
        tenant=tenant,
        call=call,
        pulses_to_reserve=pulses_reserved,
        answered_seconds=answered_seconds,
    )
    print(f"\n{answered_seconds}s call: {outcome}")
    assert outcome.code == "SETTLED"
    assert outcome.billed_pulses == billed
    assert outcome.charged_paise == charged
    assert outcome.refund_paise == refund
    assert await wallet_balance(cluster, tenant) == str(balance_after)

    event = await _stream_event(cluster, tenant)
    assert event.billed_pulses == billed
    assert event.charged_paise == charged
    assert event.refund_paise == refund
    assert event.answered_seconds == answered_seconds
    assert event.settled_by == "WORKER"
    assert event.pulse_cost_paise == PULSE_COST
    assert await cluster.zscore(open_calls_key(tenant), call) is None


async def test_billed_pulses_are_capped_at_reserved(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 3000)
    # A two-minute call that only ever reserved one pulse.
    outcome = await _reserve_and_settle(
        cluster, billing_scripts, tenant=tenant, call=call, pulses_to_reserve=1, answered_seconds=120
    )
    assert outcome.billed_pulses == 1
    assert outcome.charged_paise == 300
    assert outcome.refund_paise == 0


async def test_settling_twice_is_a_no_op(cluster: RedisCluster, billing_scripts: BillingScripts) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 3000)
    first = await _reserve_and_settle(
        cluster, billing_scripts, tenant=tenant, call=call, pulses_to_reserve=2, answered_seconds=28
    )
    second = await settle_call(
        billing_scripts,
        tenant_id=tenant,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=28,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    print(f"\nfirst: {first}\nsecond: {second}")
    assert first.code == "SETTLED"
    assert second.code == "ALREADY_SETTLED"
    assert second.charged_paise == 300
    assert await cluster.xlen(settlements_key(tenant)) == 1
    assert await wallet_balance(cluster, tenant) == "2700"


async def test_settle_with_no_lease_reports_lease_not_found(billing_scripts: BillingScripts) -> None:
    outcome = await settle_call(
        billing_scripts,
        tenant_id=str(uuid.uuid4()),
        call_id=str(uuid.uuid4()),
        event_id=str(uuid.uuid4()),
        answered_seconds=10,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert outcome.code == "LEASE_NOT_FOUND"


async def test_full_flow_writes_the_journal_through_the_settler(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    call_id = await open_call_row(superuser, tenant)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 3000)
    await set_wallet(cluster, tenant.tenant, 3000)
    await register_tenant_activity(cluster, tenant.tenant)

    outcome = await _reserve_and_settle(
        cluster,
        billing_scripts,
        tenant=tenant.tenant,
        call=str(call_id),
        pulses_to_reserve=2,
        answered_seconds=48,
    )
    assert outcome.code == "SETTLED"
    settler = Settler(cluster, billing_scripts, platform_pool)
    processed = await settler.settle_tenant(tenant.tenant)
    assert processed == 1

    row = await superuser.fetchrow(
        "SELECT amount_paise, balance_after_paise, debit_account, credit_account, metadata "
        "FROM ledger_journal_entries WHERE reference_type = 'CALL_SETTLEMENT' AND reference_id = $1",
        call_id,
    )
    assert row is not None
    print(f"\njournal entry: {dict(row)}")
    assert row["amount_paise"] == 600
    assert row["balance_after_paise"] == 2400
    assert row["debit_account"] == "CUSTOMER_WALLET"
    assert row["credit_account"] == "REVENUE_VOICE_PULSES"
    assert json.loads(row["metadata"])["billed_pulses"] == 2

    call = await superuser.fetchrow(
        "SELECT call_status, billed_pulses, charged_amount_paise, settled_by, settled_at, duration_seconds "
        "FROM call_sessions WHERE call_id = $1",
        call_id,
    )
    assert call is not None
    assert call["billed_pulses"] == 2
    assert call["charged_amount_paise"] == 600
    assert call["settled_by"] == "WORKER"
    assert call["settled_at"] is not None
    assert call["duration_seconds"] == 48
    assert call["call_status"] == "COMPLETED_RESOLVED"

    reporting = await superuser.fetchval(
        "SELECT wallet_balance_paise FROM billing_accounts WHERE tenant_id = $1", tenant.tenant_id
    )
    assert reporting == 2400
    async with platform_pool.acquire() as conn:
        assert await ledger_balance_paise(conn, tenant.tenant_id) == 2400

    # The stream is empty once the journal has the entry.
    assert await cluster.xlen(settlements_key(tenant.tenant)) == 0
    pending = await cluster.xpending(settlements_key(tenant.tenant), GROUP_NAME)
    assert pending["pending"] == 0


async def _simulate_dead_worker(
    cluster: RedisCluster,
    scripts: BillingScripts,
    tenant: BillingTenant,
    call_id: uuid.UUID,
) -> None:
    """Reserves 2 pulses, then backdates the lease as if the worker died 60 s ago at 30 s into the call."""
    await set_wallet(cluster, tenant.tenant, 1000)
    await register_tenant_activity(cluster, tenant.tenant)
    for pulse in (1, 2):
        outcome = await reserve_pulse(
            scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=pulse, **RESERVE_DEFAULTS
        )
        assert outcome.code == "PULSE_RESERVED_OK"
    await backdate_lease(cluster, tenant.tenant, str(call_id), heartbeat_age_ms=60_000, answered_ms=30_000)


async def test_worker_death_is_settled_by_the_reconciler_and_late_renewal_is_refused(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    call_id = await open_call_row(superuser, tenant, reserved_pulses=2)
    await _simulate_dead_worker(cluster, billing_scripts, tenant, call_id)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    settled = await reconciler.settle_dead_workers(tenant.tenant)
    print(f"\nreconciler settled: {settled}")
    assert settled == [str(call_id)]

    event = await _stream_event(cluster, tenant.tenant)
    print(f"settlement event: {event}")
    assert event.settled_by == "RECONCILER"
    # 30 s of answered time billed 1 pulse; the second reserved pulse never started and came back.
    assert event.billed_pulses == 1
    assert event.charged_paise == PULSE_COST
    assert event.refund_paise == PULSE_COST
    assert await wallet_balance(cluster, tenant.tenant) == str(1000 - PULSE_COST)

    late_renewal = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=3, **RESERVE_DEFAULTS
    )
    print(f"late renewal: {late_renewal}")
    assert late_renewal.code == "LEASE_SETTLED"
    assert await wallet_balance(cluster, tenant.tenant) == str(1000 - PULSE_COST)

    settler = Settler(cluster, billing_scripts, platform_pool)
    assert await settler.settle_tenant(tenant.tenant) == 1
    row = await superuser.fetchrow(
        "SELECT settled_by, call_status, billed_pulses, charged_amount_paise FROM call_sessions WHERE call_id = $1",
        call_id,
    )
    assert row is not None
    print(f"call row after settlement: {dict(row)}")
    assert row["settled_by"] == "RECONCILER"
    assert row["call_status"] == "FAILED"
    assert row["billed_pulses"] == 1
    assert row["charged_amount_paise"] == PULSE_COST


async def test_reconciler_does_not_settle_a_live_call(
    cluster: RedisCluster, billing_scripts: BillingScripts, platform_pool: asyncpg.Pool
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 1000)
    await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    assert await reconciler.settle_dead_workers(tenant) == []
    assert await cluster.zscore(open_calls_key(tenant), call) is not None


async def test_reconciler_loses_the_race_to_a_returning_worker(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 1000)
    await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
    outcome = await settle_call(
        billing_scripts,
        tenant_id=tenant,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=10,
        ended_at=ENDED_AT,
        settled_by="RECONCILER",
        expected_heartbeat_ms="1",
    )
    print(f"\nstale settlement attempt: {outcome}")
    assert outcome.code == "HEARTBEAT_ADVANCED"
    assert await cluster.zscore(open_calls_key(tenant), call) is not None
    assert await wallet_balance(cluster, tenant) == "700"
