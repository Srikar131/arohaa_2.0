"""Semantic End-of-Turn (EOT) and Answering Machine / Carrier Detection (AMD) for Indian calls.

Sarvam's VAD endpointing triggers on a fixed silence window. Callers in Telugu, Hindi and
Indian English frequently pause mid-sentence after conjunctions ("కానీ...", "लेकिन...", "so...")
or before numbers, and conversely finish short questions cleanly in <250 ms.

``IndicTurnDetector`` analyzes partial/final tokens to recommend an adaptive silence window
(260 ms for clear completions, 950 ms for mid-thought pauses, 450 ms default).

``VoicemailDetector`` inspects early outbound audio transcripts (first ~6 s) for Indian telco
switch-off / busy / voicemail announcements so outbound capacity and LLM tokens are never wasted.
"""

from __future__ import annotations

import re
from typing import Final

# Trailing words across Telugu, Hindi, and Indian English that strongly indicate the caller is
# mid-thought and about to continue speaking.
_CONTINUATION_ENDINGS: Final[frozenset[str]] = frozenset(
    {
        # English
        "and",
        "but",
        "so",
        "or",
        "because",
        "actually",
        "basically",
        "uh",
        "um",
        "like",
        "if",
        "when",
        "about",
        "for",
        "my",
        "our",
        "the",
        # Telugu (script + romanized)
        "మరి",
        "కానీ",
        "అంటే",
        "ఒక",
        "నేను",
        "నాకు",
        "మీరు",
        "కోసం",
        "అయితే",
        "ఇంకా",
        "లేదా",
        "గురించి",
        "kani",
        "ante",
        "mari",
        "kosam",
        "inka",
        "gurunchi",
        # Hindi (Devanagari + romanized)
        "और",
        "लेकिन",
        "मतलब",
        "एक",
        "मैं",
        "मुझे",
        "अगर",
        "तो",
        "या",
        "के",
        "की",
        "का",
        "में",
        "पर",
        "aur",
        "lekin",
        "matlab",
        "agar",
        "kyunki",
        "toh",
    }
)

# Words that typically terminate or clearly characterize a completed question/request.
_COMPLETION_CUES: Final[frozenset[str]] = frozenset(
    {
        # English
        "price",
        "cost",
        "much",
        "available",
        "open",
        "closed",
        "address",
        "location",
        "timings",
        "number",
        "discount",
        "please",
        "thanks",
        "okay",
        "bye",
        # Telugu
        "ఎంత",
        "ఎక్కడ",
        "ఎప్పుడు",
        "ఉందా",
        "ఉన్నారా",
        "చెప్పండి",
        "అవుతుందా",
        "కావాలి",
        "అండి",
        "entha",
        "ekkada",
        "epudu",
        "unda",
        "cheppandi",
        "kavali",
        # Hindi
        "कितना",
        "कितने",
        "कहाँ",
        "कब",
        "है",
        "हैं",
        "बताइए",
        "चाहिए",
        "होगा",
        "मिलेगा",
        "kitna",
        "kitne",
        "kahan",
        "batao",
        "bataiye",
        "chahiye",
    }
)

_PUNCTUATION_STRIP: Final = ".,!?;:\"'()।-"

_CARRIER_AND_VOICEMAIL_PATTERNS: Final[tuple[re.Pattern[str], ...]] = (
    re.compile(r"\bswitched\s+off\b", re.IGNORECASE),
    re.compile(r"\bnot\s+reachable\b", re.IGNORECASE),
    re.compile(r"\bout\s+of\s+(?:coverage|network)\s+area\b", re.IGNORECASE),
    re.compile(r"\bcurrently\s+(?:busy|unavailable)\b", re.IGNORECASE),
    re.compile(r"\bleave\s+(?:a|your)\s+(?:voice\s*)?message\b", re.IGNORECASE),
    re.compile(r"\bafter\s+the\s+(?:tone|beep)\b", re.IGNORECASE),
    re.compile(r"\bperson\s+you\s+are\s+calling\b", re.IGNORECASE),
    re.compile(r"(?:స్విచ్\s*ఆఫ్|అందుబాటులో\s*లేదు|బిజీగా\s*ఉన్నారు|నెట్‌వర్క్\s*పరిధిలో\s*లేదు)"),
    re.compile(r"(?:स्विच\s*ऑफ|पहुँच\s*से\s*बाहर|संपर्क\s*क्षेत्र\s*से\s*बाहर|व्यस्त\s*है)"),
)

MIN_SILENCE_MS: Final = 260
DEFAULT_SILENCE_MS: Final = 450
EXTENDED_SILENCE_MS: Final = 950


def _clean_tokens(text: str) -> list[str]:
    return [tok for part in text.split() if (tok := part.strip(_PUNCTUATION_STRIP).lower())]


class IndicTurnDetector:
    """Adaptive End-of-Turn classifier across Telugu, Hindi, and Indian English."""

    def __init__(self, base_silence_ms: int = DEFAULT_SILENCE_MS) -> None:
        self._base_ms = max(MIN_SILENCE_MS, min(2000, base_silence_ms))
        self._last_partial = ""
        self._last_partial_at = 0.0

    def on_speech_start(self) -> None:
        self._last_partial = ""

    def on_partial(self, text: str, now: float) -> int:
        self._last_partial = text
        self._last_partial_at = now
        return self.recommended_silence_ms(text)

    def recommended_silence_ms(self, text: str) -> int:
        stripped = text.strip()
        if not stripped:
            return self._base_ms
        if stripped.endswith(("?", "।", ".")):
            return MIN_SILENCE_MS
        tokens = _clean_tokens(stripped)
        if not tokens:
            return self._base_ms
        last = tokens[-1]
        if last in _CONTINUATION_ENDINGS or (len(tokens) == 1 and last not in _COMPLETION_CUES):
            return max(self._base_ms, EXTENDED_SILENCE_MS)
        if len(tokens) >= 3 and (last in _COMPLETION_CUES or any(t in _COMPLETION_CUES for t in tokens[-2:])):
            return MIN_SILENCE_MS
        return self._base_ms


class VoicemailDetector:
    """Detects Indian telco announcements and voicemail in early outbound speech."""

    def __init__(self, *, window_seconds: float = 8.0) -> None:
        self._window_seconds = window_seconds
        self._buffer: list[str] = []
        self._detected: str | None = None

    @property
    def detected_reason(self) -> str | None:
        return self._detected

    def check(self, text: str, *, elapsed_seconds: float) -> str | None:
        if self._detected is not None or elapsed_seconds > self._window_seconds:
            return self._detected
        cleaned = " ".join(text.split())
        if not cleaned:
            return None
        self._buffer.append(cleaned)
        combined = " ".join(self._buffer)
        for pattern in _CARRIER_AND_VOICEMAIL_PATTERNS:
            if pattern.search(combined):
                self._detected = f"AMD_CARRIER_OR_VOICEMAIL: {pattern.pattern}"
                return self._detected
        return None
