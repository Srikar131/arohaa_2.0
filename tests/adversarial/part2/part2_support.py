"""Shared scaffolding for the Red-Team Part 2 attacks. Synthetic data only.

Nothing here decides a verdict. It builds tenants and calls and reads the state back, so that
every attack in this folder talks to the real Redis Cluster and real PostgreSQL through the
same scripts and roles the product uses.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import asyncpg
from billing.keyspace import (
    credit_applied_key,
    lease_key,
    open_calls_key,
    settlements_key,
    wallet_key,
    wallet_rebuilt_key,
)
from billing.scripts import BillingScripts
from billing.wallet import BillingMode, reserve_pulse
from redis.asyncio.cluster import RedisCluster
from seed import GA_VOICE_MODEL_ID, ensure_global_rows, json_text, phone, unique

PULSE_PAISE = 300
PREPAID = "PREPAID_WALLET"
POSTPAID = "POSTPAID_ENTERPRISE"
WORKER = "rt2-worker:9000"
# seed.py numbers tenant owners n * 4 + 1, and packages/database/tests/billing_support.py from
# 40,000,000, both from the same counter as this file. tenants.owner_mobile_e164 is UNIQUE, so a Red-Team
# tenant takes its own range: with n * 7 + 11 alone, n = 2 here and n = 6 in seed.py are one number, and
# whether two tests collide would depend on the order they run in. 60,000,000 plus n * 7 + 13 stays
# inside the 8 digits phone() formats for any counter value a test run reaches.
PART2_PHONE_BASE = 60_000_000


@dataclass(frozen=True)
class Tenant:
    tenant_id: uuid.UUID
    fact_graph_id: uuid.UUID

    @property
    def key(self) -> str:
        return str(self.tenant_id)


@dataclass
class Tracked:
    """Redis keys this test created, so it leaves the shared cluster as it found it."""

    tenant: str
    call_ids: set[str] = field(default_factory=set)
    credit_events: set[str] = field(default_factory=set)


def keys_of(tracked: Tracked) -> list[str]:
    keys = [
        wallet_key(tracked.tenant),
        wallet_rebuilt_key(tracked.tenant),
        open_calls_key(tracked.tenant),
        settlements_key(tracked.tenant),
    ]
    keys.extend(lease_key(tracked.tenant, call) for call in tracked.call_ids)
    keys.extend(credit_applied_key(tracked.tenant, event) for event in tracked.credit_events)
    return keys


async def drop_tracked(cluster: RedisCluster, tracked: Iterable[Tracked]) -> None:
    """Deletes only the keys these tests created. Never FLUSHALL: the cluster is shared."""
    for one in tracked:
        for key in keys_of(one):
            await cluster.delete(key)
        await cluster.srem("billing:tenants", one.tenant)


async def drop_tenant_redis_state(cluster: RedisCluster, tracked: Tracked) -> None:
    """The per-tenant effect of losing Redis, without touching anyone else's keys (ADR-005)."""
    for key in keys_of(tracked):
        await cluster.delete(key)


async def create_tenant(
    superuser: asyncpg.Connection,
    *,
    billing_mode: BillingMode = "PREPAID_WALLET",
    credit_limit_paise: int = 0,
    rate_per_minute_paise: int = 600,
) -> Tenant:
    """One synthetic business with a billing account and an active Fact-Graph. Nothing in Redis."""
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
        f"rt2-{number}",
        f"Red Team Two {number} Private Limited",
        f"Red Team Two {number}",
        phone(PART2_PHONE_BASE + number * 7 + 11),
        phone(PART2_PHONE_BASE + number * 7 + 12),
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
        json_text({"business_identity": {"legal_name": "Red Team Two"}}),
    )
    return Tenant(tenant_id=tenant_id, fact_graph_id=fact_graph_id)


async def insert_call(
    superuser: asyncpg.Connection,
    tenant: Tenant,
    *,
    caller: str | None = None,
    status: str = "IN_PROGRESS",
    reserved_pulses: int = 0,
    pulse_cost_paise: int | None = PULSE_PAISE,
    started_at: dt.datetime | None = None,
    ended_at: dt.datetime | None = None,
    carrier_answered_seconds: int | None = None,
    last_billing_sync_at: dt.datetime | None = None,
) -> uuid.UUID:
    call_id = uuid.uuid4()
    await superuser.execute(
        """
        INSERT INTO call_sessions (
            call_id, tenant_id, fact_graph_id, voice_model_id, direction, caller_e164,
            did_or_trunk_e164, trai_series_route, call_status, reserved_pulses, pulse_cost_paise,
            started_at, ended_at, carrier_answered_seconds, last_billing_sync_at
        )
        VALUES ($1, $2, $3, $4, 'INBOUND', $5, '+914047362901', 'INBOUND_DEDICATED_DID', $6, $7, $8,
                COALESCE($9, NOW()), $10, $11, $12)
        """,
        call_id,
        tenant.tenant_id,
        tenant.fact_graph_id,
        GA_VOICE_MODEL_ID,
        caller or phone(PART2_PHONE_BASE + unique() * 7 + 13),
        status,
        reserved_pulses,
        pulse_cost_paise,
        started_at,
        ended_at,
        carrier_answered_seconds,
        last_billing_sync_at,
    )
    return call_id


async def wallet_int(cluster: RedisCluster, tenant_key: str) -> int:
    raw: Any = await cluster.get(wallet_key(tenant_key))
    assert raw is not None, "the wallet key is missing"
    return int(raw)


async def reserve(
    scripts: BillingScripts,
    tenant_key: str,
    call_id: str,
    pulse: int,
    *,
    cost: int = PULSE_PAISE,
    mode: BillingMode = "PREPAID_WALLET",
    credit_limit: int = 0,
) -> Any:
    return await reserve_pulse(
        scripts,
        tenant_id=tenant_key,
        call_id=call_id,
        pulse_number=pulse,
        pulse_cost_paise=cost,
        billing_mode=mode,
        credit_limit_paise=credit_limit,
        worker_address=WORKER,
    )


async def backdate_heartbeat(
    cluster: RedisCluster, tenant_key: str, call_id: str, *, heartbeat_age_ms: int, answered_ms: int
) -> None:
    """Makes a lease look as if its worker stopped heartbeating ``heartbeat_age_ms`` ago.

    ``answered_ms`` is how far into the call the last heartbeat was. Read against the Redis server
    clock, the same clock the reconciler uses.
    """
    key = lease_key(tenant_key, call_id)
    node = cluster.get_node_from_key(key)
    seconds, microseconds = await cluster.execute_command("TIME", target_nodes=node)
    now_ms = int(seconds) * 1000 + int(microseconds) // 1000
    heartbeat_ms = now_ms - heartbeat_age_ms
    await cluster.hset(key, "heartbeat_ms", str(heartbeat_ms))
    await cluster.hset(key, "pulse_1", str(heartbeat_ms - answered_ms))
    await cluster.zadd(open_calls_key(tenant_key), {call_id: heartbeat_ms})


def e164(number: int) -> str:
    """A synthetic Indian mobile number for this suite: +9198 then eight digits."""
    return f"+9198{number:08d}"
