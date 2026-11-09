"""The reconciler's other jobs (ADR-005): lost settlements, the drift alarm and the full pass."""

from __future__ import annotations

import datetime as dt
import uuid

import asyncpg
import pytest
from billing.journal import undelivered_credit_event_ids
from billing.keyspace import open_calls_key
from billing.reconciler import Reconciler
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from billing.settler import Settler
from billing.wallet import register_tenant_activity, reserve_pulse
from billing_support import (
    PULSE_COST,
    RESERVE_DEFAULTS,
    BillingTenant,
    backdate_lease,
    committed_topup,
    create_billing_tenant,
    open_call_row,
    set_wallet,
)
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack

LONG_AGO = dt.datetime(2026, 11, 8, 10, 0, tzinfo=dt.UTC)


async def journal_amount(superuser: asyncpg.Connection, call_id: uuid.UUID) -> int | None:
    amount: int | None = await superuser.fetchval(
        "SELECT amount_paise FROM ledger_journal_entries WHERE reference_type = 'CALL_SETTLEMENT' AND reference_id = $1",
        call_id,
    )
    return amount


async def funded_tenant(
    superuser: asyncpg.Connection, platform_pool: asyncpg.Pool, paise: int = 3000
) -> BillingTenant:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, paise)
    return tenant


async def test_lost_settlement_is_billed_from_the_recorded_end_time(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=2,
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=48),
        last_billing_sync_at=LONG_AGO,
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    billed, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    print(f"\nbilled: {billed}, flagged: {flagged}")
    assert billed == [str(call_id)]
    assert flagged == []
    assert await journal_amount(superuser, call_id) == 600
    row = await superuser.fetchrow(
        "SELECT settled_by, billed_pulses, charged_amount_paise, billing_flag FROM call_sessions WHERE call_id = $1",
        call_id,
    )
    assert row is not None
    assert row["settled_by"] == "RECONCILER"
    assert row["billed_pulses"] == 2
    assert row["charged_amount_paise"] == 600
    assert row["billing_flag"] is None


async def test_the_carrier_record_wins_over_the_recorded_end_time(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=2,
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=48),
        carrier_answered_seconds=25,
        last_billing_sync_at=LONG_AGO,
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    assert await journal_amount(superuser, call_id) == PULSE_COST


async def test_no_evidence_means_no_charge_and_a_flag(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser, tenant, reserved_pulses=2, started_at=LONG_AGO, last_billing_sync_at=LONG_AGO
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    billed, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    print(f"\nbilled: {billed}, flagged: {flagged}")
    assert billed == []
    assert flagged == [str(call_id)]
    assert await journal_amount(superuser, call_id) is None
    row = await superuser.fetchrow(
        "SELECT billing_flag, settled_at, call_status FROM call_sessions WHERE call_id = $1", call_id
    )
    assert row is not None
    assert row["billing_flag"] == "UNBILLED_NO_EVIDENCE"
    assert row["settled_at"] is not None
    assert row["call_status"] == "FAILED"


async def test_evidence_of_time_but_no_reservation_is_flagged_not_billed(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=0,
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=48),
        last_billing_sync_at=LONG_AGO,
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    _, flagged = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    assert flagged == [str(call_id)]
    assert await journal_amount(superuser, call_id) is None


async def test_a_call_with_a_final_status_and_an_unsettled_reservation_is_still_billed(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=1,
        status="COMPLETED_RESOLVED",
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=10),
        last_billing_sync_at=LONG_AGO,
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    billed, _ = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    assert billed == [str(call_id)]
    assert await journal_amount(superuser, call_id) == PULSE_COST
    status = await superuser.fetchval("SELECT call_status FROM call_sessions WHERE call_id = $1", call_id)
    assert status == "COMPLETED_RESOLVED", "the worker's outcome is kept"


async def test_a_recently_synced_call_is_left_alone(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=2,
        started_at=LONG_AGO,
        last_billing_sync_at=dt.datetime.now(tz=dt.UTC),
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [])
    assert await journal_amount(superuser, call_id) is None


async def test_a_call_that_just_finished_is_left_to_its_worker(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """Its worker is about to settle directly, so an old sync time alone must not declare it lost."""
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=0,
        status="COMPLETED_RESOLVED",
        started_at=LONG_AGO,
        ended_at=dt.datetime.now(tz=dt.UTC),
        last_billing_sync_at=LONG_AGO,
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [])
    settled_at = await superuser.fetchval("SELECT settled_at FROM call_sessions WHERE call_id = $1", call_id)
    assert settled_at is None


async def test_a_call_with_a_live_lease_is_left_to_the_heartbeat_path(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser, tenant, reserved_pulses=1, started_at=LONG_AGO, last_billing_sync_at=LONG_AGO
    )
    await set_wallet(cluster, tenant.tenant, 3000)
    await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=1, **RESERVE_DEFAULTS
    )
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    assert await reconciler.reconcile_orphan_calls(tenant.tenant_id) == ([], [])


async def test_a_stale_recovered_lease_is_closed_and_left_to_the_lost_settlement_pass(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool)
    call_id = await open_call_row(
        superuser,
        tenant,
        reserved_pulses=2,
        started_at=LONG_AGO,
        ended_at=LONG_AGO + dt.timedelta(seconds=70),
        last_billing_sync_at=LONG_AGO,
    )
    await set_wallet(cluster, tenant.tenant, 3000)
    # Pulse 3 with no earlier lease: Redis lost the earlier reservations.
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=3, **RESERVE_DEFAULTS
    )
    assert outcome.code == "PULSE_RESERVED_OK"
    assert outcome.reserved_pulses == 1
    await backdate_lease(cluster, tenant.tenant, str(call_id), heartbeat_age_ms=60_000, answered_ms=5_000)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    assert await reconciler.settle_dead_workers(tenant.tenant) == []
    assert await cluster.zscore(open_calls_key(tenant.tenant), str(call_id)) is None

    billed, _ = await reconciler.reconcile_orphan_calls(tenant.tenant_id)
    assert billed == [str(call_id)]
    # 70 s is 3 started pulses, capped at the 2 persisted reservations.
    assert await journal_amount(superuser, call_id) == 2 * PULSE_COST


async def test_drift_alarm_needs_two_consecutive_checks(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        event = await committed_topup(conn, tenant, 1000)
    await set_wallet(cluster, tenant.tenant, 0)
    reconciler = Reconciler(cluster, billing_scripts, platform_pool)

    # A pending top-up is "in flight": no drift is reported yet.
    in_flight = await reconciler.check_drift(tenant.tenant)
    assert in_flight.in_flight is True
    assert in_flight.alerted is False

    async with platform_pool.acquire() as conn:
        assert await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, event) == "DELIVERED"
        assert await undelivered_credit_event_ids(conn, tenant.tenant_id) == ()

    clean = await reconciler.check_drift(tenant.tenant)
    print(f"\nin sync: {clean}")
    assert clean.drift_paise == 0
    assert clean.alerted is False

    # An open reservation is accounted for, so this is still in sync.
    call = str(uuid.uuid4())
    await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    assert (await reconciler.check_drift(tenant.tenant)).drift_paise == 0

    # Redis is tampered with: one check notes it, the second raises the alert.
    await cluster.incrby(f"wallet:{{{tenant.tenant}}}:bal", -100)
    first = await reconciler.check_drift(tenant.tenant)
    second = await reconciler.check_drift(tenant.tenant)
    print(f"first: {first}\nsecond: {second}")
    assert first.drift_paise == -100
    assert first.alerted is False
    assert second.drift_paise == -100
    assert second.alerted is True


async def test_full_passes_settle_a_dead_worker_and_write_the_journal(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await funded_tenant(superuser, platform_pool, paise=3000)
    await set_wallet(cluster, tenant.tenant, 3000)
    await register_tenant_activity(cluster, tenant.tenant)
    call_id = await open_call_row(superuser, tenant, reserved_pulses=1)
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=1, **RESERVE_DEFAULTS
    )
    assert outcome.code == "PULSE_RESERVED_OK"
    await backdate_lease(cluster, tenant.tenant, str(call_id), heartbeat_age_ms=60_000, answered_ms=12_000)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    report = await reconciler.run_once()
    print(f"\nreconcile pass: settled={report.dead_workers_settled}, alerts={len(report.drift_alerts)}")
    assert str(call_id) in report.dead_workers_settled

    settler = Settler(cluster, billing_scripts, platform_pool)
    await settler.run_once()
    assert await journal_amount(superuser, call_id) == PULSE_COST
