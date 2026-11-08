"""P0-B3 acceptance test 11: reserve_pulse.lua latency on the local cluster.

These numbers are LOCAL ONLY: a Windows host talking through Docker Desktop to Redis nodes in
small containers, including the Python client's own overhead. They say nothing about production.
"""

from __future__ import annotations

import statistics
import time
import uuid

import pytest
from billing.scripts import BillingScripts
from billing.wallet import reserve_pulse
from billing_support import RESERVE_DEFAULTS, set_wallet, wipe_cluster
from redis.asyncio.cluster import RedisCluster

pytestmark = pytest.mark.stack

SAMPLE_COUNT = 10_000
TENANTS = 10
OPENING_BALANCE_PAISE = 10_000_000


def percentile(sorted_values: list[float], fraction_numerator: int, fraction_denominator: int) -> float:
    index = (len(sorted_values) - 1) * fraction_numerator // fraction_denominator
    return sorted_values[index]


async def test_reserve_pulse_latency_over_ten_thousand_calls(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenants = [str(uuid.uuid4()) for _ in range(TENANTS)]
    for tenant in tenants:
        await set_wallet(cluster, tenant, OPENING_BALANCE_PAISE)

    samples_us: list[float] = []
    codes: dict[str, int] = {}
    wall_started = time.perf_counter()
    try:
        for index in range(SAMPLE_COUNT):
            tenant = tenants[index % TENANTS]
            started = time.perf_counter_ns()
            outcome = await reserve_pulse(
                billing_scripts,
                tenant_id=tenant,
                call_id=str(uuid.uuid4()),
                pulse_number=1,
                **RESERVE_DEFAULTS,
            )
            samples_us.append((time.perf_counter_ns() - started) / 1000)
            codes[outcome.code] = codes.get(outcome.code, 0) + 1
    finally:
        wall_seconds = time.perf_counter() - wall_started
        await wipe_cluster(cluster)

    samples_us.sort()
    p50 = percentile(samples_us, 50, 100)
    p95 = percentile(samples_us, 95, 100)
    p99 = percentile(samples_us, 99, 100)
    print(
        "\nreserve_pulse.lua latency (LOCAL ONLY, not production): "
        f"n={len(samples_us)} p50={p50:.1f}us p95={p95:.1f}us p99={p99:.1f}us "
        f"mean={statistics.fmean(samples_us):.1f}us max={samples_us[-1]:.1f}us "
        f"wall={wall_seconds:.1f}s codes={codes}"
    )
    assert len(samples_us) >= SAMPLE_COUNT
    assert codes == {"PULSE_RESERVED_OK": SAMPLE_COUNT}
