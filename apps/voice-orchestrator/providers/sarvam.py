"""Sarvam Realtime speech-to-text and Bulbul text-to-speech over their WebSockets.

Message shapes follow the vendor's pages, read on 2026-11-11, and the Phase 0 spike clients
(engineering/spikes/s3-turn-latency) that measured them:

* https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
* https://docs.sarvam.ai/api-reference/text-to-speech/stream

Nothing here retries: a failed socket is reported to the call, which decides what the caller
hears. No error message carries a request header, because the API key travels in one.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final, Self
from urllib.parse import urlencode

import aiohttp

from arohha_contracts.providers import (
    SARVAM_REALTIME_ASR_MODELS,
    SARVAM_TTS_MAX_TEXT_CHARS,
    SARVAM_TTS_MODELS,
    SARVAM_TTS_SAMPLE_RATES,
    SARVAM_TTS_V3_MODEL,
    AsrConfigUpdate,
    AsrEvent,
    AsrFinalTranscript,
    AsrPartialTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    AsrSpeechStarted,
    DataResidency,
    ProviderError,
    ProviderRateLimitedError,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StreamingAsrSession,
    StreamingTtsSession,
    TtsAudioChunk,
    TtsEvent,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

SARVAM_ASR_URL: Final = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
SARVAM_TTS_URL: Final = "wss://api.sarvam.ai/text-to-speech/ws"
# Instant Voice Cloning (beta): the same socket protocol as Bulbul, with a saved voice id
# (https://docs.sarvam.ai/api/api-guides-tutorials/voice-cloning/how-to/websocket-streaming,
# read 2026-11-13).
SARVAM_CLONE_TTS_URL: Final = "wss://api.sarvam.ai/voices/clone/ws"
SARVAM_CLONE_VOICES_URL: Final = "https://api.sarvam.ai/voices"
SARVAM_CLONE_TTS_MODEL: Final = "sarvam-instant-voice-cloning"
API_KEY_VARIABLE: Final = "SARVAM_API_KEY"

_OPEN_TIMEOUT_S: Final = 10.0
_MAX_MESSAGE_BYTES: Final = 16 * 1024 * 1024
# Sarvam's close codes: 1003 is a rate limit, 4000 a rejected parameter or a key not enabled.
_CLOSE_RATE_LIMITED: Final = 1003
_CLOSE_REJECTED: Final = 4000


def _api_key(environ: Mapping[str, str]) -> str:
    key = environ.get(API_KEY_VARIABLE, "").strip()
    if not key:
        raise ValueError(f"{API_KEY_VARIABLE} is not set")
    return key


def _handshake_error(what: str, error: aiohttp.ClientError) -> ProviderError:
    """Only the status: the exception object also holds the request headers."""
    status = error.status if isinstance(error, aiohttp.WSServerHandshakeError) else None
    message = f"Sarvam {what} handshake failed: status {status}, {type(error).__name__}"
    if status == 429:
        return ProviderRateLimitedError(message, vendor_code=status)
    if status is not None and 400 <= status < 500:
        return ProviderRejectedError(message, vendor_code=status)
    return ProviderUnavailableError(message, vendor_code=status)


class _Socket(ABC):
    """One WebSocket with a reader task that turns JSON messages into port events."""

    def __init__(self, websocket: aiohttp.ClientWebSocketResponse) -> None:
        self._websocket = websocket
        self._events: asyncio.Queue[Any] = asyncio.Queue()
        self._closed = False
        self._reader = asyncio.create_task(self._read())

    @property
    def closed(self) -> bool:
        return self._closed

    @abstractmethod
    def _on_message(self, payload: dict[str, Any], arrival: float) -> None:
        """Turn one JSON message from the vendor into events on the queue."""

    @abstractmethod
    def _closed_event(self, close_code: int, reason: str) -> Any:
        """The event that tells the reader this socket has closed."""

    async def _read(self) -> None:
        reason = "closed by the server"
        try:
            async for message in self._websocket:
                arrival = time.perf_counter()
                if message.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    payload = json.loads(message.data)
                except ValueError:
                    continue
                if isinstance(payload, dict):
                    self._on_message(payload, arrival)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = f"read failed: {type(error).__name__}"
        self._closed = True
        self._events.put_nowait(self._closed_event(self._websocket.close_code or 1006, reason))

    async def _send(self, payload: dict[str, Any]) -> None:
        if self._closed:
            raise ProviderUnavailableError("the Sarvam socket is closed")
        try:
            await self._websocket.send_str(json.dumps(payload, ensure_ascii=False))
        except (aiohttp.ClientError, ConnectionError, RuntimeError) as error:
            raise ProviderUnavailableError(f"Sarvam send failed: {type(error).__name__}") from None

    async def _iterate(self) -> AsyncIterator[Any]:
        while True:
            event = await self._events.get()
            yield event
            if isinstance(event, AsrSessionClosed | TtsSessionClosed):
                return

    async def aclose(self) -> None:
        self._closed = True
        self._reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._reader
        with contextlib.suppress(Exception):
            await self._websocket.close()


class _Provider:
    """The shared HTTP session. It is created on first use, inside the running event loop."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._http: aiohttp.ClientSession | None = None

    @property
    def adapter_name(self) -> str:
        return "sarvam"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.INDIA

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls(_api_key(environ))

    async def _connect(self, what: str, url: str, header: str) -> aiohttp.ClientWebSocketResponse:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        try:
            return await self._http.ws_connect(
                url,
                headers={header: self._api_key},
                compress=0,
                autoping=True,
                max_msg_size=_MAX_MESSAGE_BYTES,
                timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            )
        except aiohttp.ClientError as error:
            raise _handshake_error(what, error) from None
        except TimeoutError:
            raise ProviderTimeoutError(f"Sarvam {what} handshake timed out") from None

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None


# ---------------------------------------------------------------------------
# Speech-to-text
# ---------------------------------------------------------------------------


class SarvamAsrSession(_Socket, StreamingAsrSession):
    """One realtime transcription socket.

    ``speech_ended_at`` is when Sarvam's own voice detection last reported the end of speech
    (``time.perf_counter``). The port has no event for it; the call uses it only to time a turn.
    """

    def __init__(self, websocket: aiohttp.ClientWebSocketResponse) -> None:
        super().__init__(websocket)
        self._begun: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self.speech_ended_at: float | None = None
        self.final_arrived_at: float | None = None
        self.billed_audio_seconds: float | None = None
        self._session_ended = asyncio.Event()

    def _closed_event(self, close_code: int, reason: str) -> AsrSessionClosed:
        if not self._begun.done():
            self._begun.set_exception(_closed_error(close_code, reason))
        return AsrSessionClosed(close_code, reason)

    def _on_message(self, payload: dict[str, Any], arrival: float) -> None:
        event = payload.get("event")
        utterance = str(payload.get("utterance_idx", ""))
        language = payload.get("language")
        language = language if isinstance(language, str) and language else None
        if event == "session.begin":
            if not self._begun.done():
                self._begun.set_result(None)
        elif event == "vad.speech_start":
            self._events.put_nowait(AsrSpeechStarted(utterance))
        elif event == "vad.speech_end":
            self.speech_ended_at = arrival
        elif event == "transcript.partial":
            self._events.put_nowait(AsrPartialTranscript(utterance, str(payload.get("text", "")), language))
        elif event == "transcript.final":
            self.final_arrived_at = arrival
            self._events.put_nowait(AsrFinalTranscript(utterance, str(payload.get("text", "")), language))
        elif event == "session.end":
            with contextlib.suppress(TypeError, ValueError):
                self.billed_audio_seconds = float(payload.get("audio_duration_s"))  # type: ignore[arg-type]
            self._session_ended.set()
        elif event == "error" and payload.get("is_fatal", False):
            description = f"{payload.get('code')}: {payload.get('message')}"
            if not self._begun.done():
                self._begun.set_exception(ProviderRejectedError(f"Sarvam speech-to-text: {description}"))
            self._events.put_nowait(AsrSessionClosed(int(payload.get("status_code") or 0), description))

    async def wait_begun(self) -> None:
        try:
            await asyncio.wait_for(asyncio.shield(self._begun), _OPEN_TIMEOUT_S)
        except TimeoutError:
            raise ProviderTimeoutError("Sarvam speech-to-text did not begin the session") from None

    async def send_audio(self, chunk: bytes) -> None:
        await self._send({"event": "audio_input", "audio": base64.b64encode(chunk).decode("ascii")})

    async def speech_start(self) -> None:
        await self._send({"event": "speech_start"})

    async def speech_end(self) -> None:
        await self._send({"event": "speech_end"})

    async def flush(self) -> None:
        await self._send({"event": "flush"})

    async def update_config(self, update: AsrConfigUpdate) -> None:
        fields = {
            "language_code": update.language_code,
            "prompt": update.prompt,
            "mode": update.mode,
            "stream_type": update.stream_type,
            "endpointing": update.endpointing,
            "silence_duration_ms": update.silence_duration_ms,
        }
        await self._send({"event": "config.update", **{k: v for k, v in fields.items() if v is not None}})

    async def ping(self) -> None:
        await self._send({"event": "ping"})

    def events(self) -> AsyncIterator[AsrEvent]:
        return self._iterate()

    async def aclose(self) -> None:
        if not self._closed:
            with contextlib.suppress(ProviderError):
                await self._send({"event": "end"})
            # Give the server a moment to report the billed seconds before the socket goes.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._session_ended.wait(), 2.0)
        await super().aclose()


def _closed_error(close_code: int, reason: str) -> ProviderError:
    message = f"Sarvam closed the socket with code {close_code} ({reason})"
    if close_code == _CLOSE_RATE_LIMITED:
        return ProviderRateLimitedError(message, vendor_code=close_code)
    if close_code == _CLOSE_REJECTED:
        return ProviderRejectedError(message, vendor_code=close_code)
    return ProviderUnavailableError(message, vendor_code=close_code)


class SarvamRealtimeAsr(_Provider):
    """Streaming speech-to-text on ``saaras:v3-realtime`` or ``saaras:v4``."""

    async def open_session(self, config: AsrSessionConfig) -> SarvamAsrSession:
        if config.model not in SARVAM_REALTIME_ASR_MODELS:
            raise ProviderRejectedError(f"unknown Sarvam speech-to-text model {config.model!r}")
        if config.sample_rate_hz not in (8000, 16000):
            raise ProviderRejectedError("Sarvam speech-to-text takes 8000 or 16000 Hz only")
        query: dict[str, str | int] = {
            "language_code": config.language_code,
            "model": config.model,
            "stream_type": config.stream_type,
            "mode": config.mode,
            "endpointing": config.endpointing,
            "encoding": config.encoding,
            "sample_rate": config.sample_rate_hz,
        }
        if config.endpointing == "vad":
            query["silence_duration_ms"] = config.silence_duration_ms
        if config.prompt:
            query["prompt"] = config.prompt
        if config.keyterms:
            query["keyterms"] = json.dumps(list(config.keyterms), ensure_ascii=False)
        websocket = await self._connect(
            "speech-to-text", f"{SARVAM_ASR_URL}?{urlencode(query)}", "API-SUBSCRIPTION-KEY"
        )
        session = SarvamAsrSession(websocket)
        try:
            await session.wait_begun()
        except BaseException:
            await session.aclose()
            raise
        return session


# ---------------------------------------------------------------------------
# Text-to-speech
# ---------------------------------------------------------------------------


class SarvamTtsSession(_Socket, StreamingTtsSession):
    """One synthesis socket for one language and voice. One utterance is in flight at a time."""

    def __init__(self, websocket: aiohttp.ClientWebSocketResponse, config: TtsSessionConfig) -> None:
        super().__init__(websocket)
        self._config = config
        self._utterance = 0
        self._sequence = 0
        self._characters = 0
        self._audio_bytes = 0
        self.characters_sent = 0

    def _closed_event(self, close_code: int, reason: str) -> TtsSessionClosed:
        return TtsSessionClosed(close_code, reason)

    def _on_message(self, payload: dict[str, Any], arrival: float) -> None:
        kind = payload.get("type")
        data = payload.get("data")
        data = data if isinstance(data, dict) else {}
        if kind == "audio":
            audio = base64.b64decode(data.get("audio", ""))
            self._audio_bytes += len(audio)
            self._events.put_nowait(
                TtsAudioChunk(
                    str(self._utterance),
                    self._sequence,
                    audio,
                    self._config.sample_rate_hz,
                    self._config.codec,
                )
            )
            self._sequence += 1
        elif kind == "event" and data.get("event_type") == "final":
            audio_ms = int(self._audio_bytes / 2 / self._config.sample_rate_hz * 1000)
            self._events.put_nowait(TtsUtteranceDone(str(self._utterance), self._characters, audio_ms))
            self._utterance += 1
            self._sequence = self._characters = self._audio_bytes = 0
        elif kind == "error":
            self._events.put_nowait(
                TtsSessionClosed(int(data.get("code") or 0), str(data.get("message", "")))
            )

    async def configure(self) -> None:
        config = self._config
        data: dict[str, Any] = {
            "model": config.model,
            "language_code": config.language_code,
            "speaker": config.speaker,
            "speech_sample_rate": str(config.sample_rate_hz),
            "output_audio_codec": config.codec,
        }
        if config.model == SARVAM_TTS_V3_MODEL:
            data["target_language_code"] = config.language_code
        if config.pace != 1.0:
            data["pace"] = config.pace
        if config.pronunciation_dictionary_id:
            data["dict_id"] = config.pronunciation_dictionary_id
        await self._send({"type": "config", "data": data})

    async def send_text(self, text: str) -> None:
        if not 1 <= len(text) <= SARVAM_TTS_MAX_TEXT_CHARS:
            raise ProviderRejectedError("a text frame holds 1 to 2,500 characters")
        self._characters += len(text)
        self.characters_sent += len(text)
        await self._send({"type": "text", "data": {"text": text}})

    async def flush(self) -> None:
        await self._send({"type": "flush"})

    async def ping(self) -> None:
        await self._send({"type": "ping"})

    def events(self) -> AsyncIterator[TtsEvent]:
        return self._iterate()


class SarvamBulbulTts(_Provider):
    """Streaming text-to-speech on Sarvam Bulbul (``bulbul:v4-flash`` and ``bulbul:v3``)."""

    @property
    def failover_eligible(self) -> bool:
        return True

    @property
    def supports_word_timestamps(self) -> bool:
        return False

    async def open_session(self, config: TtsSessionConfig) -> SarvamTtsSession:
        if config.model not in SARVAM_TTS_MODELS:
            supported = ", ".join(sorted(SARVAM_TTS_MODELS))
            raise ProviderRejectedError(
                f"the Sarvam voice model must be one of {supported}, not {config.model!r}"
            )
        if config.sample_rate_hz not in SARVAM_TTS_SAMPLE_RATES:
            raise ProviderRejectedError(f"Sarvam cannot synthesize at {config.sample_rate_hz} Hz")
        if config.codec != "linear16":
            raise ProviderRejectedError("the worker plays raw linear16 audio only")
        query = urlencode({"model": config.model, "send_completion_event": "true"})
        websocket = await self._connect("text-to-speech", f"{SARVAM_TTS_URL}?{query}", "Api-Subscription-Key")
        session = SarvamTtsSession(websocket, config)
        try:
            await session.configure()
        except BaseException:
            await session.aclose()
            raise
        return session


# ---------------------------------------------------------------------------
# Text-to-speech in a cloned voice
# ---------------------------------------------------------------------------


class SarvamCloneTtsSession(SarvamTtsSession):
    """A Bulbul socket whose voice is one cloned in the account. ``speaker`` is its voice id."""

    async def configure(self) -> None:
        config = self._config
        await self._send(
            {
                "type": "config",
                "data": {
                    "voice_id": config.speaker,
                    # The cloning socket names this field differently from Bulbul's.
                    "target_language_code": config.language_code,
                    "speech_sample_rate": config.sample_rate_hz,
                    "output_audio_codec": config.codec,
                },
            }
        )


class SarvamCloneTts(_Provider):
    """Streaming text-to-speech in the account's cloned voices. India-hosted, like Bulbul."""

    @property
    def adapter_name(self) -> str:
        return "sarvam_clone"

    @property
    def failover_eligible(self) -> bool:
        return False

    @property
    def supports_word_timestamps(self) -> bool:
        return False

    async def open_session(self, config: TtsSessionConfig) -> SarvamCloneTtsSession:
        if config.model != SARVAM_CLONE_TTS_MODEL:
            raise ProviderRejectedError(
                f"the cloned-voice model is {SARVAM_CLONE_TTS_MODEL}, not {config.model!r}"
            )
        if config.codec != "linear16":
            raise ProviderRejectedError("the worker plays raw linear16 audio only")
        query = urlencode({"send_completion_event": "true"})
        websocket = await self._connect(
            "voice cloning", f"{SARVAM_CLONE_TTS_URL}?{query}", "api-subscription-key"
        )
        session = SarvamCloneTtsSession(websocket, config)
        try:
            await session.configure()
        except BaseException:
            await session.aclose()
            raise
        return session

    async def voices(self) -> list[dict[str, Any]]:
        """The cloned voices saved in the account, newest first."""
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        try:
            async with self._http.get(
                SARVAM_CLONE_VOICES_URL,
                headers={"api-subscription-key": self._api_key},
                params={"limit": "200"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status != 200:
                    raise ProviderUnavailableError(f"Sarvam voice list answered with HTTP {response.status}")
                body = await response.json()
        except (aiohttp.ClientError, TimeoutError) as error:
            raise ProviderUnavailableError(f"Sarvam voice list failed: {type(error).__name__}") from None
        listed = (body.get("data") or {}).get("voices") if isinstance(body, dict) else None
        return [
            {"id": str(voice["id"]), "name": str(voice.get("name") or voice["id"]), "note": "your clone"}
            for voice in listed or []
            if isinstance(voice, dict) and voice.get("id") and voice.get("status", "active") == "active"
        ]
