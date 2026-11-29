"""The worker's health endpoints.

``/healthz`` answers while the process and its event loop are alive. ``/readyz`` answers
200 only when the most recent LiveKit check succeeded and is recent enough to be trusted.
"""

from __future__ import annotations

import hmac
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from aiohttp import web
from live_logs import GLOBAL_WORKER_LOGS
from livekit_probe import ProbeResult

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class WorkerStatus:
    """The latest LiveKit check, shared between the probe loop and the health endpoints."""

    max_age_seconds: float
    last_result: ProbeResult | None = None
    clock: Callable[[], float] = field(default=time.monotonic)

    def record(self, result: ProbeResult) -> None:
        previous = self.last_result
        if previous is None or previous.reachable != result.reachable:
            logger.info("livekit reachable=%s detail=%s", result.reachable, result.detail)
        self.last_result = result

    def age_seconds(self) -> float | None:
        if self.last_result is None:
            return None
        return self.clock() - self.last_result.checked_at

    def is_ready(self) -> bool:
        age = self.age_seconds()
        return (
            self.last_result is not None
            and self.last_result.reachable
            and age is not None
            and age <= self.max_age_seconds
        )


async def _healthz(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "service": "voice-orchestrator"})


async def _readyz(request: web.Request) -> web.Response:
    status: WorkerStatus = request.app[STATUS_KEY]
    result = status.last_result
    age = status.age_seconds()
    ready = status.is_ready()
    body = {
        "status": "ready" if ready else "not_ready",
        "livekit": {
            "reachable": result.reachable if result is not None else False,
            "latency_ms": result.latency_ms if result is not None else None,
            "checked_seconds_ago": round(age, 1) if age is not None else None,
            **(result.detail if result is not None else {"error": "no_check_yet"}),
        },
    }
    return web.json_response(body, status=200 if ready else 503)


async def _logs(request: web.Request) -> web.Response:
    expected = request.app.get(LOGS_TOKEN_KEY)
    if not expected:
        return web.json_response({"error": "unauthorized"}, status=401)
    given = request.headers.get("X-Worker-Internal-Token", "").strip()
    if not given:
        auth = request.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            given = auth[7:].strip()
    if not given or not hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8")):
        return web.json_response({"error": "unauthorized"}, status=401)
    raw_limit = request.query.get("limit", "200")
    try:
        limit = max(1, min(int(raw_limit), 500))
    except ValueError:
        limit = 200
    return web.json_response({"logs": GLOBAL_WORKER_LOGS.recent(limit)})


STATUS_KEY: web.AppKey[WorkerStatus] = web.AppKey("worker_status", WorkerStatus)
LOGS_TOKEN_KEY: web.AppKey[str] = web.AppKey("logs_token", str)


def build_health_app(status: WorkerStatus, *, logs_token: str | None = None) -> web.Application:
    app = web.Application()
    app[STATUS_KEY] = status
    if logs_token and logs_token.strip():
        app[LOGS_TOKEN_KEY] = logs_token.strip()
    app.router.add_get("/healthz", _healthz)
    app.router.add_get("/readyz", _readyz)
    app.router.add_get("/logs", _logs)
    return app
