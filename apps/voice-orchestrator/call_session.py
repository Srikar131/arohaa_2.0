"""One call: the worker joins a LiveKit room, listens to the caller and speaks checked answers.

Audio path: caller microphone, Sarvam speech-to-text (which also decides when the caller has
finished), the turn logic in ``voice_loop``, Sarvam text-to-speech, the room. Everything is
streamed: a sentence goes to the voice as soon as it has been checked, while the model is still
writing the next one.

Each call writes a row (``call_log``) and a two-channel recording (``call_recorder``), which the
Control Room reads. The models, the voices and the listening language are chosen per call
(``EngineOptions``), so they can be compared from the Control Room without a restart.

The caller can interrupt (``EngineOptions.barge_in``). The worker keeps listening while it
speaks. When Sarvam reports that the caller has started speaking, the agent's voice is held as
soon as it is clearly speech (``_BARGE_IN_CONFIRM_MS`` of it, or a partial transcript of real
words), so a cough, a click or an echo does not stop it mid-sentence. If what the caller said is
only an acknowledgement ("hmm", "okay") while the agent is still talking, the agent carries on;
anything else ends the agent's answer and becomes the next turn. The greeting is never
interrupted, because it tells the caller they are speaking to an AI.

An answer is spoken sentence after sentence without gaps (``_AnswerSpeech``): the next sentence
is synthesized while the one before it plays.

The call has one language at a time (``_call_language``): it changes when the caller's words
come back in another script or in a full English sentence, never on a short word, and a whole
answer is spoken in that language's voice.

Not built yet:

* Turn ends come from Sarvam's own silence window, not the Indic rules of FR-21.
* A speech vendor failure ends the call. Forwarding to a person needs the phone leg.

Consent and money. The opening line tells the caller they are speaking to an AI; once it has been
played, a consent row is written (``consent_record``). The call is metered in 30-second pulses
(``call_billing``): the first is reserved before the opening line, and a call the balance cannot
cover is not taken at all. When a later pulse cannot be reserved, the agent says one closing
sentence and the call ends as ``ENDED_LOW_BALANCE``.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import os
import re
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Final

from agents.memory import CustomerMemoryStore
from agents.post_call import PostCallProcessor, extract_post_call_intelligence_llm
from agents.tools import ToolExecutor
from call_billing import LOW_BALANCE_CLOSE_SECONDS, BillingUnavailableError, CallMeter
from call_cogs import CallCogsWriter, CallUsageMetrics, calculate_call_cogs
from call_log import CallLog, mask_numbers
from call_recorder import CallRecorder
from consent_record import ConsentRecorder, purpose_for
from engines import LLM_MODELS, TTS_ENGINES
from livekit import rtc
from pipeline.ambient_mixer import (
    AMBIENT_PRESETS,
    AMBIENT_VOLUME_DEFAULT,
    AMBIENT_VOLUME_MAX,
    AMBIENT_VOLUME_MIN,
    AmbientAudioMixer,
    clamp_ambient_volume,
    mix_pcm16,
    normalize_ambient_preset,
)
from pipeline.answer_templates import LANGUAGES
from pipeline.asr_normalizer import AsrNormalizer, build_asr_biasing, clarification_prompt
from pipeline.audio_frontend import AudioFrontend
from pipeline.caller_emotion import detect_caller_emotion
from pipeline.prosody_normalizer import ProsodyNormalizer, micro_filler
from pipeline.turn_detector import IndicTurnDetector, VoicemailDetector
from providers.gemini_live import (
    GeminiLiveAudioChunk,
    GeminiLiveClient,
    GeminiLiveClosed,
    GeminiLiveConfig,
    GeminiLiveInputTranscript,
    GeminiLiveInterrupted,
    GeminiLiveOutputTranscript,
    GeminiLiveToolCall,
    GeminiLiveTurnComplete,
    GeminiLiveUsage,
    tool_declarations_to_gemini,
)
from voice_loop import OUTBOUND_ROLES, TenantFacts, TurnTrace, VoiceLoop

from arohha_contracts.providers import (
    GEMINI_LIVE_DEFAULT_MODEL,
    GEMINI_LIVE_MODELS,
    GEMINI_LIVE_VOICES,
    SARVAM_REALTIME_ASR_MODELS,
    AsrConfigUpdate,
    AsrFinalTranscript,
    AsrPartialTranscript,
    AsrSessionClosed,
    AsrSessionConfig,
    AsrSpeechStarted,
    LlmFunctionCall,
    LlmStreamingProvider,
    ProviderError,
    ProviderRejectedError,
    ProviderUnavailableError,
    StreamingAsrProvider,
    StreamingAsrSession,
    StreamingTtsProvider,
    StreamingTtsSession,
    TtsAudioChunk,
    TtsSessionClosed,
    TtsSessionConfig,
    TtsUtteranceDone,
)

logger = logging.getLogger("call")

AGENT_IDENTITY: Final = "arohha-agent"
ASR_MODEL: Final = "saaras:v3-realtime"
ASR_SAMPLE_RATE: Final = 16000
TTS_SAMPLE_RATE: Final = 24000
# One voice per language, the ones the Phase 0 measurements used (engineering/measurements.md).
VOICES: Final = {
    "te-IN": "kavitha_te_conversation",
    "hi-IN": "simran_hi_conversation",
    "en-IN": "simran_en_conversation",
}
# The server's own India-hosted voices of each gender. A call carries on in these when the
# vendor refuses the agent's chosen voice, such as a clone whose sample it no longer accepts.
FALLBACK_VOICES: Final[Mapping[str, Mapping[str, str]]] = {
    "female": VOICES,
    "male": {
        "te-IN": "tarun_te_narration",
        "hi-IN": "aditya_hi_sales",
        "en-IN": "dev_en_conversational",
    },
}
_FRAME_MS: Final = 20
_TTS_FRAME_BYTES: Final = TTS_SAMPLE_RATE * 2 * _FRAME_MS // 1000
_CALLER_WAIT_S: Final = 60.0
_TTS_FIRST_AUDIO_TIMEOUT_S: Final = 10.0
_TTS_PING_S: Final = 25.0
_ASR_REOPEN_LIMIT: Final = 3
# A microphone frame louder than this counts as the caller speaking, for timing only.
_LOUD_PEAK: Final = 1200
# After the agent's last audio has played, wait this long before listening again, so the tail
# of its own voice coming back through the caller's speaker is not heard as a new turn.
_LISTEN_AGAIN_DELAY_S: Final = 0.25
# How much agent audio may sit in the room's queue. Small, so that holding the voice takes
# effect at once and little is lost when it carries on.
_PLAYOUT_QUEUE_MS: Final = 300
# A held voice carries on by itself when the caller has been quiet this long and no words have
# arrived, so a cough or a noise never leaves the call silent.
_HOLD_QUIET_S: Final = 1.5
_HOLD_MINIMUM_S: Final = 2.5
# The caller's voice over the agent's holds the agent only once it is clearly speech: this much
# of it within the window after Sarvam heard it start. Shorter sounds never pause the agent.
_BARGE_IN_CONFIRM_MS: Final = 400
_BARGE_IN_WINDOW_S: Final = 1.5
# English letters only: this many words or more are an English sentence, fewer say nothing
# about the language ("oh", "okay", "dham ka matlab").
_ENGLISH_SENTENCE_WORDS: Final = 4
# Telugu and Hindi words as people type them in English letters. Two of these in a sentence
# mean the caller is speaking that language even if ASR output used Latin script.
_ROMANIZED_HI_WORDS: Final = frozenset(
    [
        "ka",
        "ki",
        "ke",
        "ko",
        "hai",
        "hain",
        "kya",
        "nahi",
        "nahin",
        "matlab",
        "kitna",
        "kitne",
        "mein",
        "aap",
        "aapka",
        "mera",
        "mujhe",
        "kaise",
        "kyun",
        "haan",
        "accha",
        "theek",
        "bolo",
        "batao",
        "bataiye",
        "chahiye",
        "namaste",
        "aaj",
        "kal",
        "abhi",
        "kahan",
        "hum",
        "khula",
        "milega",
        "kijiye",
        "bata",
        "bataye",
        "karna",
        "milegi",
        "kab",
        "kyu",
        "hamara",
        "tumhara",
        "kaisa",
        "kaisi",
        "kitni",
        "jarur",
        "zaroor",
    ]
)
_ROMANIZED_TE_WORDS: Final = frozenset(
    [
        "enti",
        "emi",
        "entha",
        "undi",
        "unda",
        "ledu",
        "kada",
        "ela",
        "cheppandi",
        "kavali",
        "andi",
        "meeru",
        "memu",
        "naaku",
        "avunu",
        "sare",
        "namaskaram",
        "eroju",
        "repu",
        "ippudu",
        "ekkada",
        "untundi",
        "istaru",
        "chestara",
        "matladacha",
        "miru",
        "cheppu",
        "ivvandi",
        "chesara",
        "vastundi",
        "kavala",
        "unnara",
        "matladandi",
        "telusukovali",
        "cheyandi",
        "cheppagalara",
    ]
)
_ROMANIZED_WORDS: Final = _ROMANIZED_HI_WORDS | _ROMANIZED_TE_WORDS
# Sounds a listener makes without wanting the floor.
_ACKNOWLEDGEMENTS: Final = frozenset(
    [
        "hmm",
        "hm",
        "mm",
        "mhm",
        "uh",
        "um",
        "oh",
        "ok",
        "okay",
        "k",
        "yes",
        "yeah",
        "ya",
        "right",
        "haan",
        "han",
        "ha",
        "ji",
        "accha",
        "acha",
        "achha",
        "theek",
        "sare",
        "avunu",
        "హ్మ్",
        "హా",
        "ఆ",
        "ఓకే",
        "అవును",
        "సరే",
        "ఔను",
        "ఓహ్",
        "हाँ",
        "हां",
        "हूँ",
        "जी",
        "अच्छा",
        "ठीक",
        "ओके",
        "ओह",
    ]
)


ASR_LANGUAGES: Final = ("auto", *LANGUAGES)

EMOTION_STYLES: Final[dict[str, tuple[str, str]]] = {
    "WARM_FRIENDLY": (
        "Warm & Friendly",
        "Keep a warm, approachable, everyday Indian phone conversation tone.",
    ),
    "ENERGETIC_SALES": (
        "Energetic Sales",
        "Sound upbeat, confident, proactive, and engaging without sounding pushy.",
    ),
    "CALM_PROFESSIONAL": (
        "Calm & Professional",
        "Keep a composed, crisp, polite, and reassuring professional tone.",
    ),
    "EMPATHETIC_SUPPORT": (
        "Empathetic Support",
        "Sound patient, gentle, attentive, and focused on reassuring clarity.",
    ),
}
PACE_MIN: Final = 0.75
PACE_MAX: Final = 1.35


@dataclass(frozen=True)
class EngineOptions:
    """The vendors' settings for one call. The defaults are what a phone call uses."""

    llm_model: str
    # Which voice vendor speaks: the server's own unless the Control Room picks another.
    tts_engine: str = "sarvam"
    asr_model: str = ASR_MODEL
    # ``auto`` lets Sarvam detect the language. A fixed code tells it what to expect.
    asr_language: str = "auto"
    # With ``auto``: detect the language afresh after every caller sentence.
    redetect_language: bool = True
    silence_ms: int = 500
    # Move the silence window while the caller speaks: shorter after a finished question, longer
    # after a word that shows they are mid-thought. Off, the window stays at ``silence_ms``.
    adaptive_turns: bool = False
    # Let the caller interrupt the agent while it is speaking.
    barge_in: bool = True
    pace: float = 1.0
    emotion: str = "WARM_FRIENDLY"
    voices: Mapping[str, str] = field(default_factory=lambda: dict(VOICES))
    ambient_sound: str = "NONE"
    ambient_volume: float = AMBIENT_VOLUME_DEFAULT
    unified_voice: bool = False
    call_mode: str = "PIPELINE"
    gemini_live_model: str = GEMINI_LIVE_DEFAULT_MODEL
    gemini_live_voice: str = "Aoede"

    def __post_init__(self) -> None:
        if self.llm_model not in LLM_MODELS:
            raise ValueError(f"the model must be one of {', '.join(sorted(LLM_MODELS))}")
        if self.tts_engine not in TTS_ENGINES:
            raise ValueError(f"the voice engine must be one of {', '.join(TTS_ENGINES)}")
        if self.asr_model not in SARVAM_REALTIME_ASR_MODELS:
            raise ValueError(f"speech-to-text must be one of {', '.join(sorted(SARVAM_REALTIME_ASR_MODELS))}")
        if self.asr_language not in ASR_LANGUAGES:
            raise ValueError(f"the listening language must be one of {', '.join(ASR_LANGUAGES)}")
        if not 200 <= self.silence_ms <= 2000:
            raise ValueError("the silence window must be between 200 and 2000 ms")
        if not PACE_MIN <= float(self.pace) <= PACE_MAX:
            raise ValueError(f"the speaking pace must be between {PACE_MIN} and {PACE_MAX}")
        if self.emotion not in EMOTION_STYLES:
            raise ValueError(f"the voice emotion must be one of {', '.join(EMOTION_STYLES)}")
        if set(self.voices) != set(VOICES) or not all(
            isinstance(voice, str) and voice.strip() for voice in self.voices.values()
        ):
            raise ValueError(f"a voice is needed for each of {', '.join(VOICES)}")
        if self.ambient_sound not in AMBIENT_PRESETS:
            raise ValueError(f"ambient_sound must be one of {', '.join(AMBIENT_PRESETS)}")
        if not AMBIENT_VOLUME_MIN <= float(self.ambient_volume) <= AMBIENT_VOLUME_MAX:
            raise ValueError(
                f"ambient_volume must be between {AMBIENT_VOLUME_MIN} and {AMBIENT_VOLUME_MAX}"
            )
        if self.call_mode not in {"PIPELINE", "GEMINI_LIVE"}:
            raise ValueError("call_mode must be PIPELINE or GEMINI_LIVE")
        if self.gemini_live_model not in GEMINI_LIVE_MODELS:
            raise ValueError(f"gemini_live_model must be one of {', '.join(sorted(GEMINI_LIVE_MODELS))}")
        if self.gemini_live_voice not in GEMINI_LIVE_VOICES:
            raise ValueError(f"gemini_live_voice must be one of {', '.join(GEMINI_LIVE_VOICES)}")

    def as_json(self) -> dict[str, Any]:
        return {
            "llm_model": self.llm_model,
            "asr_model": self.asr_model,
            "asr_language": self.asr_language,
            "redetect_language": self.redetect_language,
            "silence_ms": self.silence_ms,
            "adaptive_turns": self.adaptive_turns,
            "barge_in": self.barge_in,
            "pace": float(self._round_pace()),
            "emotion": self.emotion,
            "tts_engine": self.tts_engine,
            "tts_model": TTS_ENGINES[self.tts_engine].model,
            "voices": dict(self.voices),
            "ambient_sound": self.ambient_sound,
            "ambient_volume": clamp_ambient_volume(self.ambient_volume),
            "unified_voice": bool(self.unified_voice),
            "call_mode": self.call_mode,
            "gemini_live_model": self.gemini_live_model,
            "gemini_live_voice": self.gemini_live_voice,
        }

    def _round_pace(self) -> float:
        return round(float(self.pace), 2)


@dataclass(frozen=True)
class CallSettings:
    livekit_url: str
    token: str
    room_name: str
    engine: EngineOptions
    max_seconds: float
    # WEBRTC_SIM for a call from the Control Room. The phone leg passes INBOUND and its number.
    direction: str = "WEBRTC_SIM"
    route: str = "WEBRTC"
    line: str = "webrtc"
    # The declaration an outbound AI call is placed under. The database refuses one without it.
    a2p_declaration_ref: str | None = None
    # What the caller's data is processed for, in the consent row. Unset: decided by the direction.
    consent_purpose: str | None = None
    # Key into vendor_rate_cards.telco_rates_subpaise (e.g. PLIVO_INBOUND, TATA_TELE_OUTBOUND, WEBRTC).
    telco_route_key: str = "WEBRTC"


@dataclass
class _Heard:
    text: str
    language: str
    speech_ended_at: float | None
    final_at: float
    last_loud_at: float | None
    unclear: bool = False
    # For the call review: the words as speech-to-text gave them, before any repair, and the
    # language it reported. ``language`` above is the one the call then answered in.
    raw: str = ""
    asr_language: str | None = None


def _script_language(text: str) -> str | None:
    """Telugu or Hindi when the text has letters of that script, else None."""
    telugu = sum("ఀ" <= character <= "౿" for character in text)
    hindi = sum("ऀ" <= character <= "ॿ" for character in text)
    if telugu or hindi:
        return "te-IN" if telugu >= hindi else "hi-IN"
    return None


def _words(text: str) -> list[str]:
    return [word for word in (part.strip(".,!?;:\"'()।").lower() for part in text.split()) if word]


_NEGATED_LANG_WORDS = frozenset(
    {"no", "not", "never", "dont", "don't", "cannot", "cant", "can't", "nahi", "radhu", "ledu", "mat"}
)


def _has_positive_lang_request(
    lowered: str,
    lang_word: str,
    phrases: Sequence[str],
    action_words: set[str],
) -> bool:
    for clause in re.split(r"[.!?\n,;]+", lowered):
        clause = clause.strip()
        if not clause:
            continue
        clause_word_set = set(_words(clause))
        if lang_word not in clause_word_set:
            continue
        if clause_word_set & _NEGATED_LANG_WORDS:
            continue
        if any(phrase in clause for phrase in phrases) or bool(clause_word_set & action_words):
            return True
    return False


def _call_language(
    text: str,
    current: str,
    *,
    sarvam_language: str | None = None,
    allowed_languages: Sequence[str] | None = None,
) -> str:
    """The language of the call after the caller said ``text``.

    When ``allowed_languages`` holds a single language (strict mode), the call never switches
    away from it. Otherwise, native Telugu or Devanagari script decides immediately, Romanized
    Telugu/Hindi switches or stays in that language, and Sarvam's detected ``sarvam_language``
    breaks ties on short phrases before falling back to English only on a clear English sentence.
    """
    allowed = tuple(lang for lang in (allowed_languages or LANGUAGES) if lang in LANGUAGES) or LANGUAGES
    if len(allowed) == 1:
        return allowed[0]
    safe_current = current if current in allowed else allowed[0]
    lowered = text.lower()
    words = _words(text)
    word_set = set(words)
    if "te-IN" in allowed and _has_positive_lang_request(
        lowered,
        "telugu",
        ("speak in telugu", "talk in telugu", "telugu lo", "telugu please", "speak telugu"),
        {"speak", "talk", "matladandi", "matladu", "cheppandi", "bolo"},
    ):
        return "te-IN"
    if "hi-IN" in allowed and _has_positive_lang_request(
        lowered,
        "hindi",
        ("speak in hindi", "talk in hindi", "hindi mein", "hindi lo", "hindi please", "speak hindi"),
        {"speak", "talk", "bolo", "baat", "batao", "bataiye", "matladandi"},
    ):
        return "hi-IN"
    if "en-IN" in allowed and (
        any(
            phrase in lowered
            for phrase in (
                "speak in english",
                "talk in english",
                "in english",
                "english please",
                "english lo",
                "english mein",
            )
        )
        or ("english" in word_set and bool(word_set & {"speak", "talk", "please", "matladandi", "bolo"}))
    ):
        return "en-IN"
    script = _script_language(text)
    if script is not None and script in allowed:
        return script
    te_hits = sum(word in _ROMANIZED_TE_WORDS for word in words)
    hi_hits = sum(word in _ROMANIZED_HI_WORDS for word in words)
    if te_hits >= 2 and te_hits > hi_hits and "te-IN" in allowed:
        return "te-IN"
    if hi_hits >= 2 and hi_hits > te_hits and "hi-IN" in allowed:
        return "hi-IN"
    if (te_hits + hi_hits) >= 2 and safe_current in ("te-IN", "hi-IN"):
        return safe_current
    if (
        sarvam_language in ("te-IN", "hi-IN")
        and sarvam_language in allowed
        and (
            len(words) < _ENGLISH_SENTENCE_WORDS
            or (safe_current == "en-IN" and (te_hits >= 1 or hi_hits >= 1))
        )
    ):
        return sarvam_language
    if safe_current == "en-IN":
        return safe_current
    if (
        "en-IN" in allowed
        and len(words) >= _ENGLISH_SENTENCE_WORDS
        and (te_hits + hi_hits) < 2
        and sarvam_language not in ("te-IN", "hi-IN")
    ):
        return "en-IN"
    return safe_current


def _voice_language(text: str, turn_language: str) -> str:
    """The voice for one sentence: the turn's own, unless the sentence is in the other script."""
    return _script_language(text) or turn_language


def _voice_refused(close_code: int) -> bool:
    """A voice socket closed because the vendor refused the request (a 4xx, or Sarvam's 4000),
    not because of a rate limit or a dropped line."""
    return close_code == 4000 or (400 <= close_code < 500 and close_code != 429)


def _is_acknowledgement(text: str) -> bool:
    words = _words(text)
    return 0 < len(words) <= 3 and all(word in _ACKNOWLEDGEMENTS for word in words)


def _ms(later: float | None, earlier: float | None) -> int | None:
    if later is None or earlier is None:
        return None
    return round((later - earlier) * 1000)


def _says_words(text: str) -> bool:
    """A partial transcript that is clearly the caller talking, not a sound or a "hmm"."""
    return len(_words(text)) >= 2 and not _is_acknowledgement(text)


@dataclass
class _Clause:
    """One sentence on its way to the caller, and its audio as it arrives from the voice."""

    text: str
    language: str
    kind: str
    audio: asyncio.Queue[bytes | None] = field(default_factory=asyncio.Queue)


class _AnswerSpeech:
    """Speaks the sentences of one answer back to back.

    One task sends each sentence to the voice as soon as the one before it has been synthesized;
    another plays them in order. The next sentence is therefore ready while the one before it is
    still playing, and the caller hears no gap between them. The voice still takes one sentence at
    a time, so two sentences never mix.
    """

    def __init__(self, session: CallSession, turn: int, trace: TurnTrace | None = None) -> None:
        self._session = session
        self._turn = turn
        self._trace = trace
        self._to_synthesize: asyncio.Queue[_Clause | None] = asyncio.Queue()
        self._to_play: asyncio.Queue[_Clause | None] = asyncio.Queue()
        self._added = 0
        self._played = 0
        self._closed = False
        self._synthesizer = asyncio.create_task(self._synthesize_all())
        self._player = asyncio.create_task(self._play_all())

    @property
    def idle(self) -> bool:
        """True when everything added so far has been played."""
        return self._played == self._added

    def add(self, text: str, language: str, kind: str) -> None:
        if self._closed:
            return
        self._added += 1
        self._to_synthesize.put_nowait(_Clause(text, language, kind))

    async def done(self) -> None:
        """Wait until every sentence has gone to the room, and raise what failed on the way."""
        if not self._closed:
            self._closed = True
            self._to_synthesize.put_nowait(None)
        try:
            await self._player
            await self._synthesizer
        finally:
            self.cancel()

    def cancel(self) -> None:
        """Stop at once: what is not yet in the room is dropped."""
        self._closed = True
        self._synthesizer.cancel()
        self._player.cancel()

    async def _synthesize_all(self) -> None:
        try:
            while (clause := await self._to_synthesize.get()) is not None:
                self._to_play.put_nowait(clause)
                await self._session._synthesize(clause)
        finally:
            self._to_play.put_nowait(None)

    async def _play_all(self) -> None:
        session = self._session
        while (clause := await self._to_play.get()) is not None:
            leftover = b""
            started = False
            while (chunk := await clause.audio.get()) is not None:
                if not started:
                    started = True
                    await session._clause_started(clause, self._turn, self._trace)
                session._speaking = True
                audio = leftover + chunk
                usable = len(audio) - len(audio) % _TTS_FRAME_BYTES
                leftover = audio[usable:]
                for start in range(0, usable, _TTS_FRAME_BYTES):
                    await session._play(audio[start : start + _TTS_FRAME_BYTES])
            if leftover:
                await session._play(leftover + bytes(-len(leftover) % 2))
            self._played += 1


class CallSession:
    """Runs one call from joining the room to leaving it."""

    def __init__(
        self,
        settings: CallSettings,
        facts: TenantFacts,
        llm: LlmStreamingProvider,
        asr: StreamingAsrProvider,
        tts: StreamingTtsProvider,
        log: CallLog | None = None,
        meter: CallMeter | None = None,
        consent: ConsentRecorder | None = None,
        cogs: CallCogsWriter | None = None,
        memory: CustomerMemoryStore | None = None,
        post_call: PostCallProcessor | None = None,
        tool_executor: ToolExecutor | None = None,
        on_transfer: Callable[[str, str], Awaitable[bool]] | None = None,
        gemini_live: GeminiLiveClient | None = None,
        fallback_tts: StreamingTtsProvider | None = None,
    ) -> None:
        self._settings = settings
        self._engine = settings.engine
        self._facts = facts
        self._llm = llm
        self._asr_provider = asr
        self._tts_provider = tts
        # The server's own voice, used once if the vendor refuses the agent's chosen voice.
        self._fallback_tts = fallback_tts
        self._voice_fell_back = False
        # The languages the current voice has spoken in on this call. A refusal after that is
        # about one sentence, not the voice, so it does not change the voice.
        self._voice_spoke: set[str] = set()
        self._refused_voices: list[StreamingTtsSession] = []
        self._gemini_live = gemini_live
        self._ambient = AmbientAudioMixer(
            normalize_ambient_preset(settings.engine.ambient_sound),
            clamp_ambient_volume(settings.engine.ambient_volume),
            TTS_SAMPLE_RATE,
            _FRAME_MS,
        )
        self._speech_queue: deque[bytes] = deque()
        self._speech_done = asyncio.Event()
        self._speech_done.set()
        self._queue_space = asyncio.Event()
        self._queue_space.set()
        self._ambient_task: asyncio.Task[None] | None = None
        self._call_log = log
        self._meter = meter
        self._consent = consent
        self._cogs = cogs
        self._memory = memory
        self._post_call = post_call
        self._on_transfer = on_transfer
        self._tool_executor = tool_executor or ToolExecutor(
            on_transfer=(
                (lambda reason: on_transfer(settings.room_name, reason)) if on_transfer is not None else None
            ),
            live_tools=facts.live_tools,
            caller_e164=log.caller_e164 if log is not None else None,
        )
        self._frontend = AudioFrontend()
        self._asr_biasing = build_asr_biasing(facts)
        self._asr_normalizer = AsrNormalizer.from_facts(facts)
        self._turn_detector = IndicTurnDetector(settings.engine.silence_ms)
        # The silence window the speech-to-text session holds now, and whether moving it still
        # works on this call: one refusal from the vendor turns it off until the call ends.
        self._asr_silence_ms = settings.engine.silence_ms
        self._adaptive_turns = settings.engine.adaptive_turns
        self._amd = VoicemailDetector()
        self._prosody = ProsodyNormalizer(facts.phoneme_lexicon)
        self._consent_written = False
        self._consent_task: asyncio.Task[None] | None = None
        self._recorder = CallRecorder(TTS_SAMPLE_RATE)
        self._failed = False
        # The outcome when it is not decided by the call's own turns.
        self._final_status: str | None = None
        self._refused = False
        # Set when the call is being ended early: no new turn starts.
        self._closing_call = False
        self._current_turn: asyncio.Task[None] | None = None
        emotion_text = EMOTION_STYLES.get(settings.engine.emotion, ("", ""))[1]
        effective_facts = (
            replace(facts, emotion_instruction=emotion_text)
            if emotion_text and not facts.emotion_instruction
            else facts
        )
        self._facts = effective_facts
        self._loop = VoiceLoop(
            effective_facts,
            llm,
            settings.engine.llm_model,
            caller_e164=log.caller_e164 if log is not None else None,
            tool_executor=self._tool_executor,
            on_slow_tool=self._play_tool_filler,
        )
        self._room = rtc.Room()
        self._source = rtc.AudioSource(TTS_SAMPLE_RATE, 1, queue_size_ms=_PLAYOUT_QUEUE_MS)
        self._asr: StreamingAsrSession | None = None
        self._tts: dict[str, StreamingTtsSession] = {}
        self._heard: asyncio.Queue[_Heard] = asyncio.Queue()
        self._caller_track: asyncio.Future[rtc.Track] = asyncio.get_running_loop().create_future()
        self._ended = asyncio.Event()
        self._end_reason = "caller left"
        self._speaking = False
        self._uninterruptible = False
        self._audio_started = False
        # Cleared while the agent's voice is held because the caller started speaking.
        self._may_play = asyncio.Event()
        self._may_play.set()
        self._held_at: float | None = None
        # When the caller began talking over the agent, and how much of that was speech so far.
        self._overlap_at: float | None = None
        self._overlap_speech_ms = 0
        # The answer being spoken, so a filler joins it instead of talking over it.
        self._speech: _AnswerSpeech | None = None
        self._tts_locks: dict[str, asyncio.Lock] = {}
        self._warm_voices: asyncio.Task[None] | None = None
        self._closing: set[asyncio.Task[None]] = set()
        self._first_audio_at: float | None = None
        self._last_loud_at: float | None = None
        if facts.language_mode == "STRICT" or len(facts.supported_languages) == 1:
            self._language = facts.primary_language if facts.primary_language in LANGUAGES else "en-IN"
        else:
            self._language = facts.primary_language if facts.primary_language in LANGUAGES else "en-IN"
        self._turns = 0
        self._consecutive_barge_ins = 0
        self._tts_characters = 0
        self._asr_audio_seconds = 0.0
        self._asr_speech_seconds = 0.0
        self._llm_input_uncached = 0
        self._llm_input_cached = 0
        self._llm_output_tokens = 0
        self._started_at = time.perf_counter()

    # -- room -----------------------------------------------------------------

    def _on_track(self, track: rtc.Track, *_: Any) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO and not self._caller_track.done():
            self._caller_track.set_result(track)

    def _end(self, reason: str, failed: bool = False) -> None:
        if not self._ended.is_set():
            self._end_reason = reason
            self._failed = failed
            self._ended.set()
            self._queue_space.set()

    async def run(self) -> None:
        room = self._room
        room.on("track_subscribed", self._on_track)
        room.on("participant_disconnected", lambda *_: self._end("caller left"))
        room.on("disconnected", lambda *_: self._end("room closed"))
        tasks: list[asyncio.Task[None]] = []
        try:
            await room.connect(self._settings.livekit_url, self._settings.token)
            track = rtc.LocalAudioTrack.create_audio_track("agent-voice", self._source)
            await room.local_participant.publish_track(
                track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
            )
            if self._call_log is not None:
                await self._call_log.open(
                    self._settings.direction,
                    self._settings.route,
                    self._settings.line,
                    self._engine.as_json(),
                    self._settings.a2p_declaration_ref,
                )
            # Open the vendor sockets while the caller is still connecting (when in PIPELINE mode).
            if self._engine.call_mode != "GEMINI_LIVE":
                self._asr = await self._open_asr()
                await self._tts_session(self._language)
                if self._facts.language_mode != "STRICT" and len(self._facts.supported_languages) > 1:
                    self._warm_voices = asyncio.create_task(self._open_other_voices())
            caller = await asyncio.wait_for(self._caller_track, _CALLER_WAIT_S)
            # The call is answered. Reserve its first pulse before a word is said.
            if not await self._admit():
                return
            if self._memory is not None and self._call_log is not None and self._call_log.caller_e164:
                prior = await self._memory.load(self._call_log.tenant_id, self._call_log.caller_e164)
                if prior is not None:
                    ctx_text = prior.as_prompt_context()
                    if ctx_text:
                        self._facts = replace(self._facts, caller_memory_context=ctx_text)
                        self._loop._facts = self._facts
                    if (
                        prior.preferred_language in self._facts.supported_languages
                        and self._facts.language_mode != "STRICT"
                    ):
                        self._language = prior.preferred_language
            if self._ambient.enabled:
                self._ambient_task = asyncio.create_task(self._ambient_playout_loop())
            if self._engine.call_mode == "GEMINI_LIVE":
                tasks = [asyncio.create_task(self._run_gemini_live(caller))]
                if self._meter is not None:
                    tasks.append(asyncio.create_task(self._meter.run(self._close_for_low_balance)))
            else:
                tasks = [
                    asyncio.create_task(self._pump_microphone(caller)),
                    asyncio.create_task(self._read_transcripts()),
                    asyncio.create_task(self._take_turns()),
                    asyncio.create_task(self._keep_voices_open()),
                    asyncio.create_task(self._watch_hold()),
                ]
                if self._meter is not None:
                    tasks.append(asyncio.create_task(self._meter.run(self._close_for_low_balance)))
                await self._greet()
                self._consent_task = asyncio.create_task(self._record_consent(played=True))
            ended = asyncio.create_task(self._ended.wait())
            done, _ = await asyncio.wait(
                [ended, *tasks], timeout=self._settings.max_seconds, return_when=asyncio.FIRST_COMPLETED
            )
            ended.cancel()
            if not done:
                self._end("the call reached its time limit")
            for task in done:
                if task is not ended and not task.cancelled() and task.exception() is not None:
                    exc = task.exception()
                    self._end(f"{type(exc).__name__}: {exc}", failed=True)
                    await self._publish(
                        {"speaker": "system", "kind": "ERROR", "text": f"{type(exc).__name__}: {exc}"}
                    )
        except TimeoutError:
            self._end("no caller audio arrived", failed=True)
            await self._publish({"speaker": "system", "kind": "ERROR", "text": "No caller audio arrived."})
        except ProviderError as error:
            self._end(f"{type(error).__name__}: {error}", failed=True)
            await self._publish(
                {"speaker": "system", "kind": "ERROR", "text": f"{type(error).__name__}: {error}"}
            )
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self._ambient_task is not None:
                self._ambient_task.cancel()
                await asyncio.gather(self._ambient_task, return_exceptions=True)
            billed = None
            if self._asr is not None:
                await self._asr.aclose()
                billed = getattr(self._asr, "billed_audio_seconds", None)
            if self._warm_voices is not None:
                self._warm_voices.cancel()
                await asyncio.gather(self._warm_voices, return_exceptions=True)
            for session in [*self._tts.values(), *self._refused_voices]:
                self._tts_characters += getattr(session, "characters_sent", 0)
                await session.aclose()
            if self._failed or self._refused:
                await asyncio.sleep(0.15)
            with contextlib.suppress(Exception):
                await room.disconnect()
            await self._source.aclose()
            await self._close_log()
            if self._consent_task is not None:
                await asyncio.gather(self._consent_task, return_exceptions=True)
            # A caller who left before the opening line finished still gets a row, saying so.
            await self._record_consent(played=False)
            if self._meter is not None:
                await self._meter.finish(dt.datetime.now(dt.UTC))
            worker_seconds = time.perf_counter() - self._started_at
            if self._post_call is not None and self._call_log is not None and self._call_log.is_open:
                call_secs = (
                    round(self._recorder.seconds()) if self._recorder.started else round(worker_seconds)
                )
                extraction = await extract_post_call_intelligence_llm(
                    self._call_log.entries,
                    self._tool_executor.state,
                    llm=self._llm,
                    model=self._engine.llm_model,
                    call_status=self._final_status or ("FAILED" if self._failed else "COMPLETED_RESOLVED"),
                    direction=self._settings.direction,
                    detected_languages=self._call_log.languages,
                    duration_seconds=call_secs,
                )
                await self._post_call.process(
                    tenant_id=self._call_log.tenant_id,
                    call_id=self._call_log.call_id,
                    agent_id=self._facts.agent_id,
                    caller_e164=self._call_log.caller_e164,
                    extraction=extraction,
                    language=self._language,
                    direction=self._settings.direction,
                )
            if self._cogs is not None:
                call_seconds = (
                    round(self._recorder.seconds()) if self._recorder.started else round(worker_seconds)
                )
                billed_pulses = self._meter.billed_pulses if self._meter is not None else 0
                revenue_paise = self._meter.charged_paise if self._meter is not None else 0
                asr_sec = float(billed) if billed is not None else self._asr_audio_seconds
                active_log = self._call_log if self._call_log is not None and self._call_log.is_open else None
                has_db_row = active_log is not None
                metrics = CallUsageMetrics(
                    call_id=active_log.call_id if active_log is not None else uuid.UUID(int=0),
                    tenant_id=active_log.tenant_id if active_log is not None else uuid.UUID(int=0),
                    call_duration_seconds=call_seconds,
                    billed_pulses=billed_pulses,
                    retail_revenue_paise=revenue_paise,
                    telco_route_key=self._settings.telco_route_key,
                    asr_model=self._engine.asr_model,
                    asr_audio_seconds=asr_sec,
                    asr_speech_seconds=self._asr_speech_seconds,
                    llm_model_id=self._engine.llm_model,
                    llm_input_tokens_uncached=self._llm_input_uncached,
                    llm_input_tokens_cached=self._llm_input_cached,
                    llm_output_tokens=self._llm_output_tokens,
                    tts_provider=self._engine.tts_engine,
                    tts_characters=self._tts_characters,
                    infra_worker_seconds=worker_seconds,
                )
                if has_db_row:
                    cogs_res = await self._cogs.record(metrics)
                else:
                    cogs_res = calculate_call_cogs(metrics, await self._cogs.active_rate_card())
                if cogs_res is not None:
                    dur_min = max(call_seconds, 1) / 60.0
                    total_inr = round(cogs_res.total_cogs_subpaise / 1_000_000, 4)
                    per_min_inr = round(total_inr / dur_min, 4)
                    self._log(
                        "cogs_summary",
                        duration_s=call_seconds,
                        total_inr=total_inr,
                        per_min_inr=per_min_inr,
                        telco_inr=round(cogs_res.telco_cost_subpaise / 1_000_000, 4),
                        asr_inr=round(cogs_res.asr_cost_subpaise / 1_000_000, 4),
                        llm_inr=round(cogs_res.llm_cost_subpaise / 1_000_000, 4),
                        tts_inr=round(cogs_res.tts_cost_subpaise / 1_000_000, 4),
                        infra_inr=round(cogs_res.infra_cost_subpaise / 1_000_000, 4),
                        llm_in_uncached=self._llm_input_uncached,
                        llm_in_cached=self._llm_input_cached,
                        llm_out=self._llm_output_tokens,
                        tts_chars=self._tts_characters,
                        asr_sec=round(asr_sec, 2),
                    )
            self._log(
                "call_ended",
                reason=self._end_reason,
                seconds=round(worker_seconds, 1),
                turns=self._turns,
                asr_billed_seconds=billed,
                tts_characters=self._tts_characters,
            )

    def _log(self, event: str, **fields: Any) -> None:
        record = {"event": event, "room": self._settings.room_name, "tenant": self._facts.slug, **fields}
        logger.info(json.dumps(record, ensure_ascii=False))

    async def _close_log(self) -> None:
        """Write the recording and finish the call row. Neither may stop the worker."""
        log = self._call_log
        if log is None:
            return
        recorded = False
        path = log.recording_path
        if path is not None and self._recorder.started:
            try:
                await asyncio.to_thread(self._recorder.write, path)
                recorded = True
            except OSError:
                logger.exception("the recording of call %s could not be written", log.call_id)
        seconds = self._recorder.seconds() if self._recorder.started else 0.0
        await log.close(
            seconds,
            self._failed,
            self._end_reason,
            recorded,
            status=self._final_status,
            keep_status=self._refused,
        )

    # -- consent and money ----------------------------------------------------

    async def _admit(self) -> bool:
        """Reserve the first pulse. False when the call must not be taken."""
        meter = self._meter
        if meter is None:
            return True
        try:
            admitted = await meter.start()
        except BillingUnavailableError as error:
            self._log("not_metered", error=str(error))
            self._end(f"the call could not be metered: {error}", failed=True)
            await self._publish(
                {"speaker": "system", "kind": "ERROR", "text": f"Billing check failed: {error}"}
            )
            return False
        if admitted:
            return True
        # The balance cannot cover one pulse. Nothing is said, and the owner is told.
        self._refused = True
        self._log("refused_no_balance")
        self._end("the account balance cannot cover a call")
        await self._publish(
            {
                "speaker": "system",
                "kind": "ERROR",
                "text": (
                    "Insufficient prepaid wallet balance (minimum ₹3.00 / 1 pulse required). "
                    "Top up the tenant wallet or disable call metering in the Playground."
                ),
            }
        )
        if self._call_log is not None:
            await self._call_log.alert(
                "CALL_REFUSED_NO_BALANCE",
                "A call was not answered because the account balance is too low.",
                self._language,
            )
        return False

    async def _record_consent(self, played: bool) -> None:
        """Write the call's consent row once. ``played`` says the opening line was heard in full."""
        log = self._call_log
        if self._consent is None or log is None or not log.is_open or self._consent_written:
            return
        self._consent_written = True
        settings = self._settings
        written = await self._consent.record(
            tenant_id=log.tenant_id,
            call_id=log.call_id,
            caller_e164=log.caller_e164,
            direction=settings.direction,
            route=settings.route,
            purpose=settings.consent_purpose or purpose_for(settings.direction),
            disclosure_played=played,
            disclosure_ms=self._recorder.elapsed_ms() if self._recorder.started else 0,
            a2p_declaration_ref=settings.a2p_declaration_ref,
        )
        self._log("consent_row", written=written, disclosure_played=played)

    async def _close_for_low_balance(self) -> None:
        """The next pulse could not be reserved: say one closing sentence and end the call."""
        self._closing_call = True
        turn = self._current_turn
        if turn is not None and not turn.done():
            turn.cancel()
            await asyncio.gather(turn, return_exceptions=True)
        self._stop_speaking()
        language = self._language
        self._uninterruptible = True
        try:
            # The pulse already paid for ends in five seconds, and five more are allowed so the
            # sentence is not cut off.
            async with asyncio.timeout(LOW_BALANCE_CLOSE_SECONDS - 1.0):
                await self._say(self._facts.closing(language), language, kind="CLOSING", turn=self._turns)
                await self._finish_speaking()
        except (TimeoutError, ProviderError) as error:
            self._log("closing_sentence_cut", error=type(error).__name__)
        finally:
            self._uninterruptible = False
        self._final_status = "ENDED_LOW_BALANCE"
        if self._call_log is not None:
            await self._call_log.alert(
                "CALL_ENDED_LOW_BALANCE",
                "The call ended early because the account balance ran out. "
                "The caller was told the team will call back.",
                language,
            )
        self._end("the account balance ran out")

    async def _publish(self, payload: Mapping[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await self._room.local_participant.publish_data(
                json.dumps(payload, ensure_ascii=False).encode(), reliable=True, topic="transcript"
            )

    async def _show(self, speaker: str, text: str, at_ms: int | None = None, **fields: Any) -> None:
        """Add a line to the call row and send it to the caller's page. The call does not depend on it."""
        at_ms = self._recorder.elapsed_ms() if at_ms is None else at_ms
        if self._call_log is not None:
            self._call_log.said(speaker, text, at_ms, **fields)
        await self._publish({"speaker": speaker, "text": text, "at_ms": at_ms, **fields})

    # -- listening ------------------------------------------------------------

    async def _open_asr(self) -> StreamingAsrSession:
        return await self._asr_provider.open_session(
            AsrSessionConfig(
                model=self._engine.asr_model,
                language_code=self._engine.asr_language,
                sample_rate_hz=ASR_SAMPLE_RATE,
                stream_type="fast",
                endpointing="vad",
                silence_duration_ms=self._engine.silence_ms,
                # English words stay in English letters, which is how the fact list spells them.
                mode="codemix",
                prompt=self._asr_biasing.prompt,
                keyterms=self._asr_biasing.keyterms if self._engine.asr_model == "saaras:v4" else (),
            )
        )

    async def _set_silence_window(self, asr: StreamingAsrSession, silence_ms: int) -> None:
        """Tell speech-to-text how much silence ends the caller's turn, when that has changed.

        A caller who has plainly finished ("price entha?") is answered after a short pause, and one
        who stopped on "kani..." is given longer to go on. If the vendor refuses the change, the
        call keeps the window it has and stops asking.
        """
        if not self._adaptive_turns or silence_ms == self._asr_silence_ms:
            return
        try:
            await asr.update_config(AsrConfigUpdate(silence_duration_ms=silence_ms))
        except ProviderError as error:
            self._adaptive_turns = False
            self._log("silence_window_refused", error=f"{type(error).__name__}: {error}")
            return
        self._log("silence_window", ms=silence_ms, was=self._asr_silence_ms)
        self._asr_silence_ms = silence_ms

    async def _pump_microphone(self, track: rtc.Track) -> None:
        stream = rtc.AudioStream(track, sample_rate=ASR_SAMPLE_RATE, num_channels=1, frame_size_ms=_FRAME_MS)
        try:
            async for event in stream:
                pcm = event.frame.data.tobytes()
                self._recorder.start()
                self._recorder.caller(pcm)
                frame = self._frontend.process(pcm)
                self._asr_audio_seconds += _FRAME_MS / 1000.0
                if self._overlap_at is not None:
                    self._confirm_overlap(frame.is_speech)
                if self._speaking and (self._uninterruptible or not self._engine.barge_in):
                    # Silence keeps Sarvam's clock running without hearing the agent's own voice.
                    asr_pcm = bytes(len(pcm))
                else:
                    asr_pcm = frame.pcm
                    if frame.is_speech or frame.peak >= _LOUD_PEAK:
                        self._last_loud_at = time.perf_counter()
                        self._asr_speech_seconds += _FRAME_MS / 1000.0
                asr = self._asr
                if asr is None:
                    continue
                with contextlib.suppress(ProviderError):
                    await asr.send_audio(asr_pcm)
        finally:
            await stream.aclose()

    async def _read_transcripts(self) -> None:
        reopened = 0
        while True:
            asr = self._asr
            assert asr is not None
            async for event in asr.events():
                if isinstance(event, AsrFinalTranscript):
                    # Whatever the caller said over the agent is settled by these words.
                    self._overlap_at = None
                if isinstance(event, AsrSpeechStarted):
                    self._turn_detector.on_speech_start()
                    self._log("caller_speech_started", utterance=event.utterance_id)
                    if self._speaking and not self._uninterruptible and self._engine.barge_in:
                        # The voice is held once this is clearly speech (_confirm_overlap).
                        self._overlap_at = time.perf_counter()
                        self._overlap_speech_ms = 0
                elif isinstance(event, AsrPartialTranscript):
                    now = time.perf_counter()
                    await self._set_silence_window(asr, self._turn_detector.on_partial(event.text, now))
                    if (
                        self._overlap_at is not None
                        and self._speaking
                        and self._held_at is None
                        and _says_words(event.text)
                    ):
                        self._log("barge_in", by="words")
                        self._hold()
                    if self._settings.direction == "OUTBOUND":
                        amd_hit = self._amd.check(event.text, elapsed_seconds=now - self._started_at)
                        if amd_hit is not None:
                            self._log("voicemail_detected", reason=amd_hit)
                            self._final_status = "NO_ANSWER"
                            self._end("voicemail or carrier message")
                            return
                elif isinstance(event, AsrFinalTranscript) and not event.text.strip():
                    self._release("nothing was said")
                elif (
                    isinstance(event, AsrFinalTranscript)
                    and (self._held_at is not None or self._speaking)
                    and _is_acknowledgement(event.text)
                ):
                    # "Hmm" while the agent talks is listening, not a wish to speak. Once the agent
                    # has finished, the same word is an answer and takes its turn.
                    self._log("acknowledged", text=event.text.strip())
                    self._release("the caller only acknowledged")
                elif isinstance(event, AsrFinalTranscript):
                    now = time.perf_counter()
                    if self._settings.direction == "OUTBOUND":
                        amd_hit = self._amd.check(event.text, elapsed_seconds=now - self._started_at)
                        if amd_hit is not None:
                            self._log("voicemail_detected", reason=amd_hit)
                            self._final_status = "NO_ANSWER"
                            self._end("voicemail or carrier message")
                            return
                    # The next thing the caller says starts from the plan's own window again.
                    await self._set_silence_window(asr, self._engine.silence_ms)
                    self._language = _call_language(
                        event.text,
                        self._language,
                        sarvam_language=event.language,
                        allowed_languages=self._facts.supported_languages,
                    )
                    normalized = self._asr_normalizer.normalize(event.text, self._language)
                    if normalized.repairs:
                        self._log("asr_repaired", repairs=list(normalized.repairs))
                    if normalized.is_unclear and not normalized.text:
                        self._release("nothing was said")
                        continue
                    self._heard.put_nowait(
                        _Heard(
                            normalized.text or event.text.strip(),
                            self._language,
                            getattr(asr, "speech_ended_at", None),
                            getattr(asr, "final_arrived_at", None) or now,
                            self._last_loud_at,
                            unclear=normalized.is_unclear,
                            raw=event.text.strip(),
                            asr_language=event.language,
                        )
                    )
                    self._log("heard", text=normalized.text, sarvam_language=event.language)
                    if self._engine.asr_language == "auto" and self._engine.redetect_language:
                        # Detect the language afresh for the next thing the caller says.
                        with contextlib.suppress(ProviderError):
                            await asr.update_config(AsrConfigUpdate(language_code="auto"))
                elif isinstance(event, AsrSessionClosed):
                    self._log("asr_closed", code=event.close_code, reason=event.reason)
            # The socket ended while the call is still on: open another, a few times at most.
            reopened += 1
            if reopened > _ASR_REOPEN_LIMIT:
                raise ProviderUnavailableError("Sarvam speech-to-text kept closing the session")
            self._asr = None
            await asr.aclose()
            self._asr = await self._open_asr()
            self._asr_silence_ms = self._engine.silence_ms

    # -- answering ------------------------------------------------------------

    def _hold(self) -> None:
        """The caller started speaking over the agent: stop the voice now, keep what is unsaid."""
        if self._held_at is None:
            self._held_at = time.perf_counter()
            self._may_play.clear()
            self._source.clear_queue()
            self._log("voice_held")

    def _confirm_overlap(self, is_speech: bool) -> None:
        """Hold the agent's voice once the caller's sound over it is clearly speech.

        Sarvam reports the start of any sound. A cough, a click or the agent's own voice coming
        back is short; a caller who wants to speak keeps talking. So the voice is held only after
        ``_BARGE_IN_CONFIRM_MS`` of speech within ``_BARGE_IN_WINDOW_S`` of that start, or when a
        partial transcript holds real words (``_read_transcripts``).
        """
        overlap_at = self._overlap_at
        if overlap_at is None or self._held_at is not None or not self._speaking:
            return
        if time.perf_counter() - overlap_at > _BARGE_IN_WINDOW_S:
            return
        if is_speech:
            self._overlap_speech_ms += _FRAME_MS
            if self._overlap_speech_ms >= _BARGE_IN_CONFIRM_MS:
                self._log("barge_in", by="speech", ms=self._overlap_speech_ms)
                self._hold()

    def _release(self, why: str) -> None:
        """Carry on speaking from where the voice was held."""
        if self._held_at is not None:
            self._log("voice_released", why=why, held_ms=_ms(time.perf_counter(), self._held_at))
            self._held_at = None
        self._may_play.set()

    async def _watch_hold(self) -> None:
        """Carry on after a noise that never became words."""
        while True:
            await asyncio.sleep(0.2)
            held_at = self._held_at
            if held_at is None:
                continue
            now = time.perf_counter()
            quiet_since = max(held_at, self._last_loud_at or held_at)
            if now - held_at >= _HOLD_MINIMUM_S and now - quiet_since >= _HOLD_QUIET_S:
                self._release("the caller went quiet")

    async def _take_turns(self) -> None:
        """Answer each thing the caller says.

        Words that arrive while an answer is under way end that answer. Before any of it was
        heard, the caller was still finishing their sentence, so the two parts are answered as
        one. Once the agent has started speaking, the new words are an interruption and are
        answered on their own.
        """
        while True:
            heard = await self._heard.get()
            while True:
                if self._closing_call:
                    # The call is being ended: the closing sentence is the last thing said.
                    await asyncio.Event().wait()
                self._audio_started = False
                turn = asyncio.create_task(self._answer(heard))
                self._current_turn = turn
                more = asyncio.create_task(self._heard.get())
                try:
                    await asyncio.wait([turn, more], return_when=asyncio.FIRST_COMPLETED)
                except asyncio.CancelledError:
                    # The call is over: do not leave an answer running behind it.
                    turn.cancel()
                    more.cancel()
                    raise
                if more.done() and not turn.done():
                    interrupted = self._audio_started
                    turn.cancel()
                    await asyncio.gather(turn, return_exceptions=True)
                    extra = more.result()
                    if interrupted:
                        heard = extra
                        self._log("interrupted", transcript=extra.text)
                    else:
                        heard = _Heard(
                            f"{heard.text} {extra.text}",
                            extra.language,
                            extra.speech_ended_at,
                            extra.final_at,
                            extra.last_loud_at,
                            raw=f"{heard.raw} {extra.raw}".strip(),
                            asr_language=extra.asr_language,
                        )
                        self._log("turn_restarted", transcript=heard.text)
                    continue
                try:
                    await turn
                except asyncio.CancelledError:
                    # The turn was stopped to end the call early. Anything else is this task's
                    # own cancellation.
                    if not self._closing_call:
                        raise
                finally:
                    if not more.done():
                        more.cancel()
                        await asyncio.gather(more, return_exceptions=True)
                if more.cancelled():
                    break
                heard = more.result()

    async def _answer(self, heard: _Heard) -> None:
        self._turns += 1
        self._first_audio_at = None
        number = self._turns
        if self._meter is not None:
            self._meter.turns(number)
        trace = TurnTrace()
        emo = detect_caller_emotion(heard.text, consecutive_barge_ins=self._consecutive_barge_ins)
        since_last_sound = _ms(time.perf_counter(), heard.last_loud_at) or 0
        await self._show(
            "caller",
            heard.text,
            at_ms=max(self._recorder.elapsed_ms() - since_last_sound, 0),
            language=heard.language,
            turn=number,
        )
        kinds: list[str] = []
        # The answer is read from the model as fast as it is written, while its sentences play.
        speech = _AnswerSpeech(self, number, trace)
        self._speech = speech
        mark = self._loop.history_mark()
        try:
            if heard.unclear:
                kinds.append("CLARIFY")
                speech.add(clarification_prompt(heard.language), heard.language, "CLARIFY")
            else:
                async for part in self._loop.answer(
                    heard.text, heard.language, trace, emotion_hint=emo.prompt_hint
                ):
                    kinds.append(part.template or part.kind)
                    for clause in part.clauses:
                        speech.add(clause, heard.language, part.template or part.kind)
            await speech.done()
        except asyncio.CancelledError:
            # The caller spoke. Stop at once; what was said so far stays in the conversation.
            speech.cancel()
            cut_short = self._audio_started and not self._closing_call
            self._stop_speaking()
            if cut_short:
                self._consecutive_barge_ins += 1
                self._loop.interrupted(heard.text, heard.language, trace, since=mark)
                at_ms = self._recorder.elapsed_ms()
                entry = {"speaker": "system", "kind": "INTERRUPTED", "turn": number, "at_ms": at_ms}
                if self._call_log is not None:
                    self._call_log.interrupted(number, at_ms)
                with contextlib.suppress(asyncio.CancelledError):
                    await asyncio.shield(self._publish(entry))
            elif not self._closing_call:
                # Nothing was heard: the caller was still talking, and the turn starts again.
                self._loop.forget(since=mark)
            raise
        except BaseException:
            speech.cancel()
            raise
        finally:
            self._speech = None
            await self._finish_speaking()
        self._consecutive_barge_ins = 0
        usage = trace.usage
        if usage is not None:
            cached = usage.cached_content_token_count or 0
            uncached = max(0, (usage.prompt_token_count or 0) - cached)
            self._llm_input_uncached += uncached
            self._llm_input_cached += cached
            self._llm_output_tokens += usage.candidates_token_count or 0
        timings = {
            "speech_end_to_transcript": _ms(heard.final_at, heard.speech_ended_at),
            "transcript_to_llm_first_text": _ms(trace.llm_first_text_at, heard.final_at),
            "transcript_to_first_checked": _ms(trace.first_checked_at, heard.final_at),
            "transcript_to_first_audio": _ms(self._first_audio_at, heard.final_at),
            "speech_end_to_first_audio": _ms(self._first_audio_at, heard.speech_ended_at),
            "last_loud_frame_to_first_audio": _ms(self._first_audio_at, heard.last_loud_at),
        }
        summary: dict[str, Any] = {
            "language": heard.language,
            "asr_language": heard.asr_language,
            # Shown only when a repair changed the words, so the review can see what was heard.
            "heard_raw": mask_numbers(heard.raw) if heard.raw and heard.raw != heard.text else None,
            "caller_emotion": emo.mood,
            "tool_calls": [
                {"name": call.get("name"), "ok": call.get("ok"), "summary": call.get("summary")}
                for call in trace.tool_calls
            ],
            "model_output": trace.model_output.strip(),
            "kinds": kinds,
            "escalated": trace.escalated,
            "reasons": trace.reasons,
            "llm_error": trace.llm_error,
            "ms": timings,
            "tokens": None
            if usage is None
            else {
                "prompt": usage.prompt_token_count,
                "cached": usage.cached_content_token_count,
                "output": usage.candidates_token_count,
            },
        }
        self._log("turn", turn=number, transcript=heard.text, spoken=trace.spoken, **summary)
        at_ms = self._recorder.elapsed_ms()
        await self._publish({"speaker": "system", "kind": "TURN", "turn": number, "at_ms": at_ms, **summary})
        if self._call_log is not None:
            # The caller's wait as they hear it: from their last sound to the agent's first.
            wait = timings["last_loud_frame_to_first_audio"] or timings["speech_end_to_first_audio"]
            self._call_log.turn(number, at_ms, wait, **summary)
            if trace.escalated:
                await self._call_log.needs_you(heard.text, heard.language, trace.reasons)
            await self._call_log.save(self._recorder.seconds())

    async def _play_tool_filler(self, language: str) -> None:
        """Speak a brief natural micro-filler if a live external tool takes >700 ms."""
        if self._closing_call or self._uninterruptible:
            return
        speech = self._speech
        if speech is not None:
            # It joins the answer's own speech, and only when nothing else is being said.
            if speech.idle:
                speech.add(micro_filler(language, self._turns), language, "FILLER")
            return
        if self._speaking:
            return
        with contextlib.suppress(ProviderError, asyncio.CancelledError):
            await self._say(micro_filler(language, self._turns), language, kind="FILLER", turn=self._turns)

    @property
    def _agent_placed_call(self) -> bool:
        """The agent made this call: a phone call out, or a browser test of a calling role."""
        direction = self._settings.direction
        return direction == "OUTBOUND" or (
            direction == "WEBRTC_SIM" and self._facts.agent_role in OUTBOUND_ROLES
        )

    async def _greet(self) -> None:
        text, language = self._facts.greeting(outbound=self._agent_placed_call)
        self._uninterruptible = True
        try:
            await self._say(text, language, kind="GREETING", turn=0)
        finally:
            await self._finish_speaking()
            self._uninterruptible = False
        self._log("greeted", language=language, text=text)
        if self._call_log is not None:
            await self._call_log.save(self._recorder.seconds())

    # -- speaking -------------------------------------------------------------

    async def _tts_session(self, language: str) -> StreamingTtsSession:
        # One opening at a time per language, so a voice warmed in the background is not opened twice.
        async with self._tts_locks.setdefault(language, asyncio.Lock()):
            session = self._tts.get(language)
            if session is not None and not getattr(session, "closed", False):
                return session
            if session is not None:
                self._tts_characters += getattr(session, "characters_sent", 0)
                await session.aclose()
            while True:
                provider, engine = self._tts_provider, self._engine
                session = await provider.open_session(
                    TtsSessionConfig(
                        model=TTS_ENGINES[engine.tts_engine].model,
                        language_code=language,
                        speaker=engine.voices[language],
                        sample_rate_hz=TTS_SAMPLE_RATE,
                        codec="linear16",
                        pace=float(engine.pace),
                    )
                )
                if provider is self._tts_provider:
                    break
                # The call moved to the fallback voice while this socket was opening.
                self._refused_voices.append(session)
            self._tts[language] = session
            return session

    async def _open_other_voices(self) -> None:
        """Open the voices of the call's other languages ahead of time, so a caller who switches
        language does not wait for a new socket in the middle of the conversation."""
        for language in self._facts.supported_languages:
            if language == self._language or language not in self._engine.voices:
                continue
            try:
                await self._tts_session(language)
            except ProviderError as error:
                self._log("voice_warmup_failed", language=language, error=f"{type(error).__name__}: {error}")

    async def _keep_voices_open(self) -> None:
        """Sarvam closes an idle voice socket after a minute."""
        while True:
            await asyncio.sleep(_TTS_PING_S)
            for session in list(self._tts.values()):
                with contextlib.suppress(ProviderError):
                    await session.ping()

    async def _say(self, text: str, language: str, *, kind: str, turn: int) -> None:
        """Speak one sentence on its own (the greeting, a filler) and return once it is in the room."""
        speech = _AnswerSpeech(self, turn)
        speech.add(text, language, kind)
        await speech.done()

    async def _clause_started(self, clause: _Clause, turn: int, trace: TurnTrace | None) -> None:
        """A sentence's first sound is about to play. It joins the transcript now, so a sentence
        the caller cuts short is still on record."""
        if self._first_audio_at is None:
            self._first_audio_at = time.perf_counter()
        self._speaking = True
        self._audio_started = True
        if trace is not None and clause.kind != "FILLER":
            trace.spoken.append(clause.text)
        await self._show("agent", clause.text, at_ms=self._recorder.elapsed_ms(), kind=clause.kind, turn=turn)

    async def _synthesize(self, clause: _Clause) -> None:
        """Send one sentence to the voice and pass its audio on as it arrives; the audio queue
        always ends with None, even when the voice fails.

        The whole answer is spoken in the voice of the turn's language, English words included.
        Only a sentence written in the other script takes that script's voice, because a Telugu
        voice cannot read Devanagari.
        """
        try:
            await self._synthesize_into(clause)
        finally:
            clause.audio.put_nowait(None)

    async def _synthesize_into(self, clause: _Clause) -> None:
        language = _voice_language(clause.text, clause.language)
        provider = self._tts_provider
        try:
            session = await self._tts_session(language)
        except ProviderRejectedError as error:
            if not self._fall_back_voice(language, provider, f"{type(error).__name__}: {error}"):
                raise
            await self._synthesize_into(clause)
            return
        provider = self._tts_provider  # the voice this socket speaks in
        tts_text = self._prosody.prepare(clause.text, language)
        got_audio = False
        refused = False
        events = session.events()
        try:
            await session.send_text(tts_text)
            await session.flush()
            while True:
                timeout = _TTS_FIRST_AUDIO_TIMEOUT_S if not got_audio and not self._speaking else 15.0
                event = await asyncio.wait_for(anext(events), timeout)
                if isinstance(event, TtsAudioChunk):
                    got_audio = True
                    self._voice_spoke.add(language)
                    clause.audio.put_nowait(event.audio)
                elif isinstance(event, TtsUtteranceDone):
                    break
                elif isinstance(event, TtsSessionClosed):
                    if self._tts.get(language) is session:
                        del self._tts[language]
                        self._tts_characters += getattr(session, "characters_sent", 0)
                    reason = f"{event.close_code}: {event.reason}"
                    if (
                        not got_audio
                        and _voice_refused(event.close_code)
                        and self._fall_back_voice(language, provider, reason)
                    ):
                        refused = True
                        break
                    raise ProviderUnavailableError(f"Sarvam text-to-speech closed the session ({reason})")
        except TimeoutError:
            self._tts_characters += getattr(session, "characters_sent", 0)
            if self._tts.get(language) is session:
                del self._tts[language]
            if session in self._refused_voices:
                self._refused_voices.remove(session)
            await session.aclose()
            if got_audio or self._tts_provider is provider:
                raise ProviderUnavailableError("Sarvam text-to-speech sent no audio in time") from None
            # Another sentence moved the call to the fallback voice while this one waited.
            refused = True
        except asyncio.CancelledError:
            # The rest of this sentence is still on its way from the vendor. Drop the socket, so
            # the next sentence does not begin with the tail of this one.
            if self._tts.get(language) is session:
                del self._tts[language]
            self._tts_characters += getattr(session, "characters_sent", 0)
            closing = asyncio.create_task(session.aclose())
            self._closing.add(closing)
            closing.add_done_callback(self._closing.discard)
            raise
        finally:
            await events.aclose()  # type: ignore[attr-defined]
        if refused:
            await self._synthesize_into(clause)

    def _fall_back_voice(self, language: str, refused_by: StreamingTtsProvider, reason: str) -> bool:
        """The vendor refused the agent's own voice before it said a word in ``language``. Carry
        on in the server's own voice of the same gender, so the caller is not left in silence.

        True when the sentence should be tried again: in the fallback voice, now or because
        another sentence has already moved the call to it."""
        if self._tts_provider is not refused_by:
            return True
        if self._fallback_tts is None or self._voice_fell_back or language in self._voice_spoke:
            return False
        gender = "male" if self._facts.agent_gender == "male" else "female"
        refused_engine = self._engine.tts_engine
        self._voice_fell_back = True
        # A socket another sentence is still reading from is closed when the call ends.
        self._refused_voices.extend(self._tts.values())
        self._tts.clear()
        self._voice_spoke.clear()
        self._tts_provider = self._fallback_tts
        self._engine = replace(
            self._engine, tts_engine="sarvam", voices=dict(FALLBACK_VOICES[gender]), unified_voice=False
        )
        self._log(
            "voice_fallback",
            refused_engine=refused_engine,
            language=language,
            gender=gender,
            reason=reason[:300],
        )
        return True

    async def _ambient_playout_loop(self) -> None:
        """Continuously mix low-volume office ambience into outgoing agent PCM frames."""
        frame_s = _FRAME_MS / 1000.0
        loop = asyncio.get_running_loop()
        next_tick = loop.time()
        while not self._ended.is_set():
            ambient = self._ambient.next_frame()
            if self._may_play.is_set() and self._speech_queue:
                speech = self._speech_queue.popleft()
                out = mix_pcm16(speech, ambient)
                if len(self._speech_queue) <= 25:
                    self._queue_space.set()
                if not self._speech_queue:
                    self._speech_done.set()
            else:
                out = ambient
            self._recorder.agent(out)
            await self._source.capture_frame(rtc.AudioFrame(out, TTS_SAMPLE_RATE, 1, len(out) // 2))
            next_tick += frame_s
            delay = next_tick - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            else:
                next_tick = loop.time()

    async def _run_gemini_live(self, caller: rtc.Track) -> None:
        """Run the entire call end-to-end via Vertex Gemini Live Native Audio (asia-south1)."""
        owns_client = self._gemini_live is None
        client = self._gemini_live or GeminiLiveClient.from_environ(os.environ)
        live_facts = (
            replace(self._facts, guardrail_mode="CONVERSATIONAL_GROUNDED")
            if self._facts.guardrail_mode != "CONVERSATIONAL_GROUNDED"
            else self._facts
        )
        decls = tool_declarations_to_gemini(self._tool_executor.declarations_for(live_facts.tools_enabled))
        config = GeminiLiveConfig(
            model=self._engine.gemini_live_model,
            voice_name=self._engine.gemini_live_voice,
            system_instruction=live_facts.system_instruction,
            tool_declarations=decls,
        )
        session = await client.open_session(config)
        stream = rtc.AudioStream(caller, sample_rate=ASR_SAMPLE_RATE, num_channels=1, frame_size_ms=_FRAME_MS)
        greeting_text, _ = live_facts.greeting(outbound=self._agent_placed_call)
        in_buf: list[str] = []
        out_buf: list[str] = []

        async def _flush_in() -> None:
            if not in_buf:
                return
            text = " ".join("".join(in_buf).split())
            in_buf.clear()
            if text:
                self._turns += 1
                await self._show("caller", text, language=self._language, turn=self._turns)

        async def _flush_out() -> None:
            if not out_buf:
                return
            text = " ".join("".join(out_buf).split())
            out_buf.clear()
            if text:
                await self._show("agent", text, kind="GEMINI_LIVE", turn=self._turns)

        async def _pump_mic() -> None:
            async for event in stream:
                pcm = event.frame.data.tobytes()
                self._recorder.start()
                self._recorder.caller(pcm)
                frame = self._frontend.process(pcm)
                self._asr_audio_seconds += _FRAME_MS / 1000.0
                if self._speaking and (self._uninterruptible or not self._engine.barge_in):
                    continue
                if frame.is_speech or frame.peak >= _LOUD_PEAK:
                    self._asr_speech_seconds += _FRAME_MS / 1000.0
                with contextlib.suppress(ProviderError):
                    await session.send_audio(frame.pcm)

        async def _pump_events() -> None:
            leftover = b""
            async for event in session.events():
                if isinstance(event, GeminiLiveAudioChunk):
                    await _flush_in()
                    if not self._consent_written and self._consent_task is None:
                        self._consent_task = asyncio.create_task(self._record_consent(played=True))
                    self._speaking = True
                    self._audio_started = True
                    data = leftover + event.audio
                    usable = len(data) - len(data) % _TTS_FRAME_BYTES
                    leftover = data[usable:]
                    for start in range(0, usable, _TTS_FRAME_BYTES):
                        await self._play(data[start : start + _TTS_FRAME_BYTES])
                elif isinstance(event, GeminiLiveInputTranscript):
                    in_buf.append(event.text)
                elif isinstance(event, GeminiLiveOutputTranscript):
                    out_buf.append(event.text)
                elif isinstance(event, GeminiLiveToolCall):
                    res = await self._tool_executor.execute(
                        LlmFunctionCall(name=event.name, args=event.args)
                    )
                    await session.send_tool_response(event.call_id, event.name, res.output)
                elif isinstance(event, GeminiLiveInterrupted):
                    self._stop_speaking()
                    leftover = b""
                    await _flush_out()
                elif isinstance(event, GeminiLiveTurnComplete):
                    if leftover:
                        await self._play(leftover + bytes(-len(leftover) % 2))
                        leftover = b""
                    await self._finish_speaking()
                    await _flush_out()
                elif isinstance(event, GeminiLiveUsage):
                    self._llm_input_uncached += event.prompt_tokens
                    self._llm_output_tokens += event.response_tokens
                elif isinstance(event, GeminiLiveClosed):
                    self._end(f"Gemini Live closed ({event.code}: {event.reason})")
                    return

        await session.send_text(
            "The call just connected. Greet the caller naturally now using this "
            f"opening line: {greeting_text}",
            end_of_turn=True,
        )
        mic_task = asyncio.create_task(_pump_mic())
        evt_task = asyncio.create_task(_pump_events())
        try:
            done, pending = await asyncio.wait([mic_task, evt_task], return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for d in done:
                if not d.cancelled() and d.exception() is not None:
                    raise d.exception()  # type: ignore[misc]
        finally:
            mic_task.cancel()
            evt_task.cancel()
            await asyncio.gather(mic_task, evt_task, return_exceptions=True)
            await stream.aclose()
            await session.aclose()
            if owns_client:
                await client.aclose()

    async def _play(self, pcm: bytes) -> None:
        await self._may_play.wait()
        if self._ambient.enabled:
            rem = len(pcm) % _TTS_FRAME_BYTES
            aligned = pcm + (bytes(_TTS_FRAME_BYTES - rem) if rem else b"")
            self._speech_done.clear()
            for start in range(0, len(aligned), _TTS_FRAME_BYTES):
                self._speech_queue.append(aligned[start : start + _TTS_FRAME_BYTES])
            if len(self._speech_queue) > 25:
                self._queue_space.clear()
                while len(self._speech_queue) > 25 and not self._ended.is_set():
                    await self._queue_space.wait()
            return
        self._recorder.agent(pcm)
        await self._source.capture_frame(rtc.AudioFrame(pcm, TTS_SAMPLE_RATE, 1, len(pcm) // 2))

    def _stop_speaking(self) -> None:
        """Drop whatever the agent has not said yet."""
        if self._ambient.enabled:
            self._speech_queue.clear()
            self._queue_space.set()
            self._speech_done.set()
        else:
            self._source.clear_queue()
        self._speaking = False
        self._held_at = None
        self._overlap_at = None
        self._may_play.set()

    async def _finish_speaking(self) -> None:
        """Wait until the caller has heard everything, then listen again."""
        if not self._speaking:
            return
        try:
            if self._ambient.enabled:
                while not self._speech_done.is_set() and not self._ended.is_set():
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._speech_done.wait(), timeout=0.2)
            else:
                await self._source.wait_for_playout()
            if self._uninterruptible or not self._engine.barge_in:
                await asyncio.sleep(_LISTEN_AGAIN_DELAY_S)
        finally:
            self._speaking = False
            self._held_at = None
            self._overlap_at = None
            self._may_play.set()
