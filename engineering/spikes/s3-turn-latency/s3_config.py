"""Settings and imports shared by the P0-S3 turn-latency spike.

Importing this module makes the sibling S2 spike (Gemini client, synthetic Fact-Graph and turn plan), the
shared `common` package (spend guard) and the orchestrator's `pipeline` package (verifier and number
normalizer) importable, so this spike reuses them instead of carrying copies.

Vendor facts below were checked against official documentation on 2026-11-08:

    * Sarvam Realtime STT: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws
    * Sarvam GA STT socket: https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/ws
    * Sarvam TTS WebSocket: https://docs.sarvam.ai/api-reference/text-to-speech/stream
    * Sarvam TTS REST: https://docs.sarvam.ai/api-reference/text-to-speech/convert
    * Sarvam voices: https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices
    * Cartesia TTS WebSocket: https://docs.cartesia.ai/api-reference/tts/websocket
    * Cartesia voices: https://docs.cartesia.ai/api-reference/voices/list
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Final

import _s3_bootstrap  # noqa: F401 (puts the S2 spike, `common` and `pipeline` on sys.path)

S3_DIR: Final = Path(__file__).resolve().parent
SPIKES_ROOT: Final = S3_DIR.parent
REPO_ROOT: Final = SPIKES_ROOT.parent.parent

# Re-exported so the rest of the spike has one import path.
from common import spend_guard  # noqa: E402, F401
from pipeline.number_normalizer import (  # noqa: E402, F401
    TOKEN_NUMBER,
    TOKEN_SYMBOL,
    TOKEN_WORD,
    find_numbers,
    normalize_word,
    tokenize,
)
from s2_config import (  # noqa: E402, F401
    INFERENCE_HOST,
    LOCATION,
    MAX_OUTPUT_TOKENS,
    SCHEMA_DIR,
    use_utf8_console,
)

RESULTS_DIR: Final = S3_DIR / "results"
#: Generated caller audio. Synthetic, re-creatable and large, so it is not committed.
AUDIO_DIR: Final = S3_DIR / "audio"

SPIKE_NAME: Final = "S3"
SPIKE_LIMIT_INR: Final = Decimal("800")

# Vendor endpoints.
SARVAM_HOST: Final = "api.sarvam.ai"
CARTESIA_HOST: Final = "api.cartesia.ai"
SARVAM_ASR_REALTIME_URL: Final = "wss://api.sarvam.ai/speech-to-text-realtime/ws"  # SC-141
SARVAM_ASR_GA_URL: Final = (
    "wss://api.sarvam.ai/speech-to-text/ws"  # Only if Realtime is not enabled (SC-141).
)
SARVAM_TTS_WS_URL: Final = "wss://api.sarvam.ai/text-to-speech/ws"
SARVAM_TTS_REST_URL: Final = "https://api.sarvam.ai/text-to-speech"
CARTESIA_TTS_WS_URL: Final = "wss://api.cartesia.ai/tts/websocket"
CARTESIA_VOICES_URL: Final = "https://api.cartesia.ai/voices"
CARTESIA_VERSION: Final = "2026-08-14"

VENDOR_HOSTS: Final = (INFERENCE_HOST, SARVAM_HOST, CARTESIA_HOST)

# Models under test (SC-141, SC-143, SC-145).
ASR_REALTIME_MODELS: Final = ("saaras:v3-realtime", "saaras:v4")
ASR_GA_MODEL: Final = "saaras:v4"
TTS_MODEL_SARVAM: Final = "bulbul:v4-flash"
TTS_MODEL_CARTESIA: Final = "sonic-3.6-2026-08-27"
LLM_MODELS: Final = ("gemini-3.5-flash-lite", "gemini-3.5-flash")

# The VAD and audio side of a turn.
SAMPLE_RATE: Final = 8000
#: Quiet audio added before each utterance, so the VAD and the ASR session settle first.
LEADING_SILENCE_MS: Final = 300
#: The most the harness keeps streaming silence after the clip ends while waiting for turn completion.
MAX_SILENCE_AFTER_CLIP_S: Final = 5.0

#: Doc 02 §1 budget figures for the telephone legs. These stages cannot be measured without real calls.
ASSUMED_TELCO_IN_MS: Final = {"p50": 35.0, "p95": 55.0}
ASSUMED_TELCO_OUT_MS: Final = {"p50": 35.0, "p95": 50.0}
#: Doc 11:12 budget. The Track A normalizer is not built yet, so this is an unmeasured budget, not a result.
UNMEASURED_NORMALIZE_BUDGET_MS: Final = 1.8

TARGET_P50_MS: Final = 655.0
TARGET_P95_MS: Final = 920.0


@dataclass(frozen=True)
class LanguageMode:
    """How one of the five language modes is configured at each vendor.

    `language_code` drives the ASR, the Sarvam TTS and the verifier. `caller_voice` renders the synthetic
    caller, and `assistant_voice` speaks the assistant's clause, so caller and assistant are different voices.
    """

    mode: str
    language_code: str
    asr_mode: str
    cartesia_language: str
    caller_voice: str
    assistant_voice: str


LANGUAGE_MODES: Final[dict[str, LanguageMode]] = {
    "te-IN": LanguageMode(
        mode="te-IN",
        language_code="te-IN",
        asr_mode="transcribe",
        cartesia_language="te",
        caller_voice="pooja_te_conversation",
        assistant_voice="kavitha_te_conversation",
    ),
    "hi-IN": LanguageMode(
        mode="hi-IN",
        language_code="hi-IN",
        asr_mode="transcribe",
        cartesia_language="hi",
        caller_voice="ritu_hi_conversation",
        assistant_voice="simran_hi_conversation",
    ),
    "en-IN": LanguageMode(
        mode="en-IN",
        language_code="en-IN",
        asr_mode="transcribe",
        cartesia_language="en",
        caller_voice="dev_en_conversational",
        assistant_voice="simran_en_conversation",
    ),
    "tenglish": LanguageMode(
        mode="tenglish",
        language_code="te-IN",
        asr_mode="codemix",
        cartesia_language="te",
        caller_voice="pooja_te_conversation",
        assistant_voice="kavitha_te_conversation",
    ),
    "hinglish": LanguageMode(
        mode="hinglish",
        language_code="hi-IN",
        asr_mode="codemix",
        cartesia_language="hi",
        caller_voice="aayan_hi_conversational",
        assistant_voice="ritu_hi_conversation",
    ),
}
