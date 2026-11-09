"""P0-B3 acceptance test 1: the scripts run on a real cluster, and Doc 05's key shapes do not."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path

import pytest
import redis.asyncio as redis_async
from billing import keyspace
from billing.scripts import BillingScripts
from billing.wallet import (
    credit_wallet,
    heartbeat,
    load_wallet,
    reserve_pulse,
    settle_call,
    true_up_wallet,
)
from billing_support import RESERVE_DEFAULTS, set_wallet
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import ClusterCrossSlotError
from stack_access import REDIS_HOST, REDIS_PORT

pytestmark = pytest.mark.stack

KEYSPACE_CONTRACT = Path(__file__).resolve().parents[2] / "shared-schemas" / "json" / "redis-keyspace.v1.json"

# Doc 05 section 3.1, verbatim.
DOC_05_SCRIPT = """
local current_bal = tonumber(redis.call('GET', KEYS[1]) or '0')
local pulse_cost = tonumber(ARGV[1])
local mode = ARGV[2]
local credit_limit = tonumber(ARGV[3])

if mode == 'PREPAID_WALLET' and (current_bal < pulse_cost) then
    return {0, current_bal} -- 0 = INSUFFICIENT_FUNDS
end

if mode == 'POSTPAID_ENTERPRISE' and ((current_bal + credit_limit) < pulse_cost) then
    return {0, current_bal}
end

local new_bal = redis.call('DECRBY', KEYS[1], pulse_cost)
redis.call('HINCRBY', KEYS[2], 'reserved_paise', pulse_cost)
redis.call('HINCRBY', KEYS[2], 'reserved_pulses', 1)
redis.call('EXPIRE', KEYS[2], 60)

return {1, new_bal} -- 1 = PULSE_RESERVED_OK
"""


async def test_report_which_server_this_suite_runs_against(cluster: RedisCluster) -> None:
    primaries = cluster.get_primaries()
    info = await cluster.execute_command("INFO", "server", target_nodes=primaries[0])
    print(
        f"\nserver under test: valkey_version={info.get('valkey_version')} redis_version={info.get('redis_version')} "
        f"primaries={len(primaries)} replicas={len(cluster.get_replicas())}"
    )
    assert len(primaries) == 3
    assert len(cluster.get_replicas()) == 3


async def test_all_keys_of_a_tenant_share_one_slot(cluster: RedisCluster) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    event = str(uuid.uuid4())
    keys = [
        keyspace.wallet_key(tenant),
        keyspace.lease_key(tenant, call),
        keyspace.open_calls_key(tenant),
        keyspace.settlements_key(tenant),
        keyspace.credit_applied_key(tenant, event),
        keyspace.wallet_rebuilt_key(tenant),
    ]
    slots = {cluster.keyslot(key) for key in keys}
    print(f"\nkeys: {keys}\nslots: {slots}")
    assert len(slots) == 1


def test_keyspace_matches_the_contract() -> None:
    contract = json.loads(KEYSPACE_CONTRACT.read_text(encoding="utf-8"))
    patterns = {key["name"]: key["pattern"] for key in contract["keys"]}
    tenant = "<tenant>"
    assert keyspace.wallet_key(tenant) == patterns["wallet_balance"]
    assert keyspace.lease_key(tenant, "<call>") == patterns["call_lease"]
    assert keyspace.open_calls_key(tenant) == patterns["open_calls"]
    assert keyspace.settlements_key(tenant) == patterns["settlement_stream"]
    assert keyspace.credit_applied_key(tenant, "<event>") == patterns["credit_applied"]
    assert keyspace.wallet_rebuilt_key(tenant) == patterns["wallet_rebuilt_flag"]
    assert patterns["tenants_with_activity"] == keyspace.TENANTS_WITH_ACTIVITY_KEY
    ttl = {key["name"]: key["ttl_seconds"] for key in contract["keys"]}
    assert ttl["call_lease"] == keyspace.LEASE_TTL_SECONDS
    assert ttl["credit_applied"] == keyspace.CREDIT_APPLIED_TTL_SECONDS


async def test_every_billing_script_runs_on_the_cluster(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    event = str(uuid.uuid4())

    await set_wallet(cluster, tenant, 900)

    reserved = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    assert reserved.code == "PULSE_RESERVED_OK", reserved

    beat = await heartbeat(billing_scripts, tenant_id=tenant, call_id=call, turn_count=2)
    assert beat.code == "HEARTBEAT_OK", beat

    credit = await credit_wallet(billing_scripts, tenant_id=tenant, event_id=event, amount_paise=100)
    assert credit.code == "CREDIT_APPLIED", credit

    settled = await settle_call(
        billing_scripts,
        tenant_id=tenant,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=10,
        ended_at=dt.datetime.now(tz=dt.UTC).isoformat(),
        settled_by="WORKER",
    )
    assert settled.code == "SETTLED", settled

    other_tenant = str(uuid.uuid4())
    loaded = await load_wallet(
        billing_scripts,
        tenant_id=other_tenant,
        balance_paise=500,
        counted_credit_event_ids=(str(uuid.uuid4()),),
    )
    assert loaded.code == "LOADED", loaded

    counter = await cluster.get(keyspace.wallet_rebuilt_key(other_tenant))
    assert counter == "0"
    trued = await true_up_wallet(
        billing_scripts,
        tenant_id=other_tenant,
        expected_counter=counter,
        ledger_balance_paise=500,
        counted_credit_event_ids=(),
    )
    assert trued.code == "TRUED_UP", trued
    assert await cluster.exists(keyspace.wallet_rebuilt_key(other_tenant)) == 0
    print("\nall scripts returned their success codes on the real cluster")


async def test_doc_05_key_shapes_fail_with_crossslot(cluster: RedisCluster) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    wallet = f"wallet:bal:{{{tenant}}}"
    lease = f"call:lease:{{{call}}}"
    while cluster.keyslot(wallet) == cluster.keyslot(lease):
        call = str(uuid.uuid4())
        lease = f"call:lease:{{{call}}}"
    print(
        f"\nDoc 05 keys: {wallet} (slot {cluster.keyslot(wallet)}), {lease} (slot {cluster.keyslot(lease)})"
    )

    node = redis_async.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    try:
        # redis-py maps the server's CROSSSLOT error reply to this exception type.
        with pytest.raises(ClusterCrossSlotError) as caught:
            await node.eval(DOC_05_SCRIPT, 2, wallet, lease, 300, "PREPAID_WALLET", 0)
    finally:
        await node.aclose()
    print(f"Doc 05 script error from the server: {type(caught.value).__name__}: {caught.value}")
