"""Local stand-in for Sarvam Realtime speech-to-text. MOCK_PROVIDER_NOT_FOR_PROD.

Shaped from ``wss://api.sarvam.ai/speech-to-text-realtime/ws`` (P0-V2 Q2, Q3): models, encodings,
8000 or 16000 Hz only, ``manual`` or ``vad`` endpointing, ``config.update`` at utterance
boundaries, ``transcript.partial`` and ``transcript.final`` events, and the close codes 1003, 1008
and 4000. Transcripts come from a script because no real recognition happens here. Chaos can
add transcript lag (the breaker's 400 ms trigger, Doc 08) and drop the socket mid-call.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from array import array
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, Self

from arohha_contracts.providers import (
    SARVAM_REALTIME_ASR_MODELS,
    AsrConfigUpdate,
    AsrEvent,
    AsrFinalTranscript,
    AsrPartialTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    AsrSpeechStarted,
    DataResidency,
    ProviderError,
    ProviderRejectedError,
    ProviderUnavailableError,
    StreamingAsrSession,
)
from mocks.chaos import ChaosProfile

ALLOWED_SAMPLE_RATES = frozenset({8000, 16000})
INACTIVITY_CLOSE_CODE = 1008
REJECTED_CLOSE_CODE = 4000
_BYTES_PER_SAMPLE = {"linear16": 2, "linear32": 4, "mulaw": 1, "alaw": 1}
_DEFAULT_FINALS = {
    "te-IN": "నమస్కారం, నాకు అపాయింట్‌మెంట్ కావాలి",
    "hi-IN": "नमस्ते, मुझे अपॉइंटमेंट चाहिए",
    "en-IN": "Hello, I would like an appointment",
}
_PARTIAL_EVERY_MS = 200
_SILENCE_RMS = 300


@dataclass(frozen=True, slots=True)
class ScriptedUtterance:
    """What the next utterance transcribes to."""

    final_text: str
    partials: tuple[str, ...] = ()
    language: str | None = None


def _rms(chunk: bytes, encoding: str) -> float:
    """Root-mean-square energy for 16-bit PCM, or a coarse activity value for other encodings."""
    if encoding == "linear16" and len(chunk) >= 2:
        samples = array("h")
        samples.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
        return float((sum(sample * sample for sample in samples) / len(samples)) ** 0.5)
    return 0.0 if len(set(chunk)) <= 1 else float(_SILENCE_RMS) + 1.0


class SarvamRealtimeAsrMock:
    """Opens scripted sessions. ``queue_utterance`` scripts what the next utterance says."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "sarvam_realtime_asr_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        chaos: ChaosProfile | None = None,
        inactivity_timeout_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._chaos = chaos or ChaosProfile()
        self._inactivity_timeout_s = inactivity_timeout_s
        self._clock = clock
        self._utterances: deque[ScriptedUtterance] = deque()
        self.sessions: list[SarvamRealtimeAsrMockSession] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    def queue_utterance(
        self, final_text: str, partials: Sequence[str] = (), language: str | None = None
    ) -> None:
        """Script the next utterance. Without a script, a canned sentence is returned."""
        self._utterances.append(ScriptedUtterance(final_text, tuple(partials), language))

    def _next_utterance(self, language_code: str) -> ScriptedUtterance:
        if self._utterances:
            return self._utterances.popleft()
        detected = "te-IN" if language_code == "auto" else language_code
        return ScriptedUtterance(_DEFAULT_FINALS.get(detected, _DEFAULT_FINALS["en-IN"]))

    async def open_session(self, config: AsrSessionConfig) -> SarvamRealtimeAsrMockSession:
        await self._chaos.before_call("open_session")
        _validate_config(config)
        session = SarvamRealtimeAsrMockSession(
            self, config, self._chaos, self._inactivity_timeout_s, self._clock
        )
        self.sessions.append(session)
        return session

    async def aclose(self) -> None:
        self.closed = True
        for session in self.sessions:
            await session.aclose()


def _validate_config(config: AsrSessionConfig) -> None:
    if config.model not in SARVAM_REALTIME_ASR_MODELS:
        raise ProviderRejectedError(
            f"unknown realtime model {config.model!r}", vendor_code=REJECTED_CLOSE_CODE
        )
    if config.sample_rate_hz not in ALLOWED_SAMPLE_RATES:
        raise ProviderRejectedError(
            f"sample_rate must be 8000 or 16000, got {config.sample_rate_hz}", vendor_code=REJECTED_CLOSE_CODE
        )
    if config.encoding not in _BYTES_PER_SAMPLE:
        raise ProviderRejectedError(
            f"unsupported encoding {config.encoding!r}", vendor_code=REJECTED_CLOSE_CODE
        )
    if config.keyterms and config.model != "saaras:v4":
        raise ProviderRejectedError("keyterms are saaras:v4 only", vendor_code=REJECTED_CLOSE_CODE)
    if len(config.keyterms) > 50 or any(len(term) > 64 for term in config.keyterms):
        raise ProviderRejectedError(
            "keyterms: at most 50 items of 64 characters", vendor_code=REJECTED_CLOSE_CODE
        )


class SarvamRealtimeAsrMockSession:
    """One scripted socket. Audio is consumed and transcripts follow the script's timing."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True

    def __init__(
        self,
        provider: SarvamRealtimeAsrMock,
        config: AsrSessionConfig,
        chaos: ChaosProfile,
        inactivity_timeout_s: float,
        clock: Callable[[], float],
    ) -> None:
        self._provider = provider
        self._config = config
        self._chaos = chaos
        self._inactivity_timeout_s = inactivity_timeout_s
        self._clock = clock
        self._queue: asyncio.Queue[AsrEvent | None] = asyncio.Queue()
        self._closed = False
        self._last_activity = clock()
        self._utterance_id: str | None = None
        self._utterance: ScriptedUtterance | None = None
        self._partial_index = 0
        self._ms_since_partial = 0.0
        self._silence_ms = 0.0
        self.audio_bytes_received = 0

    def _bytes_per_ms(self) -> float:
        return _BYTES_PER_SAMPLE[self._config.encoding] * self._config.sample_rate_hz / 1000

    def _close(self, close_code: int, reason: str) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put_nowait(AsrSessionClosed(close_code=close_code, reason=reason))
        self._queue.put_nowait(None)

    async def _before(self, operation: str) -> None:
        """The checks every client frame goes through: closed socket, inactivity, chaos."""
        if self._closed:
            raise ProviderUnavailableError("the session is closed", vendor_code="closed")
        if self._clock() - self._last_activity > self._inactivity_timeout_s:
            self._close(INACTIVITY_CLOSE_CODE, "Inactivity timeout")
            raise ProviderUnavailableError("closed for inactivity", vendor_code=INACTIVITY_CLOSE_CODE)
        try:
            await self._chaos.before_call(operation)
        except ProviderError as error:
            self._close(1011 if error.vendor_code is None else 1006, str(error))
            raise
        self._last_activity = self._clock()

    def _begin_utterance(self) -> None:
        self._utterance_id = uuid.uuid4().hex
        self._utterance = self._provider._next_utterance(self._config.language_code)
        self._partial_index = 0
        self._ms_since_partial = 0.0
        self._silence_ms = 0.0
        self._queue.put_nowait(AsrSpeechStarted(self._utterance_id))

    def _language_field(self, utterance: ScriptedUtterance) -> str | None:
        if self._config.language_code == "auto":
            return utterance.language or "te-IN"
        return None

    def _partial_text(self, utterance: ScriptedUtterance) -> str | None:
        if utterance.partials:
            if self._partial_index < len(utterance.partials):
                return utterance.partials[self._partial_index]
            return None
        words = utterance.final_text.split()
        cut = self._partial_index + 1
        return " ".join(words[:cut]) if cut <= len(words) else None

    async def _emit_partial_if_due(self, audio_ms: float) -> None:
        if self._utterance is None or self._utterance_id is None or self._config.stream_type == "simulated":
            return
        self._ms_since_partial += audio_ms
        if self._ms_since_partial < _PARTIAL_EVERY_MS:
            return
        self._ms_since_partial = 0.0
        text = self._partial_text(self._utterance)
        if text is None:
            return
        await self._chaos.before_chunk("transcript.partial", self._partial_index)
        self._queue.put_nowait(
            AsrPartialTranscript(self._utterance_id, text, self._language_field(self._utterance))
        )
        self._partial_index += 1

    async def _finalize(self) -> None:
        if self._utterance is None or self._utterance_id is None:
            return
        await self._chaos.before_chunk("transcript.final", self._partial_index + 1)
        self._queue.put_nowait(
            AsrFinalTranscript(
                self._utterance_id, self._utterance.final_text, self._language_field(self._utterance)
            )
        )
        self._utterance = None
        self._utterance_id = None

    async def send_audio(self, chunk: bytes) -> None:
        await self._before("send_audio")
        self.audio_bytes_received += len(chunk)
        audio_ms = len(chunk) / self._bytes_per_ms()
        energetic = _rms(chunk, self._config.encoding) > _SILENCE_RMS

        if self._config.endpointing == "manual":
            if self._utterance is not None:
                await self._emit_partial_if_due(audio_ms)
            return

        if self._utterance is None:
            if energetic:
                self._begin_utterance()
                await self._emit_partial_if_due(audio_ms)
            return
        await self._emit_partial_if_due(audio_ms)
        if energetic:
            self._silence_ms = 0.0
            return
        self._silence_ms += audio_ms
        if self._silence_ms >= self._config.silence_duration_ms:
            await self._finalize()

    async def speech_start(self) -> None:
        await self._before("speech_start")
        if self._config.endpointing == "manual" and self._utterance is None:
            self._begin_utterance()

    async def speech_end(self) -> None:
        await self._before("speech_end")
        if self._config.endpointing == "manual":
            await self._finalize()

    async def flush(self) -> None:
        await self._before("flush")
        await self._finalize()

    async def update_config(self, update: AsrConfigUpdate) -> None:
        await self._before("config.update")
        changes = {
            name: value
            for name, value in (
                ("language_code", update.language_code),
                ("prompt", update.prompt),
                ("mode", update.mode),
                ("stream_type", update.stream_type),
                ("endpointing", update.endpointing),
            )
            if value is not None
        }
        if changes:
            config = self._config
            self._config = AsrSessionConfig(
                model=config.model,
                language_code=str(changes.get("language_code", config.language_code)),
                encoding=config.encoding,
                sample_rate_hz=config.sample_rate_hz,
                stream_type=changes.get("stream_type", config.stream_type),  # type: ignore[arg-type]
                endpointing=changes.get("endpointing", config.endpointing),  # type: ignore[arg-type]
                silence_duration_ms=config.silence_duration_ms,
                mode=changes.get("mode", config.mode),  # type: ignore[arg-type]
                prompt=changes.get("prompt", config.prompt),
                keyterms=config.keyterms,
            )

    async def ping(self) -> None:
        await self._before("ping")

    async def events(self) -> AsyncIterator[AsrEvent]:
        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    async def aclose(self) -> None:
        self._close(1000, "client closed")


__all__ = ["SarvamRealtimeAsrMock", "SarvamRealtimeAsrMockSession", "StreamingAsrSession"]
