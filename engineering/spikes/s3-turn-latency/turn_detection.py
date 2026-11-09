"""Turn detection for the harness: Silero with Smart Turn v3.2 (E-06), Silero alone, and a smoke-test oracle.

`SileroSmartTurnDetector` follows the order of Pipecat 1.15.0's `TurnAnalyzerUserTurnStopStrategy`
(`turns/user_stop/turn_analyzer_user_turn_stop_strategy.py`): whenever Silero reports the user has stopped,
the runner sends `speech_end` to the ASR and Smart Turn runs on the audio so far. The ASR finalizes while
Smart Turn is thinking, as it would in the real pipeline. If Smart Turn says the turn is not finished, the
runner keeps streaming audio. If the caller resumes, the next stop asks Smart Turn again, and if the silence
goes on, Smart Turn's own fallback timeout ends the turn and `TURN_FALLBACK_COMPLETE` reports that (these
turns are real outcomes of the model, and appear in the distribution rather than being dropped).

Krisp is mocked in Phase 0 (FR-10), so its noise-suppression share of the first stage is not in these numbers.

`OracleDetector` is not a measurement of turn detection. It declares the turn finished a fixed time after the
true end of speech, and exists only so a smoke test can prove the other vendors' request shapes before the VAD
packages are installed. Its records are marked `measures_turn_detection: false`.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Final, Protocol

SMART_TURN_FALLBACK_STOP_SECS: Final = 3.0
SILERO_START_SECS: Final = 0.2
SILERO_CONFIDENCE: Final = 0.7
SILERO_MIN_VOLUME: Final = 0.6


class DetectorEvent(Enum):
    SPEECH_STARTED = "speech_started"
    VAD_STOPPED = "vad_stopped"
    TURN_FALLBACK_COMPLETE = "turn_fallback_complete"


class TurnVerdict(Enum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class TurnDetector(Protocol):
    name: str
    measures_turn_detection: bool

    def begin_turn(self, voice_end_sample: int) -> None: ...

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]: ...

    async def evaluate_turn(self) -> TurnVerdict: ...

    def describe(self) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class OracleDetector:
    """Declares the turn complete `stop_secs` after the true end of speech. Never a measurement of VAD."""

    name = "oracle_fixed_silence"
    measures_turn_detection = False

    def __init__(self, stop_secs: float, sample_rate: int = 8000) -> None:
        self._stop_samples = int(stop_secs * sample_rate)
        self._stop_secs = stop_secs
        self._sample_rate = sample_rate
        self._voice_end_sample = 0
        self._samples_seen = 0
        self._fired = False

    def begin_turn(self, voice_end_sample: int) -> None:
        self._voice_end_sample = voice_end_sample
        self._samples_seen = 0
        self._fired = False

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        self._samples_seen += len(frame) // 2
        if not self._fired and self._samples_seen >= self._voice_end_sample + self._stop_samples:
            self._fired = True
            return [DetectorEvent.VAD_STOPPED]
        return []

    async def evaluate_turn(self) -> TurnVerdict:
        return TurnVerdict.COMPLETE

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "stop_secs": self._stop_secs, "measures_turn_detection": False}

    async def close(self) -> None:
        return None


class SileroSmartTurnDetector:
    """Silero VAD with Smart Turn v3.2, run through Pipecat's own analyzers at 8 kHz.

    Pipecat is imported inside the constructor, so everything else in this spike runs without it installed.
    """

    name = "silero_smart_turn_v3"
    measures_turn_detection = True

    def __init__(
        self,
        stop_secs: float,
        *,
        sample_rate: int = 8000,
        start_secs: float = SILERO_START_SECS,
        confidence: float = SILERO_CONFIDENCE,
        min_volume: float = SILERO_MIN_VOLUME,
        smart_turn_stop_secs: float = SMART_TURN_FALLBACK_STOP_SECS,
    ) -> None:
        from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
        from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
        from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams, VADState

        self._complete_state = EndOfTurnState.COMPLETE
        self._speaking_state = VADState.SPEAKING
        self._quiet_state = VADState.QUIET
        self._vad_params = VADParams(
            stop_secs=stop_secs, start_secs=start_secs, confidence=confidence, min_volume=min_volume
        )
        self._stop_secs = stop_secs
        self._start_secs = start_secs
        self._smart_turn_stop_secs = smart_turn_stop_secs
        self._vad = SileroVADAnalyzer(sample_rate=sample_rate, params=self._vad_params)
        self._vad.set_sample_rate(sample_rate)
        self._turn = LocalSmartTurnAnalyzerV3(
            sample_rate=sample_rate, params=SmartTurnParams(stop_secs=smart_turn_stop_secs)
        )
        self._turn.set_sample_rate(sample_rate)
        self._state: Any = self._quiet_state
        self._speaking = False
        #: Smart Turn's probability at its last evaluation, for the per-turn record.
        self.last_probability: float | None = None

    def begin_turn(self, voice_end_sample: int) -> None:
        self._vad.set_params(self._vad_params)
        self._turn.clear()
        self._state = self._quiet_state
        self._speaking = False

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        state = await self._vad.analyze_audio(frame)
        events: list[DetectorEvent] = []
        if state != self._state and state in (self._speaking_state, self._quiet_state):
            if state == self._speaking_state:
                self._turn.update_vad_start_secs(self._start_secs)
                self._speaking = True
                events.append(DetectorEvent.SPEECH_STARTED)
            elif self._speaking:
                self._speaking = False
                events.append(DetectorEvent.VAD_STOPPED)
            self._state = state
        if self._turn.append_audio(frame, self._speaking) == self._complete_state:
            events.append(DetectorEvent.TURN_FALLBACK_COMPLETE)
        return events

    async def evaluate_turn(self) -> TurnVerdict:
        state, metrics = await self._turn.analyze_end_of_turn()
        self.last_probability = getattr(metrics, "probability", None)
        return TurnVerdict.COMPLETE if state == self._complete_state else TurnVerdict.INCOMPLETE

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "stop_secs": self._stop_secs,
            "start_secs": self._start_secs,
            "smart_turn_fallback_secs": self._smart_turn_stop_secs,
            "measures_turn_detection": True,
            "krisp_share": "not measured, mocked (FR-10)",
        }

    async def close(self) -> None:
        await self._vad.cleanup()
        await self._turn.cleanup()


class SileroVadOnlyDetector:
    """Silero alone: the turn ends at the first VAD stop, with no semantic check and no silence fallback.

    This is the alternative to Smart Turn for languages it does not handle (SC-165). It is fast, but it cannot
    tell a finished sentence from a pause, so a longer silence window is the only protection against ending a
    turn while the caller is still talking.
    """

    name = "silero_vad_only"
    measures_turn_detection = True

    def __init__(
        self,
        stop_secs: float,
        *,
        sample_rate: int = 8000,
        start_secs: float = SILERO_START_SECS,
        confidence: float = SILERO_CONFIDENCE,
        min_volume: float = SILERO_MIN_VOLUME,
    ) -> None:
        from pipecat.audio.vad.silero import SileroVADAnalyzer
        from pipecat.audio.vad.vad_analyzer import VADParams, VADState

        self._speaking_state = VADState.SPEAKING
        self._quiet_state = VADState.QUIET
        self._vad_params = VADParams(
            stop_secs=stop_secs, start_secs=start_secs, confidence=confidence, min_volume=min_volume
        )
        self._stop_secs = stop_secs
        self._start_secs = start_secs
        self._vad = SileroVADAnalyzer(sample_rate=sample_rate, params=self._vad_params)
        self._vad.set_sample_rate(sample_rate)
        self._state: Any = self._quiet_state
        self._speaking = False

    def begin_turn(self, voice_end_sample: int) -> None:
        self._vad.set_params(self._vad_params)
        self._state = self._quiet_state
        self._speaking = False

    async def on_frame(self, frame: bytes) -> list[DetectorEvent]:
        state = await self._vad.analyze_audio(frame)
        events: list[DetectorEvent] = []
        if state != self._state and state in (self._speaking_state, self._quiet_state):
            if state == self._speaking_state:
                self._speaking = True
                events.append(DetectorEvent.SPEECH_STARTED)
            elif self._speaking:
                self._speaking = False
                events.append(DetectorEvent.VAD_STOPPED)
            self._state = state
        return events

    async def evaluate_turn(self) -> TurnVerdict:
        return TurnVerdict.COMPLETE

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "stop_secs": self._stop_secs,
            "start_secs": self._start_secs,
            "measures_turn_detection": True,
            "krisp_share": "not measured, mocked (FR-10)",
        }

    async def close(self) -> None:
        await self._vad.cleanup()
