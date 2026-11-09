"""Pacing and rate-limit handling when the harness opens ASR sessions."""

from __future__ import annotations

import asyncio
from typing import Any

import harness_wiring
import pytest
from fakes import VirtualClock
from s3_config import LANGUAGE_MODES
from sarvam_asr import AsrError

TE = LANGUAGE_MODES["te-IN"]
RATE_LIMITED = "realtime: rate_limit_exceeded: Rate limit exceeded."


class Script:
    """What each successive open does: None succeeds, a string raises that error."""

    def __init__(self, outcomes: list[str | None]) -> None:
        self.outcomes = list(outcomes)
        self.opened_at: list[float] = []


def install(monkeypatch: pytest.MonkeyPatch, script: Script, clock: VirtualClock) -> None:
    class FakeSession:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            self.rate_limit_retries = 0

        async def open(self) -> None:
            script.opened_at.append(clock())
            outcome = script.outcomes.pop(0)
            if outcome is not None:
                raise AsrError(outcome)

    monkeypatch.setattr(harness_wiring, "SarvamRealtimeAsr", FakeSession)


def opener(clock: VirtualClock, interval: float, sleeps: list[float]):
    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)

    return harness_wiring.build_asr_opener(
        object(),  # type: ignore[arg-type]
        "key",
        endpoint="realtime",
        model="saaras:v4",
        chunk_ms=20,
        min_open_interval_s=interval,
        sleep=sleep,
        clock=clock,
    )


def test_without_pacing_a_rate_limit_is_raised_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = VirtualClock()
    script = Script([RATE_LIMITED])
    install(monkeypatch, script, clock)
    sleeps: list[float] = []
    with pytest.raises(AsrError, match="rate_limit_exceeded"):
        asyncio.run(opener(clock, 0.0, sleeps)(TE))
    assert sleeps == []


def test_opens_are_spaced_by_the_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = VirtualClock()
    script = Script([None, None, None])
    install(monkeypatch, script, clock)
    sleeps: list[float] = []
    open_asr = opener(clock, 16.0, sleeps)

    async def scenario() -> None:
        await open_asr(TE)
        clock.advance(5.0)
        await open_asr(TE)
        clock.advance(20.0)
        await open_asr(TE)

    asyncio.run(scenario())
    assert script.opened_at[1] - script.opened_at[0] == pytest.approx(16.0)
    # The third open was already later than the interval, so it did not wait.
    assert sleeps == [pytest.approx(11.0)]


def test_a_rate_limited_open_is_retried_and_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = VirtualClock()
    script = Script([RATE_LIMITED, RATE_LIMITED, None])
    install(monkeypatch, script, clock)
    sleeps: list[float] = []
    session = asyncio.run(opener(clock, 16.0, sleeps)(TE))
    assert session.rate_limit_retries == 2
    assert len(script.opened_at) == 3
    # The waits grow, and each retry also respects the interval.
    assert sleeps[0] == pytest.approx(20.0)
    assert sleeps[1] == pytest.approx(40.0)


def test_retries_stop_after_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = VirtualClock()
    script = Script([RATE_LIMITED] * 4)
    install(monkeypatch, script, clock)
    with pytest.raises(AsrError, match="rate_limit_exceeded"):
        asyncio.run(opener(clock, 16.0, [])(TE))
    assert len(script.opened_at) == 4


def test_any_other_open_error_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = VirtualClock()
    script = Script(["realtime: connection closed with code 1006"])
    install(monkeypatch, script, clock)
    with pytest.raises(AsrError, match="1006"):
        asyncio.run(opener(clock, 16.0, [])(TE))
    assert len(script.opened_at) == 1


def test_an_unknown_endpoint_is_refused_up_front() -> None:
    with pytest.raises(ValueError, match="unknown ASR endpoint"):
        harness_wiring.build_asr_opener(
            object(),  # type: ignore[arg-type]
            "key",
            endpoint="nope",
            model="saaras:v4",
            chunk_ms=20,
        )
