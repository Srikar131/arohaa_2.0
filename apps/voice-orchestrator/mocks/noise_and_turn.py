"""Local stand-in for Krisp VIVA noise suppression and Smart Turn v3.2. MOCK_PROVIDER_NOT_FOR_PROD.

FR-10 keeps Krisp behind this mock in Phase 0, and SC-164 keeps its licence traffic an open founder
decision. The real SDK processes audio on our servers (P0-V3 Q8). This mock is a working
noise gate, an energy-based VAD and a scriptable end-of-turn predictor, with vendor facts carried
over: 8 kHz telephony sample rates, and Telugu absent from Smart Turn's published language list.
It opens no network connection.
"""

from __future__ import annotations

from array import array
from collections import deque
from collections.abc import Mapping, Sequence
from typing import ClassVar, Self

from arohha_contracts.providers import (
    KRISP_SAMPLE_RATES,
    AudioFrame,
    DataResidency,
    ProviderRejectedError,
    TurnPrediction,
    VadDecision,
)
from mocks.chaos import ChaosProfile

# P0-V3 Q9: the Smart Turn v3.2 README lists these 23 languages. Telugu is not one of them.
SMART_TURN_LANGUAGES = frozenset(
    {
        "ar",
        "bn",
        "zh",
        "da",
        "nl",
        "de",
        "en",
        "fi",
        "fr",
        "hi",
        "id",
        "it",
        "ja",
        "ko",
        "mr",
        "no",
        "pl",
        "pt",
        "ru",
        "es",
        "tr",
        "uk",
        "vi",
    }
)
SMART_TURN_MODEL = "smart-turn-v3.2-cpu"
_NOISE_GATE_RMS = 180.0
_VAD_SPEECH_RMS = 300.0
_END_OF_TURN_SILENCE_MS = 200.0


def _samples(frame: AudioFrame) -> array[int]:
    pcm = array("h")
    pcm.frombytes(frame.pcm_s16le[: len(frame.pcm_s16le) - (len(frame.pcm_s16le) % 2)])
    return pcm


def _rms(samples: array[int]) -> float:
    if not samples:
        return 0.0
    return float((sum(sample * sample for sample in samples) / len(samples)) ** 0.5)


class KrispSmartTurnMock:
    """Denoises, classifies voice activity and predicts end of turn."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "krisp_smart_turn_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(self, *, chaos: ChaosProfile | None = None) -> None:
        self._chaos = chaos or ChaosProfile()
        self._predictions: deque[TurnPrediction] = deque()
        self.frames_denoised = 0
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    def queue_prediction(self, turn_complete: bool, probability: float = 0.95) -> None:
        """Script the next ``predict_end_of_turn`` answer."""
        self._predictions.append(
            TurnPrediction(
                turn_complete=turn_complete,
                probability=probability,
                inference_ms=15.0,
                model=SMART_TURN_MODEL,
                language_supported=True,
            )
        )

    @staticmethod
    def _require_sample_rate(frame: AudioFrame) -> None:
        if frame.sample_rate_hz not in KRISP_SAMPLE_RATES:
            raise ProviderRejectedError(
                f"sample rate {frame.sample_rate_hz} is not supported by the telephony models",
                vendor_code="sample_rate",
            )

    async def denoise(self, frame: AudioFrame) -> AudioFrame:
        await self._chaos.before_call("denoise")
        self._require_sample_rate(frame)
        samples = _samples(frame)
        gated = bytes(len(frame.pcm_s16le)) if _rms(samples) < _NOISE_GATE_RMS else samples.tobytes()
        self.frames_denoised += 1
        return AudioFrame(pcm_s16le=gated, sample_rate_hz=frame.sample_rate_hz)

    async def classify_voice_activity(self, frame: AudioFrame) -> VadDecision:
        await self._chaos.before_call("classify_voice_activity")
        self._require_sample_rate(frame)
        energy = _rms(_samples(frame))
        return VadDecision(is_speech=energy >= _VAD_SPEECH_RMS, confidence=min(energy / 4000.0, 1.0))

    async def predict_end_of_turn(self, frames: Sequence[AudioFrame], language_code: str) -> TurnPrediction:
        await self._chaos.before_call("predict_end_of_turn")
        language_supported = language_code.split("-")[0].lower() in SMART_TURN_LANGUAGES
        if self._predictions:
            prediction = self._predictions.popleft()
            return TurnPrediction(
                turn_complete=prediction.turn_complete,
                probability=prediction.probability,
                inference_ms=prediction.inference_ms,
                model=prediction.model,
                language_supported=language_supported,
            )
        trailing_silence = 0.0
        for frame in reversed(frames):
            if _rms(_samples(frame)) >= _VAD_SPEECH_RMS:
                break
            trailing_silence += frame.duration_ms
        complete = trailing_silence >= _END_OF_TURN_SILENCE_MS
        return TurnPrediction(
            turn_complete=complete,
            probability=0.9 if complete else 0.1,
            inference_ms=15.0,
            model=SMART_TURN_MODEL,
            language_supported=language_supported,
        )

    async def aclose(self) -> None:
        self.closed = True
