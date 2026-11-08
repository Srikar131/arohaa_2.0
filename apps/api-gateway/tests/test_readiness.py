"""Timeouts, failure reporting and aggregation of the readiness checks."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from readiness import PostgresProbe, RedisClusterProbe, check_all, run_check


class StubProbe:
    def __init__(
        self,
        name: str,
        *,
        detail: dict[str, Any] | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
    ):
        self.name = name
        self._detail = detail or {}
        self._error = error
        self._delay = delay

    async def check(self) -> dict[str, Any]:
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return self._detail

    async def aclose(self) -> None:
        return None


async def test_successful_check_returns_details() -> None:
    result = await run_check(StubProbe("db", detail={"server_version": "16.15"}))
    assert result.ok
    assert result.status == "ok"
    assert result.detail == {"server_version": "16.15"}
    assert result.latency_ms >= 0


async def test_failed_check_reports_the_exception_class_only() -> None:
    error = ConnectionRefusedError("postgresql://arohha_app:s3cr3t@db.local:5432/arohha")
    result = await run_check(StubProbe("db", error=error))
    assert not result.ok
    assert result.status == "failed"
    assert result.detail == {"error": "ConnectionRefusedError"}
    assert "s3cr3t" not in repr(result)


async def test_slow_dependency_is_cut_off_at_the_timeout() -> None:
    started = time.perf_counter()
    result = await run_check(StubProbe("redis", delay=5.0), timeout_seconds=0.05)
    elapsed = time.perf_counter() - started
    assert result.status == "timeout"
    assert result.detail == {"error": "timeout"}
    assert elapsed < 1.0, "the check must stop at its timeout"


async def test_checks_run_concurrently_and_report_individually() -> None:
    probes = [StubProbe("db", delay=0.2), StubProbe("redis", delay=0.2, error=OSError("down"))]
    started = time.perf_counter()
    results = await check_all(probes, timeout_seconds=1.0)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.35, "checks should run at the same time, not one after another"
    assert results["db"].status == "ok"
    assert results["redis"].status == "failed"
    assert results["redis"].detail == {"error": "OSError"}


async def test_postgres_probe_reports_connection_failure_within_the_timeout() -> None:
    # Port 1 on the loopback interface refuses connections immediately.
    probe = PostgresProbe("postgresql://user:password@127.0.0.1:1/database", max_size=1)
    try:
        result = await run_check(probe, timeout_seconds=1.0)
    finally:
        await probe.aclose()
    assert result.status in {"failed", "timeout"}
    assert "password" not in repr(result)


async def test_redis_probe_reports_connection_failure_within_the_timeout() -> None:
    probe = RedisClusterProbe("redis://127.0.0.1:1", remap_host=None, timeout_seconds=0.3)
    try:
        result = await run_check(probe, timeout_seconds=1.0)
    finally:
        await probe.aclose()
    assert result.status in {"failed", "timeout"}
