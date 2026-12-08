"""Voice worker entry point. Run from this directory with ``python worker.py``.

The process watches LiveKit reachability and serves health endpoints until it receives
SIGTERM or SIGINT. With BROWSER_CALL_ENABLED it also serves the Control Room (control_api.py):
test calls from a browser and the voice and model lab. Calls from the phone number arrive with
the SIP leg.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable

from aiohttp import web
from call_services import build_call_services
from control_api import ControlApi, add_control_routes
from health_server import WorkerStatus, build_health_app
from lead_calls import LeadDialer
from live_logs import install_worker_log_handler
from livekit_probe import LiveKitChecker, LiveKitProbe
from phone_calls import PhoneCalls, add_phone_routes, ensure_phone_line
from settings import Settings, load_settings

from arohha_contracts.provider_gate import (
    VOICE_ORCHESTRATOR_APP,
    ResolvedProviders,
    resolve_app_providers_or_exit,
)
from arohha_contracts.providers import DataResidency, ProviderPort

# The vendors a call uses today. Turn detection is Sarvam's own until the Indic rules are built,
# and SIP control arrives with the phone leg, so those two ports are not resolved yet: on the
# server they have no real adapter, and a stand-in must never be loaded there.
CALL_PORTS = (ProviderPort.LLM_STREAMING, ProviderPort.STREAMING_ASR, ProviderPort.STREAMING_TTS)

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


async def _warm_up(warm: Callable[[], Awaitable[None]]) -> None:
    try:
        await warm()
    except Exception as error:
        logger.warning("the access token for the model could not be fetched yet: %s", error)


async def _register_phone_line(settings: Settings, stop: asyncio.Event | None = None) -> None:
    """Register the number with LiveKit SIP, retrying until registered or stopped."""
    attempt = 0
    while stop is None or not stop.is_set():
        attempt += 1
        try:
            await ensure_phone_line(settings)
            return
        except Exception as error:
            delay = 6.0 if attempt < 10 else 30.0
            logger.warning(
                "the phone line is not registered yet (try %d): %s",
                attempt,
                type(error).__name__,
            )
            if stop is not None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=delay)
                    return
                except TimeoutError:
                    continue
            else:
                if attempt >= 10:
                    logger.error("the phone line could not be registered with LiveKit SIP")
                    return
                await asyncio.sleep(delay)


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
    install_worker_log_handler()
    max_age = settings.livekit_probe_interval_seconds * 3 + settings.livekit_probe_timeout_seconds
    status = WorkerStatus(max_age_seconds=max_age)
    stop = asyncio.Event()
    install_signal_handlers(stop)

    token_secret = settings.worker_logs_token or settings.admin_api_token
    app = build_health_app(
        status,
        logs_token=token_secret.get_secret_value() if token_secret is not None else None,
    )
    calls: ControlApi | None = None
    warm_up: asyncio.Task[None] | None = None
    phone: PhoneCalls | None = None
    register: asyncio.Task[None] | None = None
    dialer: LeadDialer | None = None
    dialing: asyncio.Task[None] | None = None
    # Metering and consent rows, shared by phone calls and test calls.
    services = build_call_services(settings)
    logger.info(
        "calls are %s and consent rows are %s",
        "metered" if services.billing is not None else "not metered",
        "written" if services.consent is not None else "not written",
    )
    if settings.phone_number_e164 is not None and providers is not None:
        phone = PhoneCalls(settings, providers, services)
        add_phone_routes(app, phone)
        register = asyncio.create_task(_register_phone_line(settings, stop))
        logger.info("the phone line is enabled")
        if settings.billing_database_url is not None:
            # Leads sent in by a business are rung from here (lead_calls.py).
            dialer = LeadDialer(
                settings.billing_database_url.get_secret_value(),
                phone,
                max_concurrent_calls=settings.max_concurrent_calls,
                redis_cluster_url=settings.redis_cluster_url,
                redis_remap_host=settings.redis_cluster_remap_host,
            )
            dialing = asyncio.create_task(dialer.run())
    if settings.browser_call_enabled and providers is not None:
        calls = ControlApi(settings, providers, phone, services)
        add_control_routes(app, calls)
        # Fetch the access token for the model now, so the first caller does not wait for it.
        warm = getattr(providers.llm_streaming, "warm_up", None)
        if warm is not None:
            warm_up = asyncio.create_task(_warm_up(warm))
        logger.info("the Control Room routes are enabled")
    runner = web.AppRunner(app, access_log=None)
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
        if warm_up is not None:
            warm_up.cancel()
            await asyncio.gather(warm_up, return_exceptions=True)
        if register is not None:
            register.cancel()
            await asyncio.gather(register, return_exceptions=True)
        if dialing is not None:
            dialing.cancel()
            await asyncio.gather(dialing, return_exceptions=True)
        if dialer is not None:
            await dialer.aclose()
        if phone is not None:
            await phone.aclose()
        if calls is not None:
            await calls.aclose()
        await services.aclose()
        await checker.aclose()
        await runner.cleanup()
        if providers is not None:
            await providers.aclose()


def refuse_engines_outside_india(providers: ResolvedProviders) -> None:
    """Stop the worker if a vendor it starts with does not keep its data in India (FR-02).

    These are the default engines of every call: speech recognition, the model, and the voice
    when the agent names none. An agent may still be set to a Cartesia or ElevenLabs voice,
    which its calls then use (founder decision of 2026-12-06, relaxing FR-46); this check keeps
    any vendor outside India from becoming the default.
    """
    for port in CALL_PORTS:
        adapter = providers.adapter(port)
        if getattr(adapter, "residency", None) is not DataResidency.INDIA:
            raise SystemExit(
                f"refusing to start: PROVIDER_{port.value.upper()} selects {type(adapter).__name__}, "
                "which does not keep call data in India (FR-02)"
            )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    install_worker_log_handler()
    # The provider gate runs first (ADR-009, SC-117), so a refusal names the mock it refused,
    # and every port this worker owns is resolved now rather than on the first call.
    providers = resolve_app_providers_or_exit(VOICE_ORCHESTRATOR_APP, only=CALL_PORTS)
    refuse_engines_outside_india(providers)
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
