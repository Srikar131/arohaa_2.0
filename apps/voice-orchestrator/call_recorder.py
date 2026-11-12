"""Keeps one call's audio and writes it as a two-channel WAV file: caller left, agent right.

Both channels sit on the same clock, the time since the recording started, so a line of the
transcript stamped with ``at_ms`` can be found in the file. The file stays on this server
(FR-02): the path is under RECORDINGS_DIR and is never uploaded anywhere.
"""

from __future__ import annotations

import time
import wave
from array import array
from pathlib import Path
from typing import Final

from livekit import rtc

RECORDING_SAMPLE_RATE: Final = 16000
_BYTES_PER_SECOND: Final = RECORDING_SAMPLE_RATE * 2
# The caller's frames arrive in real time. A gap larger than this is filled with silence, so a
# stalled microphone does not pull the two channels apart.
_GAP_BYTES: Final = _BYTES_PER_SECOND // 5


class CallRecorder:
    def __init__(self, agent_sample_rate: int) -> None:
        self._caller = bytearray()
        self._agent = bytearray()
        self._resampler = (
            None
            if agent_sample_rate == RECORDING_SAMPLE_RATE
            else rtc.AudioResampler(agent_sample_rate, RECORDING_SAMPLE_RATE)
        )
        self._started_at: float | None = None

    def start(self) -> None:
        if self._started_at is None:
            self._started_at = time.perf_counter()

    @property
    def started(self) -> bool:
        return self._started_at is not None

    def elapsed_ms(self) -> int:
        """Milliseconds since the recording started, the clock of the transcript's ``at_ms``."""
        if self._started_at is None:
            return 0
        return round((time.perf_counter() - self._started_at) * 1000)

    def _now_bytes(self) -> int:
        assert self._started_at is not None
        position = int((time.perf_counter() - self._started_at) * RECORDING_SAMPLE_RATE) * 2
        return position

    def caller(self, pcm: bytes) -> None:
        """One microphone frame at 16 kHz, as it arrived."""
        if self._started_at is None:
            return
        behind = self._now_bytes() - len(pcm) - len(self._caller)
        if behind > _GAP_BYTES:
            self._caller.extend(bytes(behind - behind % 2))
        self._caller.extend(pcm)

    def agent(self, pcm: bytes) -> None:
        """Agent audio at the voice's own rate, at the moment it is handed to the room."""
        if self._started_at is None:
            return
        if self._resampler is not None:
            frames = self._resampler.push(bytearray(pcm))
            pcm = b"".join(frame.data.tobytes() for frame in frames)
        if not pcm:
            return
        # Speech already queued plays first, so a new sentence starts where the last one ends.
        gap = self._now_bytes() - len(self._agent)
        if gap > 0:
            self._agent.extend(bytes(gap))
        self._agent.extend(pcm)

    def seconds(self) -> float:
        return max(len(self._caller), len(self._agent)) / _BYTES_PER_SECOND

    def write(self, path: Path) -> None:
        """Write the file. Blocking: call it from a thread."""
        if self._resampler is not None:
            tail = b"".join(frame.data.tobytes() for frame in self._resampler.flush())
            self._agent.extend(tail)
        length = max(len(self._caller), len(self._agent))
        length += length % 2
        left = array("h", bytes(self._caller) + bytes(length - len(self._caller)))
        right = array("h", bytes(self._agent) + bytes(length - len(self._agent)))
        both = array("h", bytes(length * 2))
        both[0::2] = left
        both[1::2] = right
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        with wave.open(str(partial), "wb") as file:
            file.setnchannels(2)
            file.setsampwidth(2)
            file.setframerate(RECORDING_SAMPLE_RATE)
            file.writeframes(both.tobytes())
        partial.replace(path)
