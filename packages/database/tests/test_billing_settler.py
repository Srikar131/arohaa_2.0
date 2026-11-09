"""P0-B3 acceptance test 7: settlement replay and a settler killed between commit and acknowledgement."""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from billing.keyspace import settlements_key
from billing.scripts import BillingScripts
from billing.settler import GROUP_NAME, Settler
from billing.wallet import register_tenant_activity, reserve_pulse, settle_call
from billing_support import (
    RESERVE_DEFAULTS,
    BillingTenant,
    committed_topup,
    create_billing_tenant,
    open_call_row,
    set_wallet,
    stream_entries,
)
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack

TESTS_DIRECTORY = Path(__file__).resolve().parent
DATABASE_PACKAGE = TESTS_DIRECTORY.parent
CRASH_RUNNER = TESTS_DIRECTORY / "settler_crash_runner.py"
ENDED_AT = "2026-11-08T17:00:00+00:00"


async def tenant_with_settled_call(
    cluster: RedisCluster,
    scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    *,
    answered_seconds: int = 48,
    pulses: int = 2,
) -> tuple[BillingTenant, uuid.UUID]:
    tenant = await create_billing_tenant(superuser)
    call_id = await open_call_row(superuser, tenant)
    async with platform_pool.acquire() as conn:
        await committed_topup(conn, tenant, 3000)
    await set_wallet(cluster, tenant.tenant, 3000)
    await register_tenant_activity(cluster, tenant.tenant)
    for pulse in range(1, pulses + 1):
        outcome = await reserve_pulse(
            scripts, tenant_id=tenant.tenant, call_id=str(call_id), pulse_number=pulse, **RESERVE_DEFAULTS
        )
        assert outcome.code == "PULSE_RESERVED_OK"
    settled = await settle_call(
        scripts,
        tenant_id=tenant.tenant,
        call_id=str(call_id),
        event_id=str(uuid.uuid4()),
        answered_seconds=answered_seconds,
        ended_at=ENDED_AT,
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED"
    return tenant, call_id


async def journal_entries(superuser: asyncpg.Connection, call_id: uuid.UUID) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await superuser.fetch(
        "SELECT entry_id, amount_paise, balance_after_paise FROM ledger_journal_entries "
        "WHERE reference_type = 'CALL_SETTLEMENT' AND reference_id = $1",
        call_id,
    )
    return rows


async def reporting_balance(superuser: asyncpg.Connection, tenant: BillingTenant) -> int:
    balance: int = await superuser.fetchval(
        "SELECT wallet_balance_paise FROM billing_accounts WHERE tenant_id = $1", tenant.tenant_id
    )
    return balance


async def test_same_settlement_delivered_twice_writes_one_journal_entry(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant, call_id = await tenant_with_settled_call(cluster, billing_scripts, superuser, platform_pool)
    stream = settlements_key(tenant.tenant)
    entries = await stream_entries(cluster, stream)
    assert len(entries) == 1
    # A second delivery of the identical settlement.
    await cluster.xadd(stream, {"event": entries[0][1]["event"]})

    settler = Settler(cluster, billing_scripts, platform_pool)
    processed = await settler.settle_tenant(tenant.tenant)
    rows = await journal_entries(superuser, call_id)
    print(f"\nentries delivered: 2, processed: {processed}, journal rows: {len(rows)}")
    assert processed == 2
    assert len(rows) == 1
    assert rows[0]["amount_paise"] == 600
    assert await reporting_balance(superuser, tenant) == 2400
    assert await cluster.xlen(stream) == 0


async def test_journal_uniqueness_also_protects_a_second_settler_pass(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant, call_id = await tenant_with_settled_call(cluster, billing_scripts, superuser, platform_pool)
    settler = Settler(cluster, billing_scripts, platform_pool)
    assert await settler.settle_tenant(tenant.tenant) == 1
    assert await settler.settle_tenant(tenant.tenant) == 0
    assert len(await journal_entries(superuser, call_id)) == 1


@pytest.mark.parametrize("restart_consumer", ["settler-crashing", "settler-restarted"])
async def test_settler_killed_between_commit_and_ack_leaves_one_entry(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
    scratch_database: str,
    restart_consumer: str,
) -> None:
    tenant, call_id = await tenant_with_settled_call(cluster, billing_scripts, superuser, platform_pool)
    stream = settlements_key(tenant.tenant)

    environment = {**os.environ, "PYTHONPATH": os.pathsep.join([str(DATABASE_PACKAGE), str(TESTS_DIRECTORY)])}
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        str(CRASH_RUNNER),
        scratch_database,
        tenant.tenant,
        env=environment,
        cwd=str(DATABASE_PACKAGE),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=60)
    print(f"\nsettler process exit code: {process.returncode}")
    assert process.returncode == 137, f"stdout={stdout!r} stderr={stderr!r}"

    # The commit happened and the acknowledgement did not.
    rows = await journal_entries(superuser, call_id)
    assert len(rows) == 1
    assert await reporting_balance(superuser, tenant) == 2400
    pending = await cluster.xpending(stream, GROUP_NAME)
    print(
        f"after the crash: journal rows={len(rows)}, stream pending={pending['pending']}, xlen={await cluster.xlen(stream)}"
    )
    assert pending["pending"] == 1
    assert await cluster.xlen(stream) == 1

    restarted = Settler(
        cluster, billing_scripts, platform_pool, consumer_name=restart_consumer, claim_idle_ms=0
    )
    processed = await restarted.settle_tenant(tenant.tenant)
    rows = await journal_entries(superuser, call_id)
    print(
        f"after restart as {restart_consumer}: processed={processed}, journal rows={len(rows)}, xlen={await cluster.xlen(stream)}"
    )
    assert processed == 1
    assert len(rows) == 1
    assert await reporting_balance(superuser, tenant) == 2400
    assert await cluster.xlen(stream) == 0
    assert (await cluster.xpending(stream, GROUP_NAME))["pending"] == 0


class _UnavailablePool:
    """A database that is down: every attempt to get a connection fails."""

    def acquire(self) -> Any:
        raise OSError("connection refused")


async def test_database_outage_leaves_settlements_waiting_in_the_stream(
    cluster: RedisCluster,
    billing_scripts: BillingScripts,
    superuser: asyncpg.Connection,
    platform_pool: asyncpg.Pool,
) -> None:
    tenant, call_id = await tenant_with_settled_call(cluster, billing_scripts, superuser, platform_pool)
    stream = settlements_key(tenant.tenant)

    outage_settler = Settler(cluster, billing_scripts, _UnavailablePool())  # type: ignore[arg-type]
    with pytest.raises(OSError, match="connection refused"):
        await outage_settler.settle_tenant(tenant.tenant)
    assert await cluster.xlen(stream) == 1
    assert await journal_entries(superuser, call_id) == []

    recovered = Settler(cluster, billing_scripts, platform_pool, claim_idle_ms=0)
    assert await recovered.settle_tenant(tenant.tenant) == 1
    assert len(await journal_entries(superuser, call_id)) == 1
    assert await cluster.xlen(stream) == 0
