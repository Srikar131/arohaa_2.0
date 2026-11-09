"""Real-vendor wiring shared by the smoke test and the measurement run.

Keys come only from the env file named on the command line. Nothing in this module prints or stores a key.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import httpx
from s3_config import CARTESIA_VERSION, CARTESIA_VOICES_URL, LanguageMode
from sarvam_asr import AsrSession, SarvamGaAsr, SarvamRealtimeAsr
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
) -> Callable[[LanguageMode], Awaitable[AsrSession]]:
    """A function that opens one ASR session for a turn, on the Realtime or GA socket."""

    async def open_asr(language: LanguageMode) -> AsrSession:
        session: SarvamRealtimeAsr | SarvamGaAsr
        if endpoint == "realtime":
            session = SarvamRealtimeAsr(
                connector,
                api_key,
                model=model,
                language_code=language.language_code,
                asr_mode=language.asr_mode,
                chunk_ms=chunk_ms,
                stream_type=stream_type,
            )
        elif endpoint == "ga":
            session = SarvamGaAsr(
                connector,
                api_key,
                model=model,
                language_code=language.language_code,
                asr_mode=language.asr_mode,
                chunk_ms=chunk_ms,
            )
        else:
            raise ValueError(f"unknown ASR endpoint {endpoint!r}")
        await session.open()
        return session

    return open_asr
