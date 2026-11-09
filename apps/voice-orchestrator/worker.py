"""Voice worker entry point. Run from this directory with ``python worker.py``.

The process watches LiveKit reachability and serves health endpoints until it receives
SIGTERM or SIGINT. Call handling arrives with the pipeline work in later sprints.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from aiohttp import web
from health_server import WorkerStatus, build_health_app
from livekit_probe import LiveKitChecker, LiveKitProbe
from settings import Settings, load_settings

from arohha_contracts.provider_gate import (
    VOICE_ORCHESTRATOR_APP,
    ResolvedProviders,
    resolve_app_providers_or_exit,
)

logger = logging.getLogger("voice-orchestrator")


async def probe_loop(
    checker: LiveKitChecker,
    status: WorkerStatus,
    interval_seconds: float,
    stop: asyncio.Event,
) -> None:
    """Check LiveKit repeatedly until stopped. A failed check is recorded, never fatal."""
    while not stop.is_set():
        status.record(await checker.check())
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue


def install_signal_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for signal_name in ("SIGTERM", "SIGINT"):
        signal_number = getattr(signal, signal_name, None)
        if signal_number is None:
            continue
        try:
            loop.add_signal_handler(signal_number, stop.set)
        except NotImplementedError:
            # Windows has no add_signal_handler. The default handlers still end the process.
            logger.debug("signal handlers are not supported on this platform")


async def run_worker(
    settings: Settings, checker: LiveKitChecker, providers: ResolvedProviders | None = None
) -> None:
    max_age = settings.livekit_probe_interval_seconds * 3 + settings.livekit_probe_timeout_seconds
    status = WorkerStatus(max_age_seconds=max_age)
    stop = asyncio.Event()
    install_signal_handlers(stop)

    runner = web.AppRunner(build_health_app(status), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, settings.worker_health_host, settings.worker_health_port)
    await site.start()
    logger.info(
        "voice worker started: environment=%s health_port=%d",
        settings.app_env,
        settings.worker_health_port,
    )

    loop_task = asyncio.create_task(
        probe_loop(checker, status, settings.livekit_probe_interval_seconds, stop)
    )
    try:
        await stop.wait()
        logger.info("shutting down")
    finally:
        stop.set()
        loop_task.cancel()
        await asyncio.gather(loop_task, return_exceptions=True)
        await checker.aclose()
        await runner.cleanup()
        if providers is not None:
            await providers.aclose()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # The provider gate runs first (ADR-009, SC-117), so a refusal names the mock it refused,
    # and every port this worker owns is resolved now rather than on the first call.
    providers = resolve_app_providers_or_exit(VOICE_ORCHESTRATOR_APP)
    settings = load_settings()
    checker = LiveKitProbe(
        url=settings.livekit_url,
        api_key=settings.livekit_api_key.get_secret_value(),
        api_secret=settings.livekit_api_secret.get_secret_value(),
        timeout_seconds=settings.livekit_probe_timeout_seconds,
    )
    asyncio.run(run_worker(settings, checker, providers))


if __name__ == "__main__":
    main()
