"""Checks that the LiveKit server is reachable and accepts this worker's credentials."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

import aiohttp
from livekit import api as livekit_api

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Outcome of one reachability check. ``detail`` is safe to return to callers."""

    reachable: bool
    latency_ms: float
    detail: dict[str, Any]
    checked_at: float


class LiveKitChecker(Protocol):
    async def check(self) -> ProbeResult: ...

    async def aclose(self) -> None: ...


class LiveKitProbe:
    """Calls ``RoomService.ListRooms``, which proves the server answers and the API key works.

    Failures are recorded by exception class only, because error messages can contain
    connection details.
    """

    def __init__(self, url: str, api_key: str, api_secret: str, timeout_seconds: float) -> None:
        self._url = url
        self._api_key = api_key
        self._api_secret = api_secret
        self._timeout_seconds = timeout_seconds
        self._client: livekit_api.LiveKitAPI | None = None

    def _get_client(self) -> livekit_api.LiveKitAPI:
        if self._client is None:
            self._client = livekit_api.LiveKitAPI(
                url=self._url,
                api_key=self._api_key,
                api_secret=self._api_secret,
                timeout=aiohttp.ClientTimeout(total=self._timeout_seconds),
            )
        return self._client

    async def check(self) -> ProbeResult:
        started = time.perf_counter()
        checked_at = time.monotonic()
        try:
            async with asyncio.timeout(self._timeout_seconds):
                response = await self._get_client().room.list_rooms(livekit_api.ListRoomsRequest())
        except TimeoutError:
            return self._failure(started, checked_at, "timeout")
        except Exception as exc:
            return self._failure(started, checked_at, type(exc).__name__)
        return ProbeResult(
            reachable=True,
            latency_ms=self._elapsed_ms(started),
            detail={"active_rooms": len(response.rooms)},
            checked_at=checked_at,
        )

    def _failure(self, started: float, checked_at: float, reason: str) -> ProbeResult:
        return ProbeResult(
            reachable=False,
            latency_ms=self._elapsed_ms(started),
            detail={"error": reason},
            checked_at=checked_at,
        )

    @staticmethod
    def _elapsed_ms(started: float) -> float:
        return round((time.perf_counter() - started) * 1000, 1)

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()
