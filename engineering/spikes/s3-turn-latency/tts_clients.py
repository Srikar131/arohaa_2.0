"""TTS clients for the turn runner: Sarvam `bulbul:v4-flash` and Cartesia `sonic-3.6` on persistent sockets.

Both follow the same shape: one socket stays open across turns (Doc 02's persistent pool), one synthesis is in
flight at a time, and `speak` reports when the text was written and when the first audio byte arrived. Sarvam
is the default voice. Cartesia is used only under FR-08: synthetic text in a benchmark, never failover.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Final, Protocol
from urllib.parse import urlencode

from s3_config import (
    CARTESIA_TTS_WS_URL,
    CARTESIA_VERSION,
    SAMPLE_RATE,
    SARVAM_TTS_WS_URL,
    TTS_MODEL_CARTESIA,
    TTS_MODEL_SARVAM,
    LanguageMode,
)
from s3_pricing import VENDOR_CARTESIA, VENDOR_SARVAM
from ws_transport import KIND_CLOSED, KIND_TEXT, WsConnection, WsConnector, WsHandshakeError

_FIRST_AUDIO_TIMEOUT_S: Final = 10.0
_COMPLETE_TIMEOUT_S: Final = 15.0


class TtsError(RuntimeError):
    """The synthesis failed. The message is safe to store with results."""


@dataclass
class TtsResult:
    """What one synthesis produced. Times are on the run's clock."""

    sent_at: float
    first_audio_at: float | None = None
    finished_at: float | None = None
    audio_bytes: int = 0
    error: str | None = None
    #: The synthesized PCM, kept only when the client was asked to collect it.
    audio: bytearray | None = None
    #: (word, start seconds, end seconds) from Cartesia, in order. Sarvam provides no word timing.
    word_timings: list[tuple[str, float, float]] = field(default_factory=list)


class TtsClient(Protocol):
    vendor: str
    model: str

    async def prepare(self, language: LanguageMode) -> None: ...

    async def speak(self, text: str, language: LanguageMode) -> TtsResult: ...

    async def ping(self) -> None: ...

    async def close(self) -> None: ...


class _Pending:
    """One in-flight synthesis, driven by the socket's reader task."""

    def __init__(self, sent_at: float, *, collect_audio: bool = False) -> None:
        self.result = TtsResult(sent_at=sent_at, audio=bytearray() if collect_audio else None)
        self.first_audio = asyncio.Event()
        self.done = asyncio.Event()

    def audio(self, data: bytes, arrival: float) -> None:
        if self.result.first_audio_at is None:
            self.result.first_audio_at = arrival
            self.first_audio.set()
        self.result.audio_bytes += len(data)
        if self.result.audio is not None:
            self.result.audio.extend(data)

    def finish(self, arrival: float) -> None:
        self.result.finished_at = arrival
        self.first_audio.set()
        self.done.set()

    def fail(self, message: str, arrival: float) -> None:
        self.result.error = message
        self.finish(arrival)


class _PersistentSocket:
    """Connection management and the reader task shared by both TTS clients."""

    def __init__(
        self,
        connector: WsConnector,
        *,
        clock: Callable[[], float] = perf_counter,
        collect_audio: bool = False,
    ) -> None:
        self._connector = connector
        self._clock = clock
        self._collect_audio = collect_audio
        self._websocket: WsConnection | None = None
        self._reader: asyncio.Task[None] | None = None
        self._pending: _Pending | None = None

    def _url(self) -> str:
        raise NotImplementedError

    def _headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _handle_message(self, payload: dict[str, Any], arrival: float) -> None:
        raise NotImplementedError

    async def _ensure_open(self) -> None:
        if self._websocket is not None and not (self._reader is None or self._reader.done()):
            return
        try:
            self._websocket = await self._connector(self._url(), self._headers())
        except WsHandshakeError as exc:
            raise TtsError(f"handshake failed: status {exc.status}, {exc.reason}") from None
        self._reader = asyncio.create_task(self._read_loop())
        await self._on_connected()

    async def _on_connected(self) -> None:
        """Subclasses reset per-connection state here."""

    async def _read_loop(self) -> None:
        websocket = self._websocket
        assert websocket is not None
        try:
            while True:
                message = await websocket.receive()
                arrival = self._clock()
                if message.kind == KIND_CLOSED:
                    if self._pending is not None:
                        self._pending.fail(f"connection closed with code {message.close_code}", arrival)
                    return
                if message.kind != KIND_TEXT or not isinstance(message.data, str):
                    continue
                try:
                    payload = json.loads(message.data)
                except ValueError:
                    continue
                if isinstance(payload, dict):
                    self._handle_message(payload, arrival)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._pending is not None:
                self._pending.fail(f"read failed: {type(exc).__name__}", self._clock())

    async def _send_json(self, payload: dict[str, Any]) -> None:
        if self._websocket is None:
            raise TtsError("the connection is not open")
        try:
            await self._websocket.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception as exc:
            raise TtsError(f"send failed: {type(exc).__name__}") from None

    async def _await_synthesis(self, pending: _Pending) -> TtsResult:
        """Wait for the first audio byte, then for the synthesis to finish, both bounded."""
        try:
            try:
                await asyncio.wait_for(pending.first_audio.wait(), _FIRST_AUDIO_TIMEOUT_S)
            except TimeoutError:
                pending.result.error = "timed out waiting for the first audio byte"
                return pending.result
            try:
                await asyncio.wait_for(pending.done.wait(), _COMPLETE_TIMEOUT_S)
            except TimeoutError:
                pending.result.error = "timed out waiting for the synthesis to finish"
            return pending.result
        finally:
            self._pending = None

    async def ping(self) -> None:
        """Default: nothing to send. The Sarvam client overrides this."""

    async def close(self) -> None:
        if self._websocket is not None:
            with contextlib.suppress(Exception):
                await self._websocket.close()
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader
        self._websocket = None
        self._reader = None


class SarvamTts(_PersistentSocket):
    """Sarvam `bulbul:v4-flash` over `wss://api.sarvam.ai/text-to-speech/ws`, 8 kHz linear PCM."""

    vendor: str = VENDOR_SARVAM
    model: str = TTS_MODEL_SARVAM

    def __init__(
        self,
        connector: WsConnector,
        api_key: str,
        *,
        sample_rate: int = SAMPLE_RATE,
        clock: Callable[[], float] = perf_counter,
        language_field: str = "language_code",
        collect_audio: bool = False,
    ) -> None:
        super().__init__(connector, clock=clock, collect_audio=collect_audio)
        self._api_key = api_key
        self._sample_rate = sample_rate
        self._language_field = language_field
        self._configured: tuple[str, str] | None = None

    def _url(self) -> str:
        return f"{SARVAM_TTS_WS_URL}?{urlencode({'model': self.model, 'send_completion_event': 'true'})}"

    def _headers(self) -> dict[str, str]:
        return {"Api-Subscription-Key": self._api_key}

    async def _on_connected(self) -> None:
        self._configured = None

    async def prepare(self, language: LanguageMode) -> None:
        """Connect if needed and send the voice configuration, before any time-critical work."""
        await self._ensure_open()
        wanted = (language.language_code, language.assistant_voice)
        if wanted == self._configured:
            return
        await self._send_json(
            {
                "type": "config",
                "data": {
                    "model": self.model,
                    self._language_field: language.language_code,
                    "speaker": language.assistant_voice,
                    "speech_sample_rate": str(self._sample_rate),
                    "output_audio_codec": "linear16",
                },
            }
        )
        self._configured = wanted

    async def speak(self, text: str, language: LanguageMode) -> TtsResult:
        await self.prepare(language)
        pending = _Pending(self._clock(), collect_audio=self._collect_audio)
        self._pending = pending
        await self._send_json({"type": "text", "data": {"text": text}})
        await self._send_json({"type": "flush"})
        return await self._await_synthesis(pending)

    def _handle_message(self, payload: dict[str, Any], arrival: float) -> None:
        pending = self._pending
        message_type = payload.get("type")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        if message_type == "audio":
            if pending is not None:
                pending.audio(base64.b64decode(data.get("audio", "")), arrival)
        elif message_type == "event":
            if data.get("event_type") == "final" and pending is not None:
                pending.finish(arrival)
        elif message_type == "error" and pending is not None:
            pending.fail(str(data.get("message", payload)), arrival)

    async def ping(self) -> None:
        if self._websocket is not None and not (self._reader is None or self._reader.done()):
            await self._send_json({"type": "ping"})


class CartesiaTts(_PersistentSocket):
    """Cartesia `sonic-3.6-2026-08-27` over `wss://api.cartesia.ai/tts/websocket`, 8 kHz linear PCM.

    `voice_ids` maps a Cartesia language code ("te", "hi", "en") to a voice id, read from the free voice list
    at the start of a run. Allowed only under FR-08 (synthetic text in a benchmark).
    """

    vendor: str = VENDOR_CARTESIA
    model: str = TTS_MODEL_CARTESIA

    def __init__(
        self,
        connector: WsConnector,
        api_key: str,
        voice_ids: Mapping[str, str],
        *,
        sample_rate: int = SAMPLE_RATE,
        clock: Callable[[], float] = perf_counter,
        collect_audio: bool = False,
        add_timestamps: bool = False,
    ) -> None:
        super().__init__(connector, clock=clock, collect_audio=collect_audio)
        self._api_key = api_key
        self._voice_ids = dict(voice_ids)
        self._sample_rate = sample_rate
        self._add_timestamps = add_timestamps
        self._active_context: str | None = None

    def _url(self) -> str:
        return CARTESIA_TTS_WS_URL

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self._api_key, "Cartesia-Version": CARTESIA_VERSION}

    async def prepare(self, language: LanguageMode) -> None:
        await self._ensure_open()
        if language.cartesia_language not in self._voice_ids:
            raise TtsError(f"no Cartesia voice available for language {language.cartesia_language!r}")

    async def speak(self, text: str, language: LanguageMode) -> TtsResult:
        await self.prepare(language)
        context_id = uuid.uuid4().hex
        pending = _Pending(self._clock(), collect_audio=self._collect_audio)
        self._pending = pending
        self._active_context = context_id
        await self._send_json(
            {
                "model_id": self.model,
                "transcript": text,
                "voice": {"mode": "id", "id": self._voice_ids[language.cartesia_language]},
                "language": language.cartesia_language,
                "context_id": context_id,
                "output_format": {
                    "container": "raw",
                    "encoding": "pcm_s16le",
                    "sample_rate": self._sample_rate,
                },
                "continue": False,
                "max_buffer_delay_ms": 0,
                "add_timestamps": self._add_timestamps,
            }
        )
        return await self._await_synthesis(pending)

    def _handle_message(self, payload: dict[str, Any], arrival: float) -> None:
        pending = self._pending
        if pending is None or payload.get("context_id") != self._active_context:
            return
        message_type = payload.get("type")
        if message_type == "chunk":
            pending.audio(base64.b64decode(payload.get("data") or ""), arrival)
        elif message_type == "timestamps":
            timestamps = payload.get("word_timestamps") or {}
            pending.result.word_timings.extend(
                zip(
                    timestamps.get("words", []),
                    timestamps.get("start", []),
                    timestamps.get("end", []),
                    strict=True,
                )
            )
        elif message_type == "done":
            pending.finish(arrival)
        elif message_type == "error":
            description = f"{payload.get('error_code')}: {payload.get('message')}"
            pending.fail(description, arrival)
