"""Real-time pacing for the caller audio, on `time.perf_counter`.

`time.monotonic` on Windows under Python 3.12 only advances about every 15.6 ms, which is useless at this
scale, so every timestamp in this spike is `perf_counter`. A frame k is delivered at `start + (k + 1) * 20
ms`, the moment its last sample would have been spoken, computed from absolute deadlines so that scheduling
delays cannot accumulate into drift. `FramePacer` keeps how late each frame was, so a run can show its own
pacing was good enough.
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from time import perf_counter
from typing import Final

FRAME_SECONDS: Final = 0.02
#: Below this margin the wait yields to the event loop in a short spin rather than trusting a timer.
_SPIN_WINDOW_S: Final = 0.002

WaitUntil = Callable[[float], Awaitable[None]]


@contextmanager
def windows_timer_resolution(milliseconds: int = 1) -> Iterator[None]:
    """Ask Windows for 1 ms timers for the duration of a run. Does nothing on other platforms."""
    winmm = ctypes.WinDLL("winmm") if sys.platform == "win32" else None
    if winmm is not None:
        winmm.timeBeginPeriod(milliseconds)
    try:
        yield
    finally:
        if winmm is not None:
            winmm.timeEndPeriod(milliseconds)


async def wait_until_realtime(deadline: float) -> None:
    """Sleep close to the deadline, then yield in a short spin until it passes."""
    while True:
        remaining = deadline - perf_counter()
        if remaining <= 0:
            return
        if remaining > _SPIN_WINDOW_S:
            await asyncio.sleep(remaining - _SPIN_WINDOW_S)
        else:
            await asyncio.sleep(0)


class FramePacer:
    """Waits for each frame's deadline and records how late it actually was."""

    def __init__(
        self,
        wait_until: WaitUntil = wait_until_realtime,
        clock: Callable[[], float] = perf_counter,
        frame_seconds: float = FRAME_SECONDS,
    ) -> None:
        self._wait_until = wait_until
        self._clock = clock
        self._frame_seconds = frame_seconds
        self.started_at = 0.0
        self.lateness_ms: list[float] = []

    def start(self) -> float:
        """Fix the start of the stream and return it. Frame 0's last sample is `frame_seconds` later."""
        self.started_at = self._clock()
        return self.started_at

    async def wait_for_frame(self, index: int) -> None:
        """Wait until frame `index` has been fully "spoken"."""
        deadline = self.started_at + (index + 1) * self._frame_seconds
        await self._wait_until(deadline)
        self.lateness_ms.append(max(0.0, (self._clock() - deadline) * 1000.0))

    def summary(self) -> dict[str, float | int]:
        """Pacing quality for the per-turn record."""
        if not self.lateness_ms:
            return {"frames": 0, "max_ms": 0.0, "mean_ms": 0.0}
        return {
            "frames": len(self.lateness_ms),
            "max_ms": round(max(self.lateness_ms), 3),
            "mean_ms": round(sum(self.lateness_ms) / len(self.lateness_ms), 3),
        }
