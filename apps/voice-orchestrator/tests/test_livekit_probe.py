"""The LiveKit reachability probe."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from livekit import api as livekit_api
from livekit_probe import LiveKitProbe


class FakeRooms:
    def __init__(self, behaviour: Any):
        self.behaviour = behaviour

    async def list_rooms(self, _request: Any) -> Any:
        return await self.behaviour()


class FakeClient:
    def __init__(self, behaviour: Any):
        self.room = FakeRooms(behaviour)
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True


class Rooms:
    def __init__(self, count: int):
        self.rooms = [object()] * count


@pytest.fixture
def probe_with(
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., tuple[LiveKitProbe, FakeClient]]:
    def factory(behaviour: Any, timeout: float = 0.1) -> tuple[LiveKitProbe, FakeClient]:
        client = FakeClient(behaviour)
        monkeypatch.setattr(livekit_api, "LiveKitAPI", lambda **_: client)
        return LiveKitProbe("ws://livekit.test:7880", "key", "secret", timeout), client

    return factory


async def test_reachable_server_reports_room_count(probe_with: Any) -> None:
    async def respond() -> Rooms:
        return Rooms(3)

    probe, client = probe_with(respond)
    result = await probe.check()
    await probe.aclose()

    assert result.reachable is True
    assert result.detail == {"active_rooms": 3}
    assert result.latency_ms >= 0
    assert client.closed is True


async def test_timeout_is_reported_not_raised(probe_with: Any) -> None:
    async def hang() -> Rooms:
        await asyncio.sleep(5)
        return Rooms(0)

    probe, _ = probe_with(hang, timeout=0.05)
    result = await probe.check()

    assert result.reachable is False
    assert result.detail == {"error": "timeout"}


async def test_connection_error_reports_only_the_error_class(probe_with: Any) -> None:
    async def refuse() -> Rooms:
        raise ConnectionRefusedError("ws://secret-host:7880 refused")

    probe, _ = probe_with(refuse)
    result = await probe.check()

    assert result.reachable is False
    assert result.detail == {"error": "ConnectionRefusedError"}
    assert "secret-host" not in repr(result)


async def test_client_is_built_with_the_configured_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def respond() -> Rooms:
        return Rooms(0)

    def factory(**kwargs: Any) -> FakeClient:
        captured.update(kwargs)
        return FakeClient(respond)

    monkeypatch.setattr(livekit_api, "LiveKitAPI", factory)
    probe = LiveKitProbe("ws://livekit.test:7880", "key-1", "secret-1", 0.5)

    await probe.check()
    await probe.aclose()

    assert captured["url"] == "ws://livekit.test:7880"
    assert captured["api_key"] == "key-1"
    assert captured["api_secret"] == "secret-1"
