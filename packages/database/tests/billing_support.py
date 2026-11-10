"""Shared setup for the billing tests: tenants, wallets, open calls and top-ups. Synthetic data only."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass
from typing import Any, cast

import asyncpg
from billing.journal import post_wallet_topup
from billing.keyspace import lease_key, open_calls_key, wallet_key
from billing.runtime import DbConnection
from billing.wallet import BillingMode
from redis.asyncio.cluster import RedisCluster
from seed import GA_VOICE_MODEL_ID, ensure_global_rows, json_text, phone, unique

PULSE_COST = 300
# seed.py numbers tenant owners n * 4 + 1 from the same counter. A billing tenant gets its own range,
# so the two families cannot collide on the UNIQUE owner_mobile_e164 whatever order tests run in.
BILLING_OWNER_PHONE_BASE = 40_000_000
RESERVE_DEFAULTS: dict[str, Any] = {
    "pulse_cost_paise": PULSE_COST,
    "billing_mode": "PREPAID_WALLET",
    "credit_limit_paise": 0,
    "worker_address": "worker-test-1:9000",
}


@dataclass(frozen=True)
class BillingTenant:
    tenant_id: uuid.UUID
    fact_graph_id: uuid.UUID

    @property
    def tenant(self) -> str:
        return str(self.tenant_id)


async def create_billing_tenant(
    superuser: asyncpg.Connection,
    *,
    billing_mode: BillingMode = "PREPAID_WALLET",
    credit_limit_paise: int = 0,
    rate_per_minute_paise: int = 600,
) -> BillingTenant:
    """A tenant with a billing account and an active Fact-Graph. Nothing in Redis yet."""
    await ensure_global_rows(superuser)
    tenant_id = uuid.uuid4()
    number = unique()
    await superuser.execute(
        """
        INSERT INTO tenants (
            tenant_id, slug, legal_business_name, spoken_brand_name, industry_vertical,
            owner_mobile_e164, fallback_human_e164, active_voice_model_id
        )
        VALUES ($1, $2, $3, $4, 'HEALTHCARE_CLINIC', $5, $6, $7)
        """,
        tenant_id,
        f"billing-test-{number}",
        f"Billing Test {number} Private Limited",
        f"Billing Test {number}",
        phone(BILLING_OWNER_PHONE_BASE + number * 5 + 11),
        phone(BILLING_OWNER_PHONE_BASE + number * 5 + 12),
        GA_VOICE_MODEL_ID,
    )
    await superuser.execute(
        """
        INSERT INTO billing_accounts (tenant_id, billing_mode, rate_per_minute_paise, credit_limit_paise)
        VALUES ($1, $2, $3, $4)
        """,
        tenant_id,
        billing_mode,
        rate_per_minute_paise,
        credit_limit_paise,
    )
    fact_graph_id: uuid.UUID = await superuser.fetchval(
        """
        INSERT INTO tenant_fact_graphs (tenant_id, version_number, status, canonical_json, compiled_prompt_prefix)
        VALUES ($1, 1, 'ACTIVE', $2::jsonb, 'prompt prefix')
        RETURNING fact_graph_id
        """,
        tenant_id,
        json_text({"business_identity": {"legal_name": "Billing Test"}}),
    )
    return BillingTenant(tenant_id=tenant_id, fact_graph_id=fact_graph_id)


async def open_call_row(
    superuser: asyncpg.Connection,
    tenant: BillingTenant,
    *,
    reserved_pulses: int = 0,
    pulse_cost_paise: int | None = PULSE_COST,
    status: str = "IN_PROGRESS",
    started_at: dt.datetime | None = None,
    ended_at: dt.datetime | None = None,
    carrier_answered_seconds: int | None = None,
    last_billing_sync_at: dt.datetime | None = None,
) -> uuid.UUID:
    """A call_sessions row in the state a live call would have. The row exists before any reservation."""
    call_id = uuid.uuid4()
    await superuser.execute(
        """
        INSERT INTO call_sessions (
            call_id, tenant_id, fact_graph_id, voice_model_id, direction, caller_e164,
            did_or_trunk_e164, trai_series_route, call_status, reserved_pulses, pulse_cost_paise,
            started_at, ended_at, carrier_answered_seconds, last_billing_sync_at
        )
        VALUES ($1, $2, $3, $4, 'INBOUND', $5, '+914047362900', 'INBOUND_DEDICATED_DID', $6, $7, $8,
                COALESCE($9, NOW()), $10, $11, $12)
        """,
        call_id,
        tenant.tenant_id,
        tenant.fact_graph_id,
        GA_VOICE_MODEL_ID,
        phone(unique() * 5 + 13),
        status,
        reserved_pulses,
        pulse_cost_paise,
        started_at,
        ended_at,
        carrier_answered_seconds,
        last_billing_sync_at,
    )
    return call_id


async def set_wallet(cluster: RedisCluster, tenant_id: str, balance_paise: int) -> None:
    """Loads a wallet directly, for tests that only exercise Redis."""
    await cluster.set(wallet_key(tenant_id), str(balance_paise))


async def wallet_balance(cluster: RedisCluster, tenant_id: str) -> str | None:
    # The test client is created with decode_responses=True, so replies are text.
    return cast("str | None", await cluster.get(wallet_key(tenant_id)))


async def stream_entries(cluster: RedisCluster, key: str) -> list[tuple[str, dict[str, str]]]:
    return cast("list[tuple[str, dict[str, str]]]", await cluster.xrange(key))


async def committed_topup(platform: DbConnection, tenant: BillingTenant, amount_paise: int) -> uuid.UUID:
    """A captured payment: payment row, journal entry and pending WALLET_CREDIT event in one transaction."""
    event_id = await post_wallet_topup(
        platform,
        tenant_id=tenant.tenant_id,
        payment_id=uuid.uuid4(),
        amount_paise=amount_paise,
        provider="MOCK_PROVIDER_NOT_FOR_PROD",
        provider_payment_id=f"pay_test_{uuid.uuid4().hex}",
    )
    assert event_id is not None
    return event_id


async def backdate_lease(
    cluster: RedisCluster, tenant_id: str, call_id: str, *, heartbeat_age_ms: int, answered_ms: int
) -> None:
    """Makes a lease look as if its worker stopped heartbeating some time ago.

    ``answered_ms`` is how far into the call the last heartbeat was. The reconciler compares
    against the Redis server clock, so this reads that clock too.
    """
    lease = lease_key(tenant_id, call_id)
    server_time = await cluster.execute_command("TIME", target_nodes=cluster.get_node_from_key(lease))
    redis_now_ms = int(server_time[0]) * 1000 + int(server_time[1]) // 1000
    heartbeat_ms = redis_now_ms - heartbeat_age_ms
    first_pulse_ms = heartbeat_ms - answered_ms
    await cluster.hset(lease, "heartbeat_ms", str(heartbeat_ms))
    await cluster.hset(lease, "pulse_1", str(first_pulse_ms))
    await cluster.zadd(open_calls_key(tenant_id), {call_id: heartbeat_ms})


async def wipe_cluster(cluster: RedisCluster) -> None:
    """Destroys all data on every primary, as a real Redis loss would. The cluster stays formed."""
    for node in cluster.get_primaries():
        await cluster.execute_command("FLUSHALL", target_nodes=node)
