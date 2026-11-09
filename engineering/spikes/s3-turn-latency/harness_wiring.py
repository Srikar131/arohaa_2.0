"""Real-vendor wiring shared by the smoke test and the measurement run.

Keys come only from the env file named on the command line. Nothing in this module prints or stores a key.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any, Final

import httpx
from s3_config import CARTESIA_VERSION, CARTESIA_VOICES_URL, LanguageMode
from sarvam_asr import AsrError, AsrSession, SarvamGaAsr, SarvamRealtimeAsr
from vertex_client import (
    ConfigError,
    Redactor,
    ServiceAccountTokens,
    VertexConfig,
    load_vertex_config,
    parse_env_file,
)
from ws_transport import WsConnector

_CARTESIA_LANGUAGES: Final = ("te", "hi", "en")
_VOICE_LIST_TIMEOUT_S: Final = 20.0
#: How a rate-limited session open is recognized, in the error text from the Realtime socket.
_RATE_LIMIT_MARKER: Final = "rate_limit_exceeded"
#: Only with pacing on: retries of a rate-limited open, waiting longer each time. All of this happens before
#: any audio flows, so it is outside every timed stage. The per-turn record keeps the retry count.
_RATE_LIMIT_RETRIES: Final = 3
_RATE_LIMIT_WAIT_S: Final = 20.0


@dataclass(frozen=True)
class VendorKeys:
    sarvam: str
    cartesia: str


def load_vendor_keys(env_file: Path) -> VendorKeys:
    """Read the Sarvam and Cartesia keys from the env file. Never prints or raises with a value."""
    if not env_file.is_file():
        raise ConfigError(f"env file not found: {env_file}")
    values = parse_env_file(env_file)
    for name in ("SARVAM_API_KEY", "CARTESIA_API_KEY"):
        if not values.get(name):
            raise ConfigError(f"{name} is missing from the env file")
    return VendorKeys(sarvam=values["SARVAM_API_KEY"], cartesia=values["CARTESIA_API_KEY"])


def load_vertex(env_file: Path) -> tuple[VertexConfig, ServiceAccountTokens, Redactor]:
    """The Vertex configuration, token source and redactor, from the same env file."""
    config = load_vertex_config(env_file)
    tokens = ServiceAccountTokens(config.credentials_path)
    return config, tokens, Redactor(config.project_id, tokens.client_email)


def fetch_cartesia_voices(client: httpx.Client, api_key: str) -> dict[str, str]:
    """A public voice id per language, from the free voice list. Raises `RuntimeError` when one is missing."""
    voices: dict[str, str] = {}
    for language in _CARTESIA_LANGUAGES:
        response = client.get(
            CARTESIA_VOICES_URL,
            params={"language": language, "limit": 20},
            headers={"Authorization": f"Bearer {api_key}", "Cartesia-Version": CARTESIA_VERSION},
            timeout=_VOICE_LIST_TIMEOUT_S,
        )
        if response.status_code != 200:
            raise RuntimeError(f"Cartesia voice list HTTP {response.status_code} for {language}")
        data: list[Any] = response.json().get("data") or []
        public = [voice for voice in data if isinstance(voice, dict) and voice.get("id")]
        if not public:
            raise RuntimeError(f"Cartesia returned no voice for language {language}")
        voices[language] = str(public[0]["id"])
    return voices


def build_asr_opener(
    connector: WsConnector,
    api_key: str,
    *,
    endpoint: str,
    model: str,
    chunk_ms: int,
    stream_type: str = "fast",
    min_open_interval_s: float = 0.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    clock: Callable[[], float] = perf_counter,
) -> Callable[[LanguageMode], Awaitable[AsrSession]]:
    """A function that opens one ASR session for a turn, on the Realtime or GA socket.

    `min_open_interval_s` spaces out session opens and retries a rate-limited open, for a model with a low
    open-rate limit (`saaras:v4` refused 59 of 86 opens in the first attempt at Run C). The harness opens
    one socket per turn, which a real call would not do, so pacing the opens does not change what is measured.
    """
    if endpoint not in ("realtime", "ga"):
        raise ValueError(f"unknown ASR endpoint {endpoint!r}")
    retries_allowed = _RATE_LIMIT_RETRIES if min_open_interval_s > 0 else 0
    last_open_at: float | None = None

    def new_session(language: LanguageMode) -> SarvamRealtimeAsr | SarvamGaAsr:
        if endpoint == "realtime":
            return SarvamRealtimeAsr(
                connector,
                api_key,
                model=model,
                language_code=language.language_code,
                asr_mode=language.asr_mode,
                chunk_ms=chunk_ms,
                stream_type=stream_type,
            )
        return SarvamGaAsr(
            connector,
            api_key,
            model=model,
            language_code=language.language_code,
            asr_mode=language.asr_mode,
            chunk_ms=chunk_ms,
        )

    async def open_asr(language: LanguageMode) -> AsrSession:
        nonlocal last_open_at
        retries = 0
        while True:
            if min_open_interval_s > 0 and last_open_at is not None:
                wait = last_open_at + min_open_interval_s - clock()
                if wait > 0:
                    await sleep(wait)
            last_open_at = clock()
            session = new_session(language)
            try:
                await session.open()
            except AsrError as exc:
                if retries < retries_allowed and _RATE_LIMIT_MARKER in str(exc):
                    retries += 1
                    await sleep(_RATE_LIMIT_WAIT_S * retries)
                    continue
                raise
            session.rate_limit_retries = retries
            return session

    return open_asr
