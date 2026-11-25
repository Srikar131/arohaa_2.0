"""TTS prosody & pronunciation normalizer plus natural regional micro-fillers.

Applies tenant-specific phoneme overrides from ``tenant_phoneme_lexicons``, expands currency/
percent symbols cleanly into everyday spoken words so TTS never stumbles over symbols, and
provides voice-matched conversational micro-fillers for latency masking.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Final

_RUPEE_SYMBOL_RE: Final = re.compile(r"₹\s*(\d[\d,]*)")
_PCT_SYMBOL_RE: Final = re.compile(r"(\d+)\s*%")
_RS_PREFIX_RE: Final = re.compile(r"\bRs\.?\s*(\d[\d,]*)", re.IGNORECASE)
_MULTI_SPACE_RE: Final = re.compile(r"\s{2,}")

_SPOKEN_RUPEES: Final[Mapping[str, str]] = {
    "te-IN": r"\1 రూపాయలు",
    "hi-IN": r"\1 रुपये",
    "en-IN": r"\1 rupees",
}

_SPOKEN_PERCENT: Final[Mapping[str, str]] = {
    "te-IN": r"\1 శాతం",
    "hi-IN": r"\1 प्रतिशत",
    "en-IN": r"\1 percent",
}

_MICRO_FILLERS: Final[Mapping[str, tuple[str, ...]]] = {
    "te-IN": (
        "ఒక్క నిమిషం అండి, చెక్ చేస్తున్నాను...",
        "ఆ ఒక్క second అండి...",
    ),
    "hi-IN": (
        "एक सेकंड, अभी check करती हूँ...",
        "जी, बस एक पल...",
    ),
    "en-IN": (
        "Just a second, checking that for you...",
        "One moment please...",
    ),
}


def micro_filler(language: str, index: int = 0) -> str:
    """Return a short, natural everyday filler while a slow tool/lookup runs."""
    options = _MICRO_FILLERS.get(language, _MICRO_FILLERS["en-IN"])
    return options[index % len(options)]


class ProsodyNormalizer:
    """Applies tenant pronunciation overrides and natural symbol expansion before TTS."""

    def __init__(self, overrides: Iterable[tuple[str, str, str]] = ()) -> None:
        # Each entry: (raw_word_or_phrase, language_code, ipa_or_phonetic_override)
        self._overrides: list[tuple[re.Pattern[str], str, str]] = []
        for raw, lang, override in overrides:
            phrase = raw.strip()
            replacement = override.strip()
            if not phrase or not replacement:
                continue
            if phrase.isascii():
                pattern = re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE)
            else:
                pattern = re.compile(re.escape(phrase))
            self._overrides.append((pattern, lang, replacement))

    def prepare(self, text: str, language: str) -> str:
        """Transform verified text into natural TTS-ready phrasing without altering facts."""
        out = text.strip()
        if not out:
            return out

        rupee_fmt = _SPOKEN_RUPEES.get(language, _SPOKEN_RUPEES["en-IN"])
        pct_fmt = _SPOKEN_PERCENT.get(language, _SPOKEN_PERCENT["en-IN"])
        out = _RUPEE_SYMBOL_RE.sub(rupee_fmt, out)
        out = _RS_PREFIX_RE.sub(rupee_fmt, out)
        out = _PCT_SYMBOL_RE.sub(pct_fmt, out)

        for pattern, lang, replacement in self._overrides:
            if lang == language or lang == "*":
                out = pattern.sub(replacement, out)

        out = _MULTI_SPACE_RE.sub(" ", out).strip()
        return out
