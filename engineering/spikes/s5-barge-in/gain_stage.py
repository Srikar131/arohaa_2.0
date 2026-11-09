"""The ducking gain stage (SC-163): attenuate the assistant's audio by -12 dB at the output, smoothly, on
command.

Pipecat's `VolumeFrame` applies in order with queued audio, so it cannot duck audio already waiting to be
sent. This stage is a `BaseAudioMixer` (Pipecat calls `mix` once for every outgoing chunk, at the moment it
leaves the output queue), and the barge-in state machine changes its target gain out of band. A linear ramp
across the chunk avoids clicks. The audio processing is plain Python on 16-bit PCM, so it runs at chunk rate
without extra packages.

Only `build_ducking_mixer` touches Pipecat, so everything else is tested without it installed.
"""

from __future__ import annotations

import sys
from array import array
from typing import Any, Final

_INT16_MIN: Final = -32768
_INT16_MAX: Final = 32767
#: Long enough to avoid an audible click at 8 kHz, short enough to fit well inside the 120 ms budget.
DEFAULT_RAMP_MS: Final = 10.0


def db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


class SmoothedGain:
    """A gain applied per sample, moving linearly toward its target over `ramp_ms`."""

    def __init__(
        self, sample_rate: int, *, ramp_ms: float = DEFAULT_RAMP_MS, initial_db: float = 0.0
    ) -> None:
        self._sample_rate = sample_rate
        self._ramp_ms = ramp_ms
        self._current = db_to_linear(initial_db)
        self._target = self._current
        self._step = 0.0

    @property
    def current(self) -> float:
        return self._current

    @property
    def target(self) -> float:
        return self._target

    def set_target_db(self, db: float) -> None:
        """Set the gain the stage should move to. A repeat of the same target has no effect."""
        target = db_to_linear(db)
        if target == self._target:
            return
        self._target = target
        ramp_samples = max(1, round(self._sample_rate * self._ramp_ms / 1000.0))
        self._step = (self._target - self._current) / ramp_samples

    def set_sample_rate(self, sample_rate: int) -> None:
        self._sample_rate = sample_rate

    def apply(self, pcm: bytes) -> bytes:
        """Apply the gain to one chunk of 16-bit little-endian mono PCM."""
        samples = array("h")
        samples.frombytes(pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        current = self._current
        target = self._target
        step = self._step
        if step == 0.0 and current == 1.0:
            return pcm
        for index, value in enumerate(samples):
            if current != target:
                current += step
                if (step > 0.0 and current >= target) or (step < 0.0 and current <= target):
                    current = target
            scaled = round(value * current)
            samples[index] = max(_INT16_MIN, min(_INT16_MAX, scaled))
        self._current = current
        if sys.byteorder == "big":
            samples.byteswap()
        return samples.tobytes()


class DuckingController:
    """The switch the barge-in state machine operates: duck to -12 dB, or restore to 0 dB."""

    def __init__(
        self, sample_rate: int = 8000, *, duck_db: float = -12.0, ramp_ms: float = DEFAULT_RAMP_MS
    ) -> None:
        self._gain = SmoothedGain(sample_rate, ramp_ms=ramp_ms)
        self._duck_db = duck_db
        self.ducked = False
        self.duck_commands = 0
        self.restore_commands = 0
        self.speech_bytes_processed = 0

    def set_sample_rate(self, sample_rate: int) -> None:
        self._gain.set_sample_rate(sample_rate)

    def duck(self) -> None:
        self.ducked = True
        self.duck_commands += 1
        self._gain.set_target_db(self._duck_db)

    def restore(self) -> None:
        self.ducked = False
        self.restore_commands += 1
        self._gain.set_target_db(0.0)

    @property
    def gain_linear(self) -> float:
        return self._gain.current

    def process(self, pcm: bytes) -> bytes:
        """Apply the gain to one outgoing chunk, counting the speech that passed through.

        The mixer also receives silence while the output queue is empty, which must not count as handed-off
        speech when E-04 works out how far playback had reached.
        """
        if pcm.count(0) != len(pcm):
            self.speech_bytes_processed += len(pcm)
        return self._gain.apply(pcm)


def build_ducking_mixer(controller: DuckingController) -> Any:
    """A Pipecat `BaseAudioMixer` whose `mix` applies the ducking gain to every outgoing chunk."""
    from pipecat.audio.mixers.base_audio_mixer import BaseAudioMixer

    class DuckingMixer(BaseAudioMixer):
        """Applied at the output write point, so a duck reaches the next chunk leaving the queue."""

        async def start(self, sample_rate: int) -> None:
            controller.set_sample_rate(sample_rate)

        async def stop(self) -> None:
            return None

        async def process_frame(self, frame: Any) -> None:
            """Not used: the state machine operates the controller directly, out of band."""

        async def mix(self, audio: bytes) -> bytes:
            return controller.process(audio)

    return DuckingMixer()
