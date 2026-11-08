"""The worker's health endpoints and probe loop, exercised over real HTTP."""

from __future__ import annotations

import asyncio

import aiohttp
from aiohttp import web
from health_server import WorkerStatus, build_health_app
from livekit_probe import ProbeResult
from pydantic import SecretStr
from settings import Settings
from worker import probe_loop, run_worker


def result(reachable: bool, checked_at: float, **detail: object) -> ProbeResult:
    return ProbeResult(reachable=reachable, latency_ms=1.5, detail=detail, checked_at=checked_at)


async def serve(status: WorkerStatus) -> tuple[web.AppRunner, str]:
    runner = web.AppRunner(build_health_app(status), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    host, port = runner.addresses[0][:2]
    return runner, f"http://{host}:{port}"


async def test_healthz_is_ok_before_any_livekit_check() -> None:
    runner, base = await serve(WorkerStatus(max_age_seconds=10))
    try:
        async with aiohttp.ClientSession() as session, session.get(f"{base}/healthz") as response:
            body = await response.json()
    finally:
        await runner.cleanup()
    assert response.status == 200
    assert body == {"status": "ok", "service": "voice-orchestrator"}


async def test_readyz_is_503_before_the_first_check() -> None:
    runner, base = await serve(WorkerStatus(max_age_seconds=10))
    try:
        async with aiohttp.ClientSession() as session, session.get(f"{base}/readyz") as response:
            body = await response.json()
    finally:
        await runner.cleanup()
    assert response.status == 503
    assert body["status"] == "not_ready"
    assert body["livekit"]["error"] == "no_check_yet"


async def test_readyz_is_200_after_a_successful_check() -> None:
    now = 1000.0
    status = WorkerStatus(max_age_seconds=10, clock=lambda: now)
    status.record(result(True, checked_at=999.0, active_rooms=0))
    runner, base = await serve(status)
    try:
        async with aiohttp.ClientSession() as session, session.get(f"{base}/readyz") as response:
            body = await response.json()
    finally:
        await runner.cleanup()
    assert response.status == 200
    assert body["status"] == "ready"
    assert body["livekit"]["reachable"] is True
    assert body["livekit"]["active_rooms"] == 0


async def test_readyz_is_503_after_a_failed_check() -> None:
    status = WorkerStatus(max_age_seconds=10, clock=lambda: 1000.0)
    status.record(result(False, checked_at=999.0, error="ClientConnectorError"))
    runner, base = await serve(status)
    try:
        async with aiohttp.ClientSession() as session, session.get(f"{base}/readyz") as response:
            body = await response.json()
    finally:
        await runner.cleanup()
    assert response.status == 503
    assert body["livekit"]["error"] == "ClientConnectorError"


async def test_readyz_treats_a_stale_result_as_not_ready() -> None:
    status = WorkerStatus(max_age_seconds=10, clock=lambda: 1000.0)
    status.record(result(True, checked_at=900.0, active_rooms=0))
    assert status.is_ready() is False

    runner, base = await serve(status)
    try:
        async with aiohttp.ClientSession() as session, session.get(f"{base}/readyz") as response:
            body = await response.json()
    finally:
        await runner.cleanup()
    assert response.status == 503
    assert body["livekit"]["reachable"] is True
    assert body["livekit"]["checked_seconds_ago"] == 100.0


class SequenceChecker:
    def __init__(self, results: list[ProbeResult], stop: asyncio.Event):
        self.results = list(results)
        self.stop = stop
        self.calls = 0

    async def check(self) -> ProbeResult:
        self.calls += 1
        value = self.results.pop(0)
        if not self.results:
            self.stop.set()
        return value

    async def aclose(self) -> None:
        return None


async def test_probe_loop_records_results_until_stopped() -> None:
    status = WorkerStatus(max_age_seconds=60)
    stop = asyncio.Event()
    checker = SequenceChecker([result(False, 1.0, error="x"), result(True, 2.0, active_rooms=1)], stop)

    await asyncio.wait_for(probe_loop(checker, status, 0.01, stop), timeout=5)

    assert checker.calls == 2
    assert status.last_result is not None
    assert status.last_result.reachable is True


class AlwaysUpChecker:
    def __init__(self) -> None:
        self.closed = False

    async def check(self) -> ProbeResult:
        return ProbeResult(True, 1.0, {"active_rooms": 0}, checked_at=asyncio.get_running_loop().time())

    async def aclose(self) -> None:
        self.closed = True


async def test_run_worker_serves_health_and_closes_on_cancellation() -> None:
    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://livekit.test:7880",
            "livekit_api_key": SecretStr("key"),
            "livekit_api_secret": SecretStr("secret"),
            "worker_health_host": "127.0.0.1",
            "worker_health_port": 18765,
            "livekit_probe_interval_seconds": 0.05,
        }
    )
    checker = AlwaysUpChecker()
    task = asyncio.create_task(run_worker(settings, checker))
    try:
        for _ in range(100):
            await asyncio.sleep(0.02)
            try:
                async with (
                    aiohttp.ClientSession() as session,
                    session.get("http://127.0.0.1:18765/healthz") as response,
                ):
                    assert response.status == 200
                    break
            except aiohttp.ClientConnectorError:
                continue
        else:
            raise AssertionError("the worker never started serving /healthz")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert checker.closed is True
