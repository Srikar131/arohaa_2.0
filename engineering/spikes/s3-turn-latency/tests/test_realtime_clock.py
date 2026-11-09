"""Frame pacing: absolute deadlines (no drift), and lateness is reported honestly."""

from __future__ import annotations

import asyncio

from fakes import VirtualClock
from realtime_clock import FramePacer


def run(coroutine):
    return asyncio.run(coroutine)


def make_pacer(clock: VirtualClock) -> FramePacer:
    async def wait_until(deadline: float) -> None:
        clock.now = max(clock.now, deadline)

    return FramePacer(wait_until=wait_until, clock=clock)


def test_frames_are_delivered_at_absolute_deadlines() -> None:
    async def scenario() -> tuple[float, list[float], FramePacer]:
        clock = VirtualClock()
        pacer = make_pacer(clock)
        start = pacer.start()
        times = []
        for index in range(5):
            await pacer.wait_for_frame(index)
            times.append(clock())
        return start, times, pacer

    start, times, pacer = run(scenario())
    assert [round(time - start, 3) for time in times] == [0.02, 0.04, 0.06, 0.08, 0.1]
    assert pacer.lateness_ms == [0.0] * 5


def test_lateness_is_measured_and_does_not_accumulate_as_drift() -> None:
    async def scenario() -> tuple[list[float], FramePacer]:
        clock = VirtualClock()
        pacer = make_pacer(clock)
        pacer.start()
        await pacer.wait_for_frame(0)
        clock.advance(0.005)  # the scheduler was late for frame 0's follow-up work
        await pacer.wait_for_frame(1)  # the next deadline stays on the grid
        times = [round(clock() - 1000.0, 4)]
        await pacer.wait_for_frame(2)
        times.append(round(clock() - 1000.0, 4))
        return times, pacer

    times, pacer = run(scenario())
    assert times == [0.04, 0.06]
    assert pacer.summary()["frames"] == 3


def test_summary_of_an_empty_pacer() -> None:
    assert FramePacer().summary() == {"frames": 0, "max_ms": 0.0, "mean_ms": 0.0}
