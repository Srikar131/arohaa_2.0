"""Acceptance checks against the real local stack, run from the host.

These need the stack running. Start it with `corepack pnpm stack:up`, then run:
    uv run --frozen pytest tests/integration -m stack -v -s

Tests that a partial stack can serve carry its marker as well:
    corepack pnpm stack:up data    then  uv run --frozen pytest tests/integration -m stack_data -v -s
    corepack pnpm stack:up media   then  uv run --frozen pytest tests/integration -m stack_media -v -s
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import urllib.request
import uuid
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
import redis
from redis.cluster import ClusterNode, RedisCluster
from redis.exceptions import ClusterCrossSlotError

pytestmark = pytest.mark.stack

GATEWAY = "http://127.0.0.1:8000"
VOICE_WORKER = "http://127.0.0.1:8088"
LIVEKIT_HTTP = "http://127.0.0.1:7880"
LIVEKIT_CONTAINER = "arohha-local-livekit-server-1"
SIP_CONTAINER = "arohha-local-livekit-sip-1"

# Mirrors the shape of the wallet and lease keys in FR-18, without using the billing scripts,
# which arrive in brief P0-B3. All keys share the {<tenant>} hash tag, so they are on one slot.
MULTI_KEY_SCRIPT = """
local balance = tonumber(redis.call('GET', KEYS[1]))
if balance == nil then
  return {'WALLET_NOT_LOADED', -1}
end
local amount = tonumber(ARGV[1])
if balance < amount then
  return {'INSUFFICIENT_FUNDS', balance}
end
local remaining = redis.call('DECRBY', KEYS[1], amount)
redis.call('HSET', KEYS[2], 'reserved_paise', amount)
return {'PULSE_RESERVED_OK', remaining}
"""


def get_json(url: str, expected_status: int = 200) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - fixed local URL
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def cluster_address_remap(address: tuple[str, int]) -> tuple[str, int]:
    """The cluster announces Docker-internal addresses; from the host, use the published port."""
    return ("127.0.0.1", address[1])


@pytest.fixture(scope="module")
def cluster() -> Iterator[RedisCluster]:
    client = RedisCluster(
        startup_nodes=[ClusterNode("127.0.0.1", 7001)],
        address_remap=cluster_address_remap,
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=2,
    )
    yield client
    client.close()


def test_gateway_is_alive() -> None:
    status, body = get_json(f"{GATEWAY}/healthz")
    print("\nGET /healthz ->", status, json.dumps(body))
    assert status == 200
    assert body == {"status": "ok", "service": "api-gateway", "environment": "development"}


def test_gateway_reports_postgres_and_redis_cluster_healthy() -> None:
    status, body = get_json(f"{GATEWAY}/readyz")
    print("\nGET /readyz ->", status, json.dumps(body))
    assert status == 200
    assert body["status"] == "ready"
    assert body["checks"]["postgresql"]["status"] == "ok"
    assert body["checks"]["postgresql"]["server_version"].startswith("16.")
    redis_check = body["checks"]["redis_cluster"]
    assert redis_check["status"] == "ok"
    assert redis_check["cluster_state"] == "ok"
    assert redis_check["cluster_slots_assigned"] == 16384
    assert redis_check["cluster_known_nodes"] == 6


def test_voice_worker_reports_livekit_reachable() -> None:
    status, body = get_json(f"{VOICE_WORKER}/readyz")
    print("\nGET voice-worker /readyz ->", status, json.dumps(body))
    assert status == 200
    assert body["livekit"]["reachable"] is True


@pytest.mark.stack_data
@pytest.mark.stack_media
def test_cluster_has_six_nodes_with_three_masters(cluster: RedisCluster) -> None:
    nodes = cluster.get_nodes()
    masters = [node for node in nodes if node.server_type == "primary"]
    replicas = [node for node in nodes if node.server_type == "replica"]
    print("\nnodes:", len(nodes), "masters:", len(masters), "replicas:", len(replicas))
    assert len(nodes) == 6
    assert len(masters) == 3
    assert len(replicas) == 3


@pytest.mark.stack_data
@pytest.mark.stack_media
def test_host_client_runs_multi_key_lua_with_tenant_hash_tag(cluster: RedisCluster) -> None:
    tenant = f"tenant-{uuid.uuid4().hex}"
    wallet_key = f"wallet:{{{tenant}}}:bal"
    lease_key = f"call:{{{tenant}}}:lease:call-1"
    assert cluster.keyslot(wallet_key) == cluster.keyslot(lease_key)

    cluster.set(wallet_key, 600)
    first = cluster.eval(MULTI_KEY_SCRIPT, 2, wallet_key, lease_key, 300)
    second = cluster.eval(MULTI_KEY_SCRIPT, 2, wallet_key, lease_key, 300)
    third = cluster.eval(MULTI_KEY_SCRIPT, 2, wallet_key, lease_key, 300)
    lease_amount = cluster.hget(lease_key, "reserved_paise")
    remaining = cluster.get(wallet_key)
    print("\nscript results:", first, second, third, "remaining:", remaining, "lease:", lease_amount)

    assert first == ["PULSE_RESERVED_OK", 300]
    assert second == ["PULSE_RESERVED_OK", 0]
    assert third == ["INSUFFICIENT_FUNDS", 0]
    assert remaining == "0"
    assert lease_amount == "300"

    missing_wallet = f"wallet:{{{tenant}-absent}}:bal"
    missing_lease = f"call:{{{tenant}-absent}}:lease:call-1"
    assert cluster.eval(MULTI_KEY_SCRIPT, 2, missing_wallet, missing_lease, 300) == ["WALLET_NOT_LOADED", -1]

    cluster.delete(wallet_key)
    cluster.delete(lease_key)


@pytest.mark.stack_data
@pytest.mark.stack_media
def test_keys_without_a_shared_hash_tag_are_refused_by_the_server() -> None:
    """Proves this is a real cluster: the server itself refuses a cross-slot script."""
    first = "wallet:bal:tenant-a"
    second = "call:lease:call-b"
    node = redis.Redis(host="127.0.0.1", port=7001, decode_responses=True, socket_timeout=2)
    try:
        # The server replies "CROSSSLOT Keys in request ..."; redis-py raises this class for it.
        with pytest.raises(ClusterCrossSlotError):
            node.eval(MULTI_KEY_SCRIPT, 2, first, second, 300)
    finally:
        node.close()


@pytest.mark.stack_data
async def test_application_role_cannot_bypass_row_level_security(local_stack_env: dict[str, str]) -> None:
    connection = await asyncpg.connect(
        host="127.0.0.1",
        port=5432,
        user="arohha_app",
        password=local_stack_env["AROHHA_APP_DB_PASSWORD"],
        database="arohha_local",
        timeout=5,
    )
    try:
        row = await connection.fetchrow(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = 'arohha_app'"
        )
        version = await connection.fetchval("SHOW server_version")
    finally:
        await connection.close()
    assert row is not None
    assert not row["rolsuper"]
    assert not row["rolbypassrls"]
    assert not row["rolcreatedb"]
    assert not row["rolcreaterole"]
    assert str(version).startswith("16.")


@pytest.mark.stack_media
async def test_livekit_api_is_reachable_from_the_host(local_stack_env: dict[str, str]) -> None:
    from livekit import api

    async with api.LiveKitAPI(
        url=LIVEKIT_HTTP,
        api_key=local_stack_env["LIVEKIT_API_KEY"],
        api_secret=local_stack_env["LIVEKIT_API_SECRET"],
    ) as livekit_client:
        response = await livekit_client.room.list_rooms(api.ListRoomsRequest())
    assert list(response.rooms) == []


@pytest.mark.stack_media
def test_sip_health_endpoint_answers_200_inside_its_container() -> None:
    request = "exec 3<>/dev/tcp/127.0.0.1/8081 && printf 'GET / HTTP/1.0\\r\\n\\r\\n' >&3 && cat <&3"
    result = subprocess.run(
        ["docker", "exec", SIP_CONTAINER, "bash", "-c", request],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=10,
    )
    print("\nSIP health response:", result.stdout)
    assert result.returncode == 0, result.stderr
    status_line = result.stdout.splitlines()[0]
    assert status_line.split()[1] == "200", status_line


@pytest.mark.stack_media
@pytest.mark.parametrize("container", [LIVEKIT_CONTAINER, SIP_CONTAINER])
def test_media_service_connected_to_redis_in_cluster_mode(container: str) -> None:
    result = subprocess.run(
        ["docker", "logs", container],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )
    lines = [
        line for line in (result.stdout + result.stderr).splitlines() if "connecting to redis" in line.lower()
    ]
    print(f"\n{container}:", *lines[:2], sep="\n  ")
    assert any("cluster" in line.lower() for line in lines), lines


@pytest.mark.stack_media
async def test_livekit_reaches_the_sip_service_over_the_redis_cluster(
    local_stack_env: dict[str, str],
) -> None:
    """A real CreateSIPParticipant request goes LiveKit -> Redis Cluster -> SIP service -> back.

    LiveKit has no other route to the SIP service than the bus in Redis, so an answer proves
    the path works. The trunk points at a dead port on the SIP container's own loopback, with
    fictional numbers, so nothing leaves the container and no carrier is involved.
    """
    from livekit import api

    room_name = f"sip-bus-probe-{uuid.uuid4().hex[:8]}"
    async with api.LiveKitAPI(
        url=LIVEKIT_HTTP,
        api_key=local_stack_env["LIVEKIT_API_KEY"],
        api_secret=local_stack_env["LIVEKIT_API_SECRET"],
    ) as livekit_client:
        trunk = await livekit_client.sip.create_outbound_trunk(
            api.CreateSIPOutboundTrunkRequest(
                trunk=api.SIPOutboundTrunkInfo(
                    name="loopback-probe", address="127.0.0.1:5999", numbers=["+15550100"]
                )
            )
        )
        try:
            listed = await livekit_client.sip.list_outbound_trunk(api.ListSIPOutboundTrunkRequest())
            assert trunk.sip_trunk_id in [item.sip_trunk_id for item in listed.items]

            participant = await livekit_client.sip.create_sip_participant(
                api.CreateSIPParticipantRequest(
                    sip_trunk_id=trunk.sip_trunk_id,
                    sip_call_to="+15550101",
                    room_name=room_name,
                    participant_identity="loopback-probe",
                    wait_until_answered=False,
                ),
                timeout=15,
            )
            print("\nSIP service answered over the Redis Cluster:", participant)
            assert participant.participant_id
            assert participant.sip_call_id
        finally:
            await livekit_client.sip.delete_trunk(api.DeleteSIPTrunkRequest(sip_trunk_id=trunk.sip_trunk_id))
            with contextlib.suppress(Exception):
                await livekit_client.room.delete_room(api.DeleteRoomRequest(room=room_name))
