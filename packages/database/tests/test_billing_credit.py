"""P0-B3 acceptance test 8: a top-up event credits a wallet exactly once."""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter

import asyncpg
import pytest
from billing.keyspace import credit_applied_key, wallet_key
from billing.relay import deliver_wallet_credit
from billing.scripts import BillingScripts
from billing.wallet import credit_wallet
from billing_support import committed_topup, create_billing_tenant, set_wallet, wallet_balance
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack


async def test_same_credit_event_applied_twice_credits_once(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    event = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 100)
    first = await credit_wallet(billing_scripts, tenant_id=tenant, event_id=event, amount_paise=500)
    second = await credit_wallet(billing_scripts, tenant_id=tenant, event_id=event, amount_paise=500)
    print(f"\nfirst: {first}\nsecond: {second}")
    assert first.code == "CREDIT_APPLIED"
    assert first.balance_paise == 600
    assert second.code == "CREDIT_ALREADY_APPLIED"
    assert second.balance_paise == 600
    assert await wallet_balance(cluster, tenant) == "600"
    assert await cluster.ttl(credit_applied_key(tenant, event)) > 0


async def test_same_credit_event_sent_concurrently_credits_once(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    event = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 0)
    outcomes = await asyncio.gather(
        *(
            credit_wallet(billing_scripts, tenant_id=tenant, event_id=event, amount_paise=700)
            for _ in range(20)
        )
    )
    codes = Counter(outcome.code for outcome in outcomes)
    print(f"\nsame credit sent 20 times concurrently: {dict(codes)}")
    assert codes == {"CREDIT_APPLIED": 1, "CREDIT_ALREADY_APPLIED": 19}
    assert await wallet_balance(cluster, tenant) == "700"


async def test_credit_on_a_missing_wallet_is_refused_and_creates_nothing(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    event = str(uuid.uuid4())
    outcome = await credit_wallet(billing_scripts, tenant_id=tenant, event_id=event, amount_paise=500)
    assert outcome.code == "WALLET_NOT_LOADED"
    assert await cluster.exists(wallet_key(tenant)) == 0
    assert await cluster.exists(credit_applied_key(tenant, event)) == 0


async def test_outbox_delivery_applies_a_committed_topup_once(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant = await create_billing_tenant(superuser)
    await set_wallet(cluster, tenant.tenant, 0)
    async with platform_pool.acquire() as conn:
        event_id = await committed_topup(conn, tenant, 60000)
        first = await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, event_id)
        second = await deliver_wallet_credit(billing_scripts, conn, tenant.tenant_id, event_id)
    print(f"\nfirst delivery: {first}, second delivery: {second}")
    assert first == "DELIVERED"
    assert second == "ALREADY_DELIVERED"
    assert await wallet_balance(cluster, tenant.tenant) == "60000"
    row = await superuser.fetchrow(
        "SELECT status, attempts, delivered_at FROM outbox_events WHERE event_id = $1", event_id
    )
    assert row is not None
    assert row["status"] == "DELIVERED"
    assert row["attempts"] == 1
    assert row["delivered_at"] is not None
    # One top-up, one journal entry, even though the relay ran twice.
    entries = await superuser.fetchval(
        "SELECT count(*) FROM ledger_journal_entries WHERE tenant_id = $1 AND reference_type = 'WALLET_TOPUP'",
        tenant.tenant_id,
    )
    assert entries == 1


async def test_a_replayed_payment_posts_once(
    superuser: asyncpg.Connection, platform_pool: asyncpg.Pool
) -> None:
    from billing.journal import post_wallet_topup

    tenant = await create_billing_tenant(superuser)
    payment_id = uuid.uuid4()
    async with platform_pool.acquire() as conn:
        first_event = await post_wallet_topup(
            conn,
            tenant_id=tenant.tenant_id,
            payment_id=payment_id,
            amount_paise=60000,
            provider="MOCK_PROVIDER_NOT_FOR_PROD",
            provider_payment_id="pay_replayed",
        )
        replay_event = await post_wallet_topup(
            conn,
            tenant_id=tenant.tenant_id,
            payment_id=payment_id,
            amount_paise=60000,
            provider="MOCK_PROVIDER_NOT_FOR_PROD",
            provider_payment_id="pay_replayed",
        )
    assert first_event is not None
    assert replay_event is None
    balance = await superuser.fetchval(
        "SELECT wallet_balance_paise FROM billing_accounts WHERE tenant_id = $1", tenant.tenant_id
    )
    assert balance == 60000
