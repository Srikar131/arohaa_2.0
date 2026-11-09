"""Local stand-ins for Sarvam Bulbul and Cartesia Sonic streaming TTS. MOCK_PROVIDER_NOT_FOR_PROD.

Sarvam shape: ``wss://api.sarvam.ai/text-to-speech/ws?model=bulbul:v4-flash``. Frame order is config,
text (1 to 2,500 characters), flush; idle sockets close after a minute; no word timestamps exist
(P0-V2 Q4, P0-V3 summary 3). Cartesia is the scoped FR-08 exception: pinned snapshot, opt-in
only, and never a failover path, so its mock says so in its attributes (SC-145, SC-151).

Audio is a quiet deterministic tone at the requested sample rate, so energy-based barge-in code
and frame timing can be tested. Nothing here opens a network connection.
"""

from __future__ import annotations

import asyncio
import math
import time
import uuid
from array import array
from collections.abc import AsyncIterator, Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import ClassVar, Self

from arohha_contracts.providers import (
    CARTESIA_TTS_MODEL,
    CARTESIA_TTS_SAMPLE_RATES,
    SARVAM_TTS_MAX_TEXT_CHARS,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_SAMPLE_RATES,
    DataResidency,
    ProviderError,
    ProviderRejectedError,
    ProviderUnavailableError,
    TtsAudioChunk,
    TtsCodec,
    TtsEvent,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
    TtsWordTimestamp,
)
from mocks.chaos import ChaosProfile

_MS_PER_CHARACTER = 55
_FRAME_MS = 20
_TONE_HZ = 220
_TONE_AMPLITUDE = 2000
_SARVAM_MODELS = frozenset({SARVAM_TTS_MODEL, "bulbul:v3"})
_SARVAM_LANGUAGES = frozenset(
    {"hi-IN", "en-IN", "te-IN", "bn-IN", "gu-IN", "kn-IN", "mr-IN", "pa-IN", "ta-IN"}
)
# P0-V2 Q4: the docs agree only on wav and linear16 at 8 kHz, and the design transcodes to G.711 itself.
_SARVAM_CODECS = frozenset({"wav", "linear16"})
_CARTESIA_CODECS = frozenset({"pcm_s16le"})
_INACTIVITY_CLOSE_SECONDS = 60.0


def _pcm_tone(sample_rate_hz: int, duration_ms: int, phase_offset: int) -> bytes:
    samples = sample_rate_hz * duration_ms // 1000
    step = 2 * math.pi * _TONE_HZ / sample_rate_hz
    pcm = array("h", (int(_TONE_AMPLITUDE * math.sin(step * (phase_offset + i))) for i in range(samples)))
    return pcm.tobytes()


def _wav_header(sample_rate_hz: int) -> bytes:
    """A streaming WAV header with an unknown data length (0xFFFFFFFF)."""
    channels = 1
    bits = 16
    byte_rate = sample_rate_hz * channels * bits // 8
    block_align = channels * bits // 8
    return (
        b"RIFF"
        + (0xFFFFFFFF).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + channels.to_bytes(2, "little")
        + sample_rate_hz.to_bytes(4, "little")
        + byte_rate.to_bytes(4, "little")
        + block_align.to_bytes(2, "little")
        + bits.to_bytes(2, "little")
        + b"data"
        + (0xFFFFFFFF).to_bytes(4, "little")
    )


@dataclass(frozen=True, slots=True)
class _Utterance:
    utterance_id: str
    text: str


class MockTtsSession:
    """One scripted synthesis socket. Shared by both mock TTS adapters."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True

    def __init__(
        self,
        config: TtsSessionConfig,
        chaos: ChaosProfile,
        *,
        max_text_chars: int,
        word_timestamps: bool,
        clock: Callable[[], float],
        inactivity_close_seconds: float,
    ) -> None:
        self._config = config
        self._chaos = chaos
        self._max_text_chars = max_text_chars
        self._word_timestamps = word_timestamps
        self._clock = clock
        self._inactivity_close_seconds = inactivity_close_seconds
        self._buffer: list[str] = []
        self._utterances: asyncio.Queue[_Utterance | None] = asyncio.Queue()
        self._last_activity = clock()
        self._closed = False
        self.texts_received: list[str] = []

    def _ensure_open(self) -> None:
        if self._closed:
            raise ProviderUnavailableError("the TTS session is closed", vendor_code="closed")
        if self._clock() - self._last_activity > self._inactivity_close_seconds:
            self._closed = True
            self._utterances.put_nowait(None)
            raise ProviderUnavailableError(
                "the connection closed after one minute of inactivity", vendor_code=1000
            )

    async def _before(self, operation: str) -> None:
        self._ensure_open()
        await self._chaos.before_call(operation)
        self._last_activity = self._clock()

    async def send_text(self, text: str) -> None:
        await self._before("send_text")
        if not 1 <= len(text) <= self._max_text_chars:
            raise ProviderRejectedError(
                f"text must be 1 to {self._max_text_chars} characters, got {len(text)}", vendor_code=400
            )
        self._buffer.append(text)
        self.texts_received.append(text)

    async def flush(self) -> None:
        await self._before("flush")
        if not self._buffer:
            return
        utterance = _Utterance(uuid.uuid4().hex, " ".join(self._buffer))
        self._buffer.clear()
        self._utterances.put_nowait(utterance)

    async def ping(self) -> None:
        await self._before("ping")

    def _audio_frames(self, utterance: _Utterance) -> Iterator[bytes]:
        sample_rate = self._config.sample_rate_hz
        total_ms = int(max(1, len(utterance.text)) * _MS_PER_CHARACTER / max(self._config.pace, 0.1))
        produced_ms = 0
        phase = 0
        first = True
        while produced_ms < total_ms:
            frame_ms = min(_FRAME_MS, total_ms - produced_ms)
            pcm = _pcm_tone(sample_rate, frame_ms, phase)
            phase += sample_rate * frame_ms // 1000
            produced_ms += frame_ms
            if first and self._config.codec == "wav":
                pcm = _wav_header(sample_rate) + pcm
            first = False
            yield pcm

    def _word_events(self, utterance: _Utterance) -> list[TtsWordTimestamp]:
        words = utterance.text.split() or [utterance.text]
        per_word = max(1, int(len(utterance.text) * _MS_PER_CHARACTER / len(words)))
        return [
            TtsWordTimestamp(utterance.utterance_id, word, index * per_word, (index + 1) * per_word)
            for index, word in enumerate(words)
        ]

    async def events(self) -> AsyncIterator[TtsEvent]:
        codec: TtsCodec = self._config.codec
        while True:
            utterance = await self._utterances.get()
            if utterance is None:
                yield TtsSessionClosed(close_code=1000, reason="session closed")
                return
            try:
                await self._chaos.before_call("synthesize")
                if self._word_timestamps:
                    for event in self._word_events(utterance):
                        yield event
                audio_ms = 0
                for sequence, frame in enumerate(self._audio_frames(utterance)):
                    await self._chaos.before_chunk("audio", sequence)
                    audio_ms += _FRAME_MS
                    yield TtsAudioChunk(
                        utterance_id=utterance.utterance_id,
                        sequence=sequence,
                        audio=frame,
                        sample_rate_hz=self._config.sample_rate_hz,
                        codec=codec,
                    )
            except ProviderError as error:
                self._closed = True
                yield TtsSessionClosed(close_code=1011, reason=str(error))
                return
            yield TtsUtteranceDone(utterance.utterance_id, len(utterance.text), audio_ms)

    async def aclose(self) -> None:
        if not self._closed:
            self._closed = True
            self._utterances.put_nowait(None)


class SarvamBulbulTtsMock:
    """Bulbul v4 Flash streaming, India (Sarvam). The default TTS adapter."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "sarvam_bulbul_tts_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA
    failover_eligible: ClassVar[bool] = True
    supports_word_timestamps: ClassVar[bool] = False

    def __init__(
        self, *, chaos: ChaosProfile | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._chaos = chaos or ChaosProfile()
        self._clock = clock
        self.sessions: list[MockTtsSession] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    async def open_session(self, config: TtsSessionConfig) -> MockTtsSession:
        await self._chaos.before_call("open_session")
        if config.model not in _SARVAM_MODELS:
            raise ProviderRejectedError(f"unknown Sarvam TTS model {config.model!r}", vendor_code=400)
        if config.sample_rate_hz not in SARVAM_TTS_SAMPLE_RATES:
            raise ProviderRejectedError(
                f"speech_sample_rate must be one of {sorted(SARVAM_TTS_SAMPLE_RATES)}", vendor_code=400
            )
        if config.codec not in _SARVAM_CODECS:
            raise ProviderRejectedError(f"unsupported output codec {config.codec!r}", vendor_code=400)
        if config.language_code not in _SARVAM_LANGUAGES:
            raise ProviderRejectedError(f"unsupported language {config.language_code!r}", vendor_code=400)
        if not 0.5 <= config.pace <= 2.0:
            raise ProviderRejectedError("pace must be between 0.5 and 2.0", vendor_code=400)
        if not config.speaker:
            raise ProviderRejectedError("speaker is required", vendor_code=400)
        if config.word_timestamps:
            raise ProviderRejectedError("Sarvam provides no word timestamps", vendor_code=400)
        session = MockTtsSession(
            config,
            self._chaos,
            max_text_chars=SARVAM_TTS_MAX_TEXT_CHARS,
            word_timestamps=False,
            clock=self._clock,
            inactivity_close_seconds=_INACTIVITY_CLOSE_SECONDS,
        )
        self.sessions.append(session)
        return session

    async def aclose(self) -> None:
        self.closed = True
        for session in self.sessions:
            await session.aclose()


class CartesiaSonicTtsMock:
    """Cartesia Sonic 3.6, opt-in only and never a failover target (FR-08 scope notes)."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "cartesia_sonic_tts_mock"
    # The default endpoint routes to the closest region and does not guarantee India (SC-145).
    residency: ClassVar[DataResidency] = DataResidency.UNVERIFIED_OUTSIDE_INDIA
    failover_eligible: ClassVar[bool] = False
    supports_word_timestamps: ClassVar[bool] = True

    def __init__(
        self, *, chaos: ChaosProfile | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._chaos = chaos or ChaosProfile()
        self._clock = clock
        self.sessions: list[MockTtsSession] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    async def open_session(self, config: TtsSessionConfig) -> MockTtsSession:
        await self._chaos.before_call("open_session")
        if config.model != CARTESIA_TTS_MODEL:
            raise ProviderRejectedError(
                f"Cartesia must use the pinned snapshot {CARTESIA_TTS_MODEL} (SC-145)", vendor_code=400
            )
        if config.sample_rate_hz not in CARTESIA_TTS_SAMPLE_RATES:
            raise ProviderRejectedError(
                f"sample_rate must be one of {sorted(CARTESIA_TTS_SAMPLE_RATES)}", vendor_code=400
            )
        if config.codec not in _CARTESIA_CODECS:
            raise ProviderRejectedError(
                f"this mock produces only pcm_s16le, got {config.codec!r}", vendor_code=400
            )
        session = MockTtsSession(
            config,
            self._chaos,
            max_text_chars=SARVAM_TTS_MAX_TEXT_CHARS,
            word_timestamps=config.word_timestamps,
            clock=self._clock,
            inactivity_close_seconds=_INACTIVITY_CLOSE_SECONDS,
        )
        self.sessions.append(session)
        return session

    async def aclose(self) -> None:
        self.closed = True
        for session in self.sessions:
            await session.aclose()
