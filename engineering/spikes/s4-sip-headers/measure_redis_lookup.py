"""Measure the tenant lookup latency (brief P0-S4, SC-005). LOCAL ONLY: not a production number.

A client on this Windows host talks to the local Redis Cluster containers through Docker Desktop's
published 127.0.0.1 ports. Docker Desktop's networking is part of every round trip here, so these
numbers say what this computer does, not what a voice worker in Mumbai would see next to ElastiCache.

What it measures, one request at a time (no concurrency) with ``time.perf_counter``:

* ``hgetall``: the bare ``HGETALL diversion:e164:<number>`` round trip through redis-py's async
  cluster client (FR-18, SC-070), keys spread across all three shard slots.
* ``resolve_dedicated_did``: ``SipDiversionRouter.resolve`` for a call to a dedicated DID (one read).
* ``resolve_shared_diversion``: ``resolve`` for a forwarded call on a shared ingress DID with a
  ``Diversion`` header (parse, normalize, one read). SC-005's target is about this path.

Run with the media stack up:

    uv run --no-project --python 3.12 --with redis==8.1.0 python measure_redis_lookup.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from redis.asyncio.cluster import ClusterNode, RedisCluster

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT = Path(__file__).resolve().parent / "evidence" / "redis_lookup_latency.json"
sys.path.insert(0, str(REPO_ROOT / "apps" / "voice-orchestrator"))

from pipeline.sip_diversion_router import (  # noqa: E402 - path set just above
    ForwardingHeaders,
    InboundCall,
    NoRoute,
    RouterConfig,
    SipDiversionRouter,
    TenantRoute,
    TrunkPolicy,
    TrunkRegistry,
    directory_key,
)

TENANT = "11111111-1111-4111-8111-111111111111"
FACT_GRAPH = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
TRUNK = "ST_measurement"
SHARED_DID = "+914047362900"
PROSODY = json.dumps(
    {
        "speed": 1.04,
        "warmth_pitch": 78,
        "code_switch_ratio": 65,
        "backchannel_enabled": True,
        "breathing_pauses": True,
    }
)


def remap_to_loopback(address: tuple[str, int]) -> tuple[str, int]:
    """The cluster announces Docker-internal addresses; the host reaches them on 127.0.0.1."""
    return ("127.0.0.1", address[1])


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = fraction * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def describe(name: str, samples_ms: list[float]) -> dict[str, Any]:
    return {
        "name": name,
        "n": len(samples_ms),
        "p50_ms": round(percentile(samples_ms, 0.50), 3),
        "p95_ms": round(percentile(samples_ms, 0.95), 3),
        "p99_ms": round(percentile(samples_ms, 0.99), 3),
        "mean_ms": round(statistics.fmean(samples_ms), 3),
        "min_ms": round(min(samples_ms), 3),
        "max_ms": round(max(samples_ms), 3),
    }


def write_report(output: Path, report: dict[str, Any]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--lookups", type=int, default=10000, help="timed lookups per measurement")
    parser.add_argument("--warmup", type=int, default=500, help="lookups run first and discarded")
    parser.add_argument(
        "--keys", type=int, default=1000, help="distinct directory entries to spread over slots"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
    )
    args = parser.parse_args()

    client = RedisCluster(
        startup_nodes=[ClusterNode("127.0.0.1", port) for port in range(7001, 7007)],
        address_remap=remap_to_loopback,
        decode_responses=True,
        socket_timeout=2.0,
    )
    numbers = [f"+9198{index:08d}" for index in range(args.keys)]
    hash_value = {
        "tenant_id": TENANT,
        "active_fact_graph_id": FACT_GRAPH,
        "cache_name": "",
        "voice_model_id": "vm_spike",
        "prosody": PROSODY,
    }
    print(f"seeding {len(numbers)} directory entries (TTL 600 s)", flush=True)
    for number in numbers:
        key = directory_key(number)
        await client.hset(key, mapping=hash_value)  # type: ignore[arg-type]
        await client.expire(key, 600)
    info = await client.cluster_info()
    print(
        f"cluster_state={info.get('cluster_state')} cluster_slots_ok={info.get('cluster_slots_ok')}",
        flush=True,
    )

    router = SipDiversionRouter(
        client,  # type: ignore[arg-type]
        TrunkRegistry([TrunkPolicy(trunk_id=TRUNK, provider="PLIVO", trust_forwarding_headers=True)]),
        shared_ingress_numbers=(SHARED_DID,),
        config=RouterConfig(lookup_timeout_seconds=1.0, total_budget_seconds=2.0),
    )

    def key_for(i: int) -> str:
        return directory_key(numbers[i % len(numbers)])

    # Warm every connection first, so the numbers are not dominated by connection setup.
    for i in range(args.warmup):
        await client.hgetall(key_for(i))

    results: list[dict[str, Any]] = []
    run_started = time.time()

    samples: list[float] = []
    failures = 0
    for i in range(args.lookups):
        started = time.perf_counter()
        value = await client.hgetall(key_for(i))
        samples.append((time.perf_counter() - started) * 1000)
        if value.get("tenant_id") != TENANT:
            failures += 1
    results.append({**describe("hgetall_round_trip", samples), "wrong_or_missing_values": failures})
    print(json.dumps(results[-1]), flush=True)

    samples = []
    failures = 0
    for i in range(args.lookups):
        call = InboundCall(trunk_id=TRUNK, called_number=numbers[i % len(numbers)])
        started = time.perf_counter()
        decision = await router.resolve(call)
        samples.append((time.perf_counter() - started) * 1000)
        if not isinstance(decision, TenantRoute):
            failures += 1
    results.append({**describe("router_resolve_dedicated_did", samples), "not_routed": failures})
    print(json.dumps(results[-1]), flush=True)

    samples = []
    failures = 0
    for i in range(args.lookups):
        number = numbers[i % len(numbers)]
        headers = ForwardingHeaders(diversion=(f"<tel:{number}>;reason=no-answer;counter=1",))
        call = InboundCall(trunk_id=TRUNK, called_number=SHARED_DID, headers=headers)
        started = time.perf_counter()
        decision = await router.resolve(call)
        samples.append((time.perf_counter() - started) * 1000)
        if isinstance(decision, NoRoute):
            failures += 1
    results.append({**describe("router_resolve_shared_did_with_diversion", samples), "not_routed": failures})
    print(json.dumps(results[-1]), flush=True)

    for number in numbers:
        await client.delete(directory_key(number))
    await client.aclose()

    report = {
        "label": (
            "LOCAL ONLY (SC-005). Windows host client to Docker Desktop published ports "
            "to Redis Cluster containers."
        ),
        "measured_at_unix": run_started,
        "keys": len(numbers),
        "warmup_discarded_per_run": args.warmup,
        "results": results,
    }
    write_report(args.output, report)
    print(f"wrote {args.output}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
