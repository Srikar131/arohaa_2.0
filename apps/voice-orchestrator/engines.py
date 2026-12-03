"""The engines a call can run on, beyond the ones the server starts with.

The worker starts with one model vendor and one voice vendor, chosen by its settings and
checked by the provider gate. The Control Room can pick others for a test call or a lab
request: Sarvam's own chat model, a voice cloned in the Sarvam account, or Cartesia. Each is
built the first time it is asked for, through the same gate, and only if its key is set on
the server.

Cartesia does not keep text in India. It is offered because the founder allowed it for the
voice lab and for test calls from the Control Room (FR-46), and it is marked as such so the
console can say so. A phone call never reaches this module: it uses the server's defaults.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from providers.sarvam import SARVAM_CLONE_TTS_MODEL
from providers.sarvam_chat import SARVAM_CHAT_MODELS
from providers.sarvam_voices import SARVAM_V3_VOICES, SARVAM_VOICES

from arohha_contracts.provider_gate import ProviderGateError, ResolvedProviders, resolve_named_adapter
from arohha_contracts.providers import (
    CARTESIA_TTS_MODEL,
    ELEVENLABS_TTS_MODEL,
    GEMINI_LIVE_MODELS,
    GEMINI_LIVE_VOICES,
    SARVAM_TTS_MODEL,
    SARVAM_TTS_V3_MODEL,
    VERTEX_INDIA_MODELS,
    LlmStreamingProvider,
    ProviderError,
    ProviderPort,
    StreamingTtsProvider,
)

logger = logging.getLogger("engines")


@dataclass(frozen=True)
class TtsEngine:
    label: str
    model: str
    # False when the vendor's endpoint does not keep the text in India.
    india: bool
    # The catalog adapter to build, or None for the one the server started with.
    adapter: str | None


TTS_ENGINES: Final[Mapping[str, TtsEngine]] = {
    "sarvam": TtsEngine("Sarvam Bulbul v4 Flash", SARVAM_TTS_MODEL, True, None),
    "sarvam_v3": TtsEngine("Sarvam Bulbul v3 (Multilingual)", SARVAM_TTS_V3_MODEL, True, None),
    "sarvam_clone": TtsEngine("Sarvam, your cloned voices", SARVAM_CLONE_TTS_MODEL, True, "sarvam_clone"),
    "cartesia": TtsEngine("Cartesia Sonic", CARTESIA_TTS_MODEL, False, "cartesia"),
    "elevenlabs": TtsEngine("ElevenLabs (Clones & Multilingual)", ELEVENLABS_TTS_MODEL, False, "elevenlabs"),
}
LLM_MODELS: Final = frozenset(VERTEX_INDIA_MODELS | SARVAM_CHAT_MODELS)


class EngineUnavailableError(RuntimeError):
    """The engine asked for cannot be used on this server, with the reason in plain words."""


class Engines:
    def __init__(self, providers: ResolvedProviders) -> None:
        self._providers = providers
        self._built: dict[tuple[ProviderPort, str], Any] = {}

    def _named(self, port: ProviderPort, name: str) -> Any:
        key = (port, name)
        if key not in self._built:
            try:
                self._built[key] = resolve_named_adapter(port, name)
            except ProviderGateError as error:
                # The gate's message names the missing setting and never its value.
                reason = str(error).rsplit("(", 1)[-1].rstrip(")") if "(" in str(error) else str(error)
                raise EngineUnavailableError(f"{name} is not set up on this server: {reason}") from None
        return self._built[key]

    def llm(self, model: str) -> LlmStreamingProvider:
        if model in SARVAM_CHAT_MODELS:
            provider: LlmStreamingProvider = self._named(ProviderPort.LLM_STREAMING, "sarvam_chat")
            return provider
        if model in VERTEX_INDIA_MODELS:
            return self._providers.llm_streaming
        raise EngineUnavailableError(f"{model!r} is not a model this server can call")

    def tts(self, engine: str) -> StreamingTtsProvider:
        spec = TTS_ENGINES.get(engine)
        if spec is None:
            raise EngineUnavailableError(f"{engine!r} is not a voice engine this server knows")
        if spec.adapter is None:
            return self._providers.streaming_tts
        provider: StreamingTtsProvider = self._named(ProviderPort.STREAMING_TTS, spec.adapter)
        return provider

    async def _voices(self, engine: str) -> dict[str, list[dict[str, Any]]]:
        if engine == "sarvam":
            return {
                language: [{"id": name, "name": name, "note": ""} for name in names]
                for language, names in SARVAM_VOICES.items()
            }
        if engine == "sarvam_v3":
            v3_entries = [
                {"id": voice["id"], "name": voice["name"], "note": voice["note"]}
                for voice in SARVAM_V3_VOICES
            ]
            return {language: list(v3_entries) for language in SARVAM_VOICES}
        provider: Any = self.tts(engine)
        if engine == "sarvam_clone":
            # A cloned voice speaks every language, so each one is offered for all three.
            clones = await provider.voices()
            return dict.fromkeys(SARVAM_VOICES, clones)
        voices: dict[str, list[dict[str, Any]]] = await provider.voices()
        return voices

    async def catalogue(self) -> dict[str, Any]:
        """Every engine, whether it can be used here, and the voices it offers per language."""
        tts: list[dict[str, Any]] = []
        for name, spec in TTS_ENGINES.items():
            entry: dict[str, Any] = {
                "id": name,
                "label": spec.label,
                "model": spec.model,
                "india": spec.india,
                "available": True,
                "reason": None,
                "voices": {},
            }
            try:
                entry["voices"] = await self._voices(name)
                if not any(entry["voices"].values()):
                    entry["available"] = False
                    entry["reason"] = "No voice has been cloned in this account yet."
            except (EngineUnavailableError, ProviderError) as error:
                entry["available"] = False
                entry["reason"] = str(error)
            tts.append(entry)
        models: list[dict[str, Any]] = []
        for model in sorted(LLM_MODELS):
            sarvam = model in SARVAM_CHAT_MODELS
            available, reason = True, None
            try:
                self.llm(model)
            except EngineUnavailableError as error:
                available, reason = False, str(error)
            models.append(
                {
                    "id": model,
                    "vendor": "Sarvam" if sarvam else "Google Vertex AI, Mumbai",
                    "india": True,
                    "available": available,
                    "reason": reason,
                }
            )
        gemini_live_ready = bool(
            os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
            and os.environ.get("GOOGLE_VERTEX_PROJECT_ID", "").strip()
        )
        return {
            "tts_engines": tts,
            "llm": models,
            "gemini_live": {
                "available": gemini_live_ready,
                "models": sorted(GEMINI_LIVE_MODELS),
                "voices": list(GEMINI_LIVE_VOICES),
                "india": True,
            },
        }

    async def aclose(self) -> None:
        for adapter in self._built.values():
            try:
                await adapter.aclose()
            except Exception:
                logger.exception("an engine did not close cleanly")
        self._built.clear()
