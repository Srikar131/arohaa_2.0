"""Tries each optional engine once against the real vendor. Not a pytest test: it spends money.

Run from apps/voice-orchestrator with SARVAM_API_KEY and CARTESIA_API_KEY in the environment:

    uv run python tests/probe_engines.py

It prints, for Sarvam's chat model, the time to its first text; and for each voice engine, the
number of voices offered and the time to first audio and the length of one spoken sentence.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from providers.cartesia import CartesiaSonicTts
from providers.sarvam import SARVAM_CLONE_TTS_MODEL, SarvamCloneTts
from providers.sarvam_chat import SARVAM_CHAT_MODELS, SarvamChatLlm

from arohha_contracts.providers import (
    CARTESIA_TTS_MODEL,
    LlmContent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    TtsAudioChunk,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

SENTENCE = "నమస్కారం అండి, ఒక minute కి charge 6 రూపాయలు అండి."
RATE = 24000


async def chat() -> None:
    llm = SarvamChatLlm.from_environ(os.environ)
    try:
        for model in sorted(SARVAM_CHAT_MODELS):
            request = LlmStreamRequest(
                model=model,
                contents=[LlmContent("user", "[reply in: hi-IN] आप कौन हैं?")],
                thinking_level="MINIMAL",
                max_output_tokens=120,
                system_instruction='Reply with one JSON object per line like {"say": "..."}. One short sentence.',
            )
            started = time.perf_counter()
            first: float | None = None
            text = ""
            finish = None
            async for event in llm.stream_generate_content(request):
                if isinstance(event, LlmTextDelta):
                    first = first or time.perf_counter()
                    text += event.text
                elif isinstance(event, LlmStreamFinished):
                    finish = event.finish_reason
            first_ms = round(((first or started) - started) * 1000)
            print(f"{model}: first text {first_ms} ms, finish {finish}, {len(text)} characters")
    finally:
        await llm.aclose()


async def speak(provider: Any, model: str, voice: str) -> str:
    started = time.perf_counter()
    session = await provider.open_session(
        TtsSessionConfig(
            model=model, language_code="te-IN", speaker=voice, sample_rate_hz=RATE, codec="linear16"
        )
    )
    first: float | None = None
    size = 0
    try:
        await session.send_text(SENTENCE)
        await session.flush()
        async with asyncio.timeout(25):
            async for event in session.events():
                if isinstance(event, TtsAudioChunk):
                    first = first or time.perf_counter()
                    size += len(event.audio)
                elif isinstance(event, TtsUtteranceDone):
                    break
                elif isinstance(event, TtsSessionClosed):
                    return f"closed: {event.close_code} {event.reason}"
    finally:
        await session.aclose()
    first_ms = round(((first or started) - started) * 1000)
    return f"first audio {first_ms} ms after connecting began, {size / (RATE * 2):.1f} s of audio"


async def voices() -> None:
    clone = SarvamCloneTts.from_environ(os.environ)
    try:
        cloned = await clone.voices()
        print(f"sarvam_clone: {len(cloned)} cloned voice(s)")
        if cloned:
            print("  ", await speak(clone, SARVAM_CLONE_TTS_MODEL, cloned[0]["id"]))
    finally:
        await clone.aclose()
    cartesia = CartesiaSonicTts.from_environ(os.environ)
    try:
        listed = await cartesia.voices()
        counts = {language: len(entries) for language, entries in listed.items()}
        own = sum(entry["note"] == "your clone" for entry in listed["te-IN"])
        print(f"cartesia: voices per language {counts}, {own} of them the account's clones")
        if listed["te-IN"]:
            print("  ", await speak(cartesia, CARTESIA_TTS_MODEL, listed["te-IN"][0]["id"]))
    finally:
        await cartesia.aclose()


async def main() -> None:
    await chat()
    await voices()


if __name__ == "__main__":
    asyncio.run(main())
