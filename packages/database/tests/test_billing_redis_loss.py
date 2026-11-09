"""P0-B3 acceptance tests 9 and 10: losing Redis during live calls, and a top-up during a rebuild."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid

import asyncpg
import pytest
from billing.journal import ledger_balance_paise, settle_direct
from billing.keyspace import credit_applied_key, lease_key, open_calls_key, wallet_rebuilt_key
from billing.rebuild import rebuild_wallet
from billing.reconciler import Reconciler
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from billing.wallet import credit_wallet, register_tenant_activity, reserve_pulse, settle_call, true_up_wallet
from billing_support import (
    PULSE_COST,
    RESERVE_DEFAULTS,
    BillingTenant,
    committed_topup,
    create_billing_tenant,
    open_call_row,
    set_wallet,
    wallet_balance,
    wipe_cluster,
)
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack

ENDED_AT = "2026-11-08T17:00:00+00:00"
ENDED_AT_TIME = dt.datetime(2026, 11, 8, 17, 0, tzinfo=dt.UTC)


async def wallet_int(cluster: RedisCluster, tenant: BillingTenant) -> int:
    value = await wallet_balance(cluster, tenant.tenant)
    assert value is not None
    return int(value)


async def persist_reserved_pulses(superuser: asyncpg.Connection, call_id: uuid.UUID, reserved: int) -> None:
    """Stands in for the worker's asynchronous persist after a renewal (ADR-005)."""
    await superuser.execute(
        "UPDATE call_sessions SET reserved_pulses = $1, last_billing_sync_at = NOW() WHERE call_id = $2",
        reserved,
        call_id,
    )


async def test_redis_loss_with_live_calls_and_a_pending_top_up(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    await set_wallet(cluster, tenant.tenant, 0)
    await register_tenant_activity(cluster, tenant.tenant)

    # 3000 paise of top-ups reached Redis. Another 1000 is committed but not yet delivered.
    async with platform_pool.acquire() as conn:
        delivered_event = await committed_topup(conn, tenant, 3000)
        assert (
            await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, delivered_event)
            == "DELIVERED"
        )
        pending_event = await committed_topup(conn, tenant, 1000)
        assert await ledger_balance_paise(conn, tenant.tenant_id) == 4000

    # Two live calls. Worker sync lags: call A persisted 2 pulses, call B has persisted none yet.
    call_a = await open_call_row(superuser, tenant, reserved_pulses=0)
    call_b = await open_call_row(superuser, tenant, reserved_pulses=0)
    for pulse in (1, 2):
        outcome = await reserve_pulse(
            billing_scripts,
            tenant_id=tenant.tenant,
            call_id=str(call_a),
            pulse_number=pulse,
            **RESERVE_DEFAULTS,
        )
        assert outcome.code == "PULSE_RESERVED_OK"
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_b), pulse_number=1, **RESERVE_DEFAULTS
    )
    assert outcome.code == "PULSE_RESERVED_OK"
    await persist_reserved_pulses(superuser, call_a, 2)
    assert await wallet_int(cluster, tenant) == 2100

    true_spendable = 4000 - 900  # ledger balance minus the 3 pulses actually reserved

    # Redis loses everything.
    await wipe_cluster(cluster)
    assert await cluster.exists(lease_key(tenant.tenant, str(call_a))) == 0
    assert await wallet_balance(cluster, tenant.tenant) is None

    # The next renewal reports a missing wallet, which triggers a rebuild, not low-balance routing.
    renewal = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_a), pulse_number=3, **RESERVE_DEFAULTS
    )
    print(f"\nrenewal after the wipe: {renewal}")
    assert renewal.code == "WALLET_NOT_LOADED"

    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    print(f"rebuild: {result}")
    assert result.status == "LOADED"
    assert result.ledger_balance_paise == 4000
    # SC-266: (GREATEST(persisted, scheduled) + 1) x 300. Both calls started just now, so the
    # schedule allows 1 pulse each. Call A: (2 + 1) x 300. Call B: (1 + 1) x 300.
    assert result.open_reservations_paise == 900 + 600
    rebuilt_balance = await wallet_int(cluster, tenant)
    print(f"rebuilt balance: {rebuilt_balance}, true spendable: {true_spendable}")
    assert rebuilt_balance == 2500
    assert rebuilt_balance <= true_spendable, "a rebuild can understate but must never overstate"
    assert await cluster.exists(wallet_rebuilt_key(tenant.tenant)) == 1
    assert str(pending_event) in result.counted_credit_event_ids

    # The pending top-up finally arrives. It was already counted, so it changes nothing.
    async with platform_pool.acquire() as conn:
        delivery = await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, pending_event)
    assert delivery == "DELIVERED"
    assert await wallet_int(cluster, tenant) == rebuilt_balance, "the pending top-up was double-counted"

    # Call A keeps going and renews. Its lease is gone, so Redis records a recovered lease.
    renewal = await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(call_a), pulse_number=3, **RESERVE_DEFAULTS
    )
    print(f"renewal after the rebuild: {renewal}")
    assert renewal.code == "PULSE_RESERVED_OK"
    assert renewal.reserved_pulses == 1, "the lease only holds what Redis still knows about"
    assert await cluster.hget(lease_key(tenant.tenant, str(call_a)), "recovered") == "1"

    # Both calls end. Workers see the lease is lost and settle through the direct path.
    call_a_end = await settle_call(
        billing_scripts,
        tenant_id=tenant.tenant,
        call_id=str(call_a),
        event_id=str(uuid.uuid4()),
        answered_seconds=62,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    print(f"call A settle attempt: {call_a_end}")
    assert call_a_end.code == "LEASE_RECOVERED"
    assert call_a_end.refund_paise == 0
    # A retry after a timeout gets the same answer, so the worker still takes the direct path.
    call_a_retry = await settle_call(
        billing_scripts,
        tenant_id=tenant.tenant,
        call_id=str(call_a),
        event_id=str(uuid.uuid4()),
        answered_seconds=62,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert call_a_retry.code == "LEASE_RECOVERED"

    call_b_end = await settle_call(
        billing_scripts,
        tenant_id=tenant.tenant,
        call_id=str(call_b),
        event_id=str(uuid.uuid4()),
        answered_seconds=20,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    print(f"call B settle attempt: {call_b_end}")
    assert call_b_end.code == "LEASE_NOT_FOUND"

    async with platform_pool.acquire() as conn:
        direct_a = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_a,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_COST,
            reserved_pulses=3,
            answered_seconds=62,
            ended_at=ENDED_AT_TIME,
        )
        direct_b = await settle_direct(
            conn,
            tenant_id=tenant.tenant_id,
            call_id=call_b,
            billing_mode="PREPAID_WALLET",
            pulse_cost_paise=PULSE_COST,
            reserved_pulses=1,
            answered_seconds=20,
            ended_at=ENDED_AT_TIME,
        )
        assert direct_a.journal_entry_written
        assert direct_b.journal_entry_written
        ledger_after_calls = await ledger_balance_paise(conn, tenant.tenant_id)

    print(f"ledger after direct settlements: {ledger_after_calls}")
    assert ledger_after_calls == 4000 - 900 - 300

    # Redis is still understated until the true-up. No refund reached Redis: the rebuilt 2500,
    # less call A's renewal of pulse 3 after the rebuild.
    assert await wallet_int(cluster, tenant) == 2200

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    true_up = await reconciler.true_up(tenant.tenant)
    print(f"true-up: {true_up}")
    assert true_up.status == "TRUED_UP"
    assert await wallet_int(cluster, tenant) == ledger_after_calls, "Redis must equal the ledger exactly"
    assert await cluster.exists(wallet_rebuilt_key(tenant.tenant)) == 0

    drift = await reconciler.check_drift(tenant.tenant)
    assert drift.in_flight is False
    assert drift.drift_paise == 0


async def test_true_up_waits_for_open_calls(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 1000)
        await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)

    # An open call in PostgreSQL blocks the true-up, even with nothing open in Redis.
    open_call = await open_call_row(superuser, tenant)
    assert (await reconciler.true_up(tenant.tenant)).status == "OPEN_CALLS_IN_POSTGRES"
    await superuser.execute("UPDATE call_sessions SET call_status = 'FAILED' WHERE call_id = $1", open_call)
    assert (
        await superuser.fetchval(
            "SELECT count(*) FROM call_sessions WHERE call_id = $1 AND call_status = 'FAILED'", open_call
        )
        == 1
    )

    # An open call in Redis blocks it too.
    live_call = await open_call_row(superuser, tenant, status="COMPLETED_RESOLVED")
    await reserve_pulse(
        billing_scripts, tenant_id=tenant.tenant, call_id=str(live_call), pulse_number=1, **RESERVE_DEFAULTS
    )
    assert (await reconciler.true_up(tenant.tenant)).status == "OPEN_CALLS_IN_REDIS"


async def test_true_up_refuses_when_something_moved_after_the_counter_was_read(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 500)
    await cluster.set(wallet_rebuilt_key(tenant), "0")
    # A credit lands between the reconciler's counter read and its Lua step.
    await credit_wallet(billing_scripts, tenant_id=tenant, event_id=str(uuid.uuid4()), amount_paise=100)
    assert await cluster.get(wallet_rebuilt_key(tenant)) == "1"
    outcome = await true_up_wallet(
        billing_scripts,
        tenant_id=tenant,
        expected_counter="0",
        ledger_balance_paise=500,
        counted_credit_event_ids=(),
    )
    print(f"\nstale true-up attempt: {outcome}")
    assert outcome.code == "COUNTER_CHANGED"
    assert await wallet_balance(cluster, tenant) == "600"


async def test_true_up_counts_a_late_delivery_once(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """A top-up in the ledger snapshot with delivery still to come must not count twice."""
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        delivered = await committed_topup(conn, tenant, 1000)
        await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
        await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, delivered)
        late = await committed_topup(conn, tenant, 200)

    reconciler = Reconciler(cluster, billing_scripts, platform_pool)
    result = await reconciler.true_up(tenant.tenant)
    assert result.status == "TRUED_UP"
    assert await wallet_balance(cluster, tenant.tenant) == "1200"
    assert await cluster.exists(credit_applied_key(tenant.tenant, str(late))) == 1

    async with platform_pool.acquire() as conn:
        assert await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, late) == "DELIVERED"
    assert await wallet_balance(cluster, tenant.tenant) == "1200"


async def test_prepaid_rebuild_is_floored_at_zero(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 300)
        await open_call_row(superuser, tenant, reserved_pulses=3)
        result = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    print(f"\nrebuild: {result}")
    assert result.balance_paise == 0
    assert await wallet_balance(cluster, tenant.tenant) == "0"


async def test_postpaid_rebuild_is_not_floored(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(
        superuser, billing_mode="POSTPAID_ENTERPRISE", credit_limit_paise=5000
    )
    async with platform_pool.acquire() as conn:
        await open_call_row(superuser, tenant, reserved_pulses=2)
        result = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
    assert result.balance_paise == -900
    assert await wallet_balance(cluster, tenant.tenant) == "-900"


async def test_concurrent_rebuilds_load_once(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 1500)
    await asyncio.gather(*(_rebuild_once(cluster, billing_scripts, platform_pool, tenant) for _ in range(6)))
    assert await wallet_balance(cluster, tenant.tenant) == "1500"


async def _top_up_and_deliver(scripts: BillingScripts, pool: asyncpg.Pool, tenant: BillingTenant) -> None:
    """A top-up committed and delivered while something else may be rebuilding the wallet."""
    async with pool.acquire() as conn:
        event = await committed_topup(conn, tenant, 300)
        for _ in range(200):
            status = await deliver_wallet_credit(scripts, conn, tenant.tenant_id, event)
            if status == "DELIVERED":
                return
            await asyncio.sleep(0.005)
    raise AssertionError("the credit was never delivered")


async def _rebuild_once(
    cluster: RedisCluster, scripts: BillingScripts, pool: asyncpg.Pool, tenant: BillingTenant
) -> None:
    async with pool.acquire() as conn:
        await rebuild_wallet(cluster, scripts, conn, tenant.tenant_id)


# --------------------------------------------------------------------------------------------
# Acceptance test 10: a top-up committed during a rebuild is counted exactly once.
# --------------------------------------------------------------------------------------------


async def test_top_up_committed_after_the_snapshot_and_delivered_before_the_load(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 1000)

    new_event: dict[str, uuid.UUID] = {}

    async def during_rebuild() -> None:
        # Committed after the snapshot, so the snapshot does not count it. Delivery is attempted
        # immediately and has to wait because the wallet is not loaded yet.
        async with platform_pool.acquire() as side_conn:
            event = await committed_topup(side_conn, tenant, 500)
            new_event["id"] = event
            assert await deliver_wallet_credit(billing_scripts, side_conn, tenant.tenant_id, event) == "RETRY"

    async with platform_pool.acquire() as conn:
        result = await rebuild_wallet(
            cluster, billing_scripts, conn, tenant.tenant_id, after_snapshot=during_rebuild
        )
    print(f"\nrebuild: {result}")
    assert result.status == "LOADED"
    assert result.ledger_balance_paise == 1000
    assert await wallet_balance(cluster, tenant.tenant) == "1000"

    async with platform_pool.acquire() as conn:
        assert (
            await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, new_event["id"])
            == "DELIVERED"
        )
        assert (
            await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, new_event["id"])
            == "ALREADY_DELIVERED"
        )
        ledger = await ledger_balance_paise(conn, tenant.tenant_id)
    assert ledger == 1500
    assert await wallet_balance(cluster, tenant.tenant) == "1500"


async def test_top_up_committed_before_the_snapshot_and_delivered_after_the_load(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        event = await committed_topup(conn, tenant, 1000)
        result = await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
        assert str(event) in result.counted_credit_event_ids
        assert await wallet_balance(cluster, tenant.tenant) == "1000"
        assert await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    assert await wallet_balance(cluster, tenant.tenant) == "1000"


async def test_top_up_committed_and_delivered_after_the_load(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 1000)
        await rebuild_wallet(cluster, billing_scripts, conn, tenant.tenant_id)
        event = await committed_topup(conn, tenant, 700)
        assert await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, event) == "DELIVERED"
    assert await wallet_balance(cluster, tenant.tenant) == "1700"


async def test_rebuild_racing_real_concurrent_top_ups_counts_each_exactly_once(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    """Rebuild and the relay run at the same time, repeatedly. The final wallet must equal the ledger."""
    rounds = 25
    failures: list[str] = []
    for round_number in range(rounds):
        tenant = await create_billing_tenant(superuser)
        async with platform_pool.acquire() as conn:
            await committed_topup(conn, tenant, 1000)

        await asyncio.gather(
            _top_up_and_deliver(billing_scripts, platform_pool, tenant),
            _rebuild_once(cluster, billing_scripts, platform_pool, tenant),
        )
        async with platform_pool.acquire() as conn:
            ledger = await ledger_balance_paise(conn, tenant.tenant_id)
        balance = await wallet_balance(cluster, tenant.tenant)
        if ledger != 1300 or balance != "1300":
            failures.append(f"round {round_number}: ledger={ledger} wallet={balance}")
    print(f"\nconcurrent rebuild and top-up: {rounds} rounds, failures: {len(failures)}")
    assert failures == []


async def test_flag_counter_only_moves_between_a_rebuild_and_its_true_up(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 1000)
    # No flag: a reservation does not create one.
    await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=str(uuid.uuid4()), pulse_number=1, **RESERVE_DEFAULTS
    )
    assert await cluster.get(wallet_rebuilt_key(tenant)) is None
    # With the flag set, reservations and credits are counted.
    await cluster.set(wallet_rebuilt_key(tenant), "0")
    await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=str(uuid.uuid4()), pulse_number=1, **RESERVE_DEFAULTS
    )
    await credit_wallet(billing_scripts, tenant_id=tenant, event_id=str(uuid.uuid4()), amount_paise=100)
    assert await cluster.get(wallet_rebuilt_key(tenant)) == "2"
    assert await cluster.zcard(open_calls_key(tenant)) == 2
