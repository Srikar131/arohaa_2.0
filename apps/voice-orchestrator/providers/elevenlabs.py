"""ElevenLabs streaming text-to-speech over HTTP chunked PCM, with cloned and library voices."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final, Self

import aiohttp

from arohha_contracts.providers import (
    ELEVENLABS_TTS_MODELS,
    DataResidency,
    ProviderRateLimitedError,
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

ELEVENLABS_BASE_URL: Final = "https://api.elevenlabs.io/v1"
API_KEY_VARIABLE: Final = "ELEVENLABS_API_KEY"
_LANGUAGES: Final = ("te-IN", "hi-IN", "en-IN")
_SUPPORTED_SAMPLE_RATES: Final = frozenset({16000, 22050, 24000, 44100})
_STREAM_TIMEOUT_S: Final = 20.0
_CHUNK_BYTES: Final = 4096


def _clamp_elevenlabs_speed(pace: float) -> float:
    return max(0.7, min(1.2, round(float(pace), 2)))


class ElevenLabsTtsSession(StreamingTtsSession):
    """Streams raw PCM audio chunks per flushed utterance over ElevenLabs HTTP streaming."""

    def __init__(
        self,
        http: aiohttp.ClientSession,
        api_key: str,
        config: TtsSessionConfig,
    ) -> None:
        self._http = http
        self._api_key = api_key
        self._config = config
        self._events: asyncio.Queue[TtsEvent] = asyncio.Queue()
        self._closed = False
        self._text = ""
        self._utterance = 0
        self.characters_sent = 0
        self._stream_task: asyncio.Task[None] | None = None

    @property
    def closed(self) -> bool:
        return self._closed

    async def send_text(self, text: str) -> None:
        if not text.strip():
            raise ProviderRejectedError("there is nothing to speak")
        self._text += text

    async def flush(self) -> None:
        if self._closed:
            raise ProviderUnavailableError("the ElevenLabs session is closed")
        text, self._text = self._text.strip(), ""
        if not text:
            return
        self.characters_sent += len(text)
        if self._stream_task is not None and not self._stream_task.done():
            await self._stream_task
        self._stream_task = asyncio.create_task(self._stream_utterance(text))

    async def _stream_utterance(self, text: str) -> None:
        utterance_id = str(self._utterance)
        self._utterance += 1
        sequence = 0
        audio_bytes = 0
        url = f"{ELEVENLABS_BASE_URL}/text-to-speech/{self._config.speaker}/stream"
        params = {"output_format": f"pcm_{self._config.sample_rate_hz}"}
        payload = {
            "text": text,
            "model_id": self._config.model,
            "voice_settings": {
                "stability": 0.45,
                "similarity_boost": 0.78,
                "speed": _clamp_elevenlabs_speed(self._config.pace),
            },
        }
        headers = {
            "xi-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        try:
            async with self._http.post(
                url,
                params=params,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=_STREAM_TIMEOUT_S, sock_connect=5.0),
            ) as response:
                if response.status == 429:
                    self._closed = True
                    self._events.put_nowait(TtsSessionClosed(429, "ElevenLabs rate limited"))
                    return
                if 400 <= response.status < 500:
                    detail = (await response.text())[:240]
                    self._closed = True
                    self._events.put_nowait(
                        TtsSessionClosed(response.status, detail or f"HTTP {response.status}")
                    )
                    return
                if response.status >= 500:
                    self._closed = True
                    self._events.put_nowait(
                        TtsSessionClosed(response.status, f"ElevenLabs HTTP {response.status}")
                    )
                    return
                leftover = b""
                async for chunk in response.content.iter_chunked(_CHUNK_BYTES):
                    if self._closed:
                        return
                    data = leftover + chunk
                    usable = len(data) - len(data) % 2
                    leftover = data[usable:]
                    if usable:
                        pcm = data[:usable]
                        audio_bytes += len(pcm)
                        self._events.put_nowait(
                            TtsAudioChunk(
                                utterance_id,
                                sequence,
                                pcm,
                                self._config.sample_rate_hz,
                                "linear16",
                            )
                        )
                        sequence += 1
                audio_ms = int(audio_bytes / 2 / self._config.sample_rate_hz * 1000)
                self._events.put_nowait(TtsUtteranceDone(utterance_id, len(text), audio_ms))
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            self._closed = True
            self._events.put_nowait(TtsSessionClosed(408, "ElevenLabs stream timed out"))
        except aiohttp.ClientError as error:
            self._closed = True
            self._events.put_nowait(
                TtsSessionClosed(502, f"ElevenLabs connection failed: {type(error).__name__}")
            )

    async def ping(self) -> None:
        return None

    async def events(self) -> AsyncIterator[TtsEvent]:
        while True:
            event = await self._events.get()
            yield event
            if isinstance(event, TtsSessionClosed):
                return

    async def aclose(self) -> None:
        self._closed = True
        if self._stream_task is not None and not self._stream_task.done():
            self._stream_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._stream_task


class ElevenLabsTts:
    """Streaming text-to-speech on ElevenLabs Flash/Multilingual models with account clones."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._http: aiohttp.ClientSession | None = None
        self._voices: tuple[float, dict[str, list[dict[str, Any]]]] | None = None

    @property
    def adapter_name(self) -> str:
        return "elevenlabs"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.UNVERIFIED_OUTSIDE_INDIA

    @property
    def failover_eligible(self) -> bool:
        return False

    @property
    def supports_word_timestamps(self) -> bool:
        return False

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

    async def open_session(self, config: TtsSessionConfig) -> ElevenLabsTtsSession:
        if config.model not in ELEVENLABS_TTS_MODELS:
            supported = ", ".join(sorted(ELEVENLABS_TTS_MODELS))
            raise ProviderRejectedError(
                f"the ElevenLabs voice model must be one of {supported}, not {config.model!r}"
            )
        if config.sample_rate_hz not in _SUPPORTED_SAMPLE_RATES:
            raise ProviderRejectedError(f"ElevenLabs cannot synthesize at {config.sample_rate_hz} Hz")
        if config.codec != "linear16":
            raise ProviderRejectedError("the worker plays raw linear16 audio only")
        if not config.speaker.strip():
            raise ProviderRejectedError("ElevenLabs requires a voice id")
        return ElevenLabsTtsSession(self._session(), self._api_key, config)

    async def voices(self, max_age_s: float = 300.0) -> dict[str, list[dict[str, Any]]]:
        """List account cloned voices first, then library voices, uniformly across languages."""
        if self._voices is not None and time.monotonic() - self._voices[0] < max_age_s:
            return self._voices[1]
        try:
            async with self._session().get(
                f"{ELEVENLABS_BASE_URL}/voices",
                headers={"xi-api-key": self._api_key},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status == 429:
                    raise ProviderRateLimitedError("ElevenLabs voice list rate limited", vendor_code=429)
                if 400 <= response.status < 500:
                    raise ProviderRejectedError(
                        f"ElevenLabs voice list answered with HTTP {response.status}",
                        vendor_code=response.status,
                    )
                if response.status != 200:
                    raise ProviderUnavailableError(
                        f"ElevenLabs voice list answered with HTTP {response.status}",
                        vendor_code=response.status,
                    )
                body = await response.json()
        except TimeoutError:
            raise ProviderTimeoutError("ElevenLabs voice list timed out") from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(
                f"ElevenLabs voice list failed: {type(error).__name__}"
            ) from None

        raw_voices = body.get("voices") if isinstance(body, dict) else None
        clone_cats = {"cloned", "generated", "professional"}
        clones: list[dict[str, Any]] = []
        library: list[dict[str, Any]] = []
        for voice in raw_voices or []:
            if not isinstance(voice, dict) or not voice.get("voice_id"):
                continue
            category = str(voice.get("category") or "").strip().lower()
            entry = {
                "id": str(voice["voice_id"]),
                "name": str(voice.get("name") or voice["voice_id"]),
                "note": "your clone" if category in clone_cats else (category or "elevenlabs"),
            }
            if category in clone_cats:
                clones.append(entry)
            else:
                library.append(entry)

        combined = [*clones, *library]
        result = {lang: list(combined) for lang in _LANGUAGES}
        self._voices = (time.monotonic(), result)
        return result

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None
