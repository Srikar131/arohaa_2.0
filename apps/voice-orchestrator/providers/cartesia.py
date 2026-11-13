"""Cartesia Sonic text-to-speech, for comparing voices in the Control Room.

Cartesia's normal endpoint does not keep text in India (its India deployment is for enterprise
accounts). The founder allowed it on 2026-11-13 for the voice lab and for test calls started
from the Control Room, so he can judge voices by ear (FR-46). It is never the voice of a phone
call and never a failover: ``failover_eligible`` is false and ``residency`` says so.

The socket protocol is the one measured in Phase 0 (engineering/spikes/s3-turn-latency): one
JSON request per sentence with a context id, answered by base64 PCM chunks and a ``done``.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final, Self

import aiohttp

from arohha_contracts.providers import (
    CARTESIA_TTS_MODEL,
    CARTESIA_TTS_SAMPLE_RATES,
    DataResidency,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    StreamingTtsSession,
    TtsAudioChunk,
    TtsEvent,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

CARTESIA_TTS_URL: Final = "wss://api.cartesia.ai/tts/websocket"
CARTESIA_VOICES_URL: Final = "https://api.cartesia.ai/voices"
CARTESIA_VERSION: Final = "2026-08-14"
API_KEY_VARIABLE: Final = "CARTESIA_API_KEY"
# Cartesia names a language by its two-letter code.
CARTESIA_LANGUAGES: Final = {"te-IN": "te", "hi-IN": "hi", "en-IN": "en"}

_MAX_MESSAGE_BYTES: Final = 16 * 1024 * 1024
_VOICE_PAGE: Final = 100


class CartesiaTtsSession(StreamingTtsSession):
    """One socket for one language and voice. One sentence is in flight at a time."""

    def __init__(self, websocket: aiohttp.ClientWebSocketResponse, config: TtsSessionConfig) -> None:
        self._websocket = websocket
        self._config = config
        self._events: asyncio.Queue[TtsEvent] = asyncio.Queue()
        self._closed = False
        self._text = ""
        self._context: str | None = None
        self._utterance = 0
        self._sequence = 0
        self._characters = 0
        self._audio_bytes = 0
        self.characters_sent = 0
        self._reader = asyncio.create_task(self._read())

    @property
    def closed(self) -> bool:
        return self._closed

    async def _read(self) -> None:
        reason = "closed by the server"
        try:
            async for message in self._websocket:
                if message.type != aiohttp.WSMsgType.TEXT:
                    continue
                try:
                    payload = json.loads(message.data)
                except ValueError:
                    continue
                if isinstance(payload, dict):
                    self._on_message(payload)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = f"read failed: {type(error).__name__}"
        self._closed = True
        self._events.put_nowait(TtsSessionClosed(self._websocket.close_code or 1006, reason))

    def _on_message(self, payload: dict[str, Any]) -> None:
        if payload.get("context_id") != self._context:
            return
        kind = payload.get("type")
        if kind == "chunk":
            audio = base64.b64decode(payload.get("data") or "")
            self._audio_bytes += len(audio)
            self._events.put_nowait(
                TtsAudioChunk(
                    str(self._utterance), self._sequence, audio, self._config.sample_rate_hz, "linear16"
                )
            )
            self._sequence += 1
        elif kind == "done":
            audio_ms = int(self._audio_bytes / 2 / self._config.sample_rate_hz * 1000)
            self._events.put_nowait(TtsUtteranceDone(str(self._utterance), self._characters, audio_ms))
            self._utterance += 1
            self._sequence = self._characters = self._audio_bytes = 0
            self._context = None
        elif kind == "error":
            # Only the vendor's own code and message: the request, which holds the text, is not echoed.
            self._events.put_nowait(
                TtsSessionClosed(
                    int(payload.get("status_code") or 0),
                    str(payload.get("title") or payload.get("error") or ""),
                )
            )

    async def send_text(self, text: str) -> None:
        if not text.strip():
            raise ProviderRejectedError("there is nothing to speak")
        self._text += text

    async def flush(self) -> None:
        if self._closed:
            raise ProviderUnavailableError("the Cartesia socket is closed")
        text, self._text = self._text, ""
        if not text.strip():
            return
        self._context = uuid.uuid4().hex
        self._characters = len(text)
        self.characters_sent += len(text)
        request = {
            "model_id": self._config.model,
            "transcript": text,
            "voice": {"mode": "id", "id": self._config.speaker},
            "language": CARTESIA_LANGUAGES[self._config.language_code],
            "context_id": self._context,
            "output_format": {
                "container": "raw",
                "encoding": "pcm_s16le",
                "sample_rate": self._config.sample_rate_hz,
            },
            "continue": False,
            "max_buffer_delay_ms": 0,
            "add_timestamps": False,
        }
        try:
            await self._websocket.send_str(json.dumps(request, ensure_ascii=False))
        except (aiohttp.ClientError, ConnectionError, RuntimeError) as error:
            raise ProviderUnavailableError(f"Cartesia send failed: {type(error).__name__}") from None

    async def ping(self) -> None:
        with contextlib.suppress(Exception):
            await self._websocket.ping()

    async def events(self) -> AsyncIterator[TtsEvent]:
        while True:
            event = await self._events.get()
            yield event
            if isinstance(event, TtsSessionClosed):
                return

    async def aclose(self) -> None:
        self._closed = True
        self._reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._reader
        with contextlib.suppress(Exception):
            await self._websocket.close()


class CartesiaSonicTts:
    """Streaming text-to-speech on Cartesia's pinned Sonic snapshot, with the account's voices."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._http: aiohttp.ClientSession | None = None
        self._voices: tuple[float, dict[str, list[dict[str, Any]]]] | None = None

    @property
    def adapter_name(self) -> str:
        return "cartesia"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.UNVERIFIED_OUTSIDE_INDIA

    @property
    def failover_eligible(self) -> bool:
        return False

    @property
    def supports_word_timestamps(self) -> bool:
        return True

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        key = environ.get(API_KEY_VARIABLE, "").strip()
        if not key:
            raise ValueError(f"{API_KEY_VARIABLE} is not set")
        return cls(key)

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        return self._http

    def _headers(self) -> dict[str, str]:
        return {"X-API-Key": self._api_key, "Cartesia-Version": CARTESIA_VERSION}

    async def open_session(self, config: TtsSessionConfig) -> CartesiaTtsSession:
        if config.model != CARTESIA_TTS_MODEL:
            raise ProviderRejectedError(
                f"the Cartesia voice model is {CARTESIA_TTS_MODEL}, not {config.model!r}"
            )
        if config.sample_rate_hz not in CARTESIA_TTS_SAMPLE_RATES:
            raise ProviderRejectedError(f"Cartesia cannot synthesize at {config.sample_rate_hz} Hz")
        if config.codec != "linear16":
            raise ProviderRejectedError("the worker plays raw linear16 audio only")
        if config.language_code not in CARTESIA_LANGUAGES:
            raise ProviderRejectedError(f"no Cartesia language is mapped for {config.language_code}")
        try:
            websocket = await self._session().ws_connect(
                CARTESIA_TTS_URL,
                headers=self._headers(),
                compress=0,
                autoping=True,
                max_msg_size=_MAX_MESSAGE_BYTES,
                timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            )
        except aiohttp.WSServerHandshakeError as error:
            raise ProviderRejectedError(
                f"Cartesia handshake failed: status {error.status}", vendor_code=error.status
            ) from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(f"Cartesia handshake failed: {type(error).__name__}") from None
        except TimeoutError:
            raise ProviderTimeoutError("Cartesia handshake timed out") from None
        return CartesiaTtsSession(websocket, config)

    async def _page(self, query: Mapping[str, str]) -> list[dict[str, Any]]:
        async with self._session().get(
            CARTESIA_VOICES_URL,
            headers=self._headers(),
            params={"limit": str(_VOICE_PAGE), **query},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            if response.status != 200:
                raise ProviderUnavailableError(f"Cartesia voice list answered with HTTP {response.status}")
            body = await response.json()
        data = body.get("data") if isinstance(body, dict) else None
        return [voice for voice in data or [] if isinstance(voice, dict) and voice.get("id")]

    async def voices(self, max_age_s: float = 300.0) -> dict[str, list[dict[str, Any]]]:
        """The voices to offer for each call language: the account's own clones first, then Cartesia's.

        A cloned voice is offered for every language, because Sonic speaks all of them in one
        voice. Cartesia's own voices are those it lists for the language.
        """
        if self._voices is not None and time.monotonic() - self._voices[0] < max_age_s:
            return self._voices[1]
        try:
            own = await self._page({"is_owner": "true"})
            listed = {
                language: await self._page({"language": code})
                for language, code in CARTESIA_LANGUAGES.items()
            }
        except (aiohttp.ClientError, TimeoutError) as error:
            raise ProviderUnavailableError(f"Cartesia voice list failed: {type(error).__name__}") from None
        result: dict[str, list[dict[str, Any]]] = {}
        own_ids = {voice["id"] for voice in own}
        for language, code in CARTESIA_LANGUAGES.items():
            entries = [
                {"id": voice["id"], "name": str(voice.get("name") or voice["id"]), "note": "your clone"}
                for voice in own
            ]
            for voice in listed[language]:
                if voice["id"] in own_ids:
                    continue
                # For English, Indian voices only: the catalogue is mostly American and British.
                if code == "en" and voice.get("country") != "IN" and voice.get("language") == "en":
                    continue
                gender = (
                    str(voice.get("gender") or "").replace("feminine", "female").replace("masculine", "male")
                )
                entries.append(
                    {"id": voice["id"], "name": str(voice.get("name") or voice["id"]), "note": gender}
                )
            result[language] = entries
        self._voices = (time.monotonic(), result)
        return result

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None
