"""Accent-robust ASR biasing and transcript repair for Indian multilingual calls.

1. ``build_asr_biasing`` extracts domain keyterms (brand name, persona, catalog items,
   synonyms, city/area, vertical terms) and a concise domain prompt for Sarvam Saaras so
   regional accents and code-mixed English business terms are recognized accurately upfront.
2. ``AsrNormalizer`` repairs common Indian-English / Tenglish / Hinglish phonetic ASR
   confusions strictly anchored to the tenant's own lexicon + high-frequency commercial terms,
   without touching digits or altering native-script semantics.
3. Detects unintelligible / garbled fragments and supplies natural spoken clarification lines.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from voice_loop import TenantFacts

_MAX_KEYTERMS: Final = 40
_MAX_PROMPT_CHARS: Final = 240
_WORD_RE: Final = re.compile(r"[A-Za-z][A-Za-z0-9'-]{2,}")
_HAS_SPEECH_CHARS: Final = re.compile(r"[A-Za-z0-9\u0C00-\u0C7F\u0900-\u097F]")

# High-frequency Indian commercial / code-mix terms callers use across verticals.
_COMMON_COMMERCIAL_TERMS: Final[tuple[str, ...]] = (
    "price",
    "rate",
    "charge",
    "discount",
    "GST",
    "appointment",
    "booking",
    "callback",
    "location",
    "address",
    "timing",
    "open",
    "closed",
    "WhatsApp",
    "demo",
    "trial",
    "fees",
    "EMI",
    "package",
    "consultation",
    "service",
)

# Common Indian cellular ASR misrecognitions -> intended commercial term (case-insensitive whole word).
_COMMON_REPAIRS: Final[Mapping[str, str]] = {
    "prise": "price",
    "prize": "price",
    "prays": "price",
    "prace": "price",
    "chaj": "charge",
    "chages": "charges",
    "chargs": "charges",
    "diskaunt": "discount",
    "diskount": "discount",
    "discaunt": "discount",
    "watsap": "WhatsApp",
    "whatsup": "WhatsApp",
    "wattsapp": "WhatsApp",
    "apointment": "appointment",
    "appoinment": "appointment",
    "apointmant": "appointment",
    "konsultation": "consultation",
    "consulstation": "consultation",
    "calback": "callback",
    "callbak": "callback",
    "lokation": "location",
    "locashan": "location",
    "adres": "address",
    "addres": "address",
    "taiming": "timing",
    "timings": "timings",
    "feese": "fees",
    "pakej": "package",
    "packej": "package",
    "gst": "GST",
    "emi": "EMI",
}

_UNCLEAR_CLARIFICATIONS: Final[Mapping[str, str]] = {
    "te-IN": "సారీ అండి, మీ voice clear గా వినిపించలేదు. ఒకసారి మళ్ళీ చెప్తారా?",
    "hi-IN": "सॉरी, आपकी आवाज़ साफ नहीं आई। एक बार फिर से बताएंगे?",
    "en-IN": "Sorry, your voice wasn't clear for a second. Could you say that again?",
}


@dataclass(frozen=True, slots=True)
class AsrBiasing:
    prompt: str
    keyterms: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NormalizedTranscript:
    text: str
    original_text: str
    repairs: tuple[str, ...]
    is_unclear: bool


def clarification_prompt(language: str) -> str:
    """Colloquial ask-again sentence when cellular audio came through garbled."""
    return _UNCLEAR_CLARIFICATIONS.get(language, _UNCLEAR_CLARIFICATIONS["en-IN"])


def _phonetic_skeleton(word: str) -> str:
    """Collapse common Indian-accent consonant/vowel confusions into a canonical skeleton."""
    s = word.lower().strip()
    replacements = (
        ("ph", "f"),
        ("bh", "b"),
        ("dh", "d"),
        ("th", "t"),
        ("kh", "k"),
        ("gh", "g"),
        ("sh", "s"),
        ("ch", "c"),
        ("zh", "j"),
        ("wh", "w"),
        ("ck", "k"),
        ("qu", "k"),
        ("v", "w"),
        ("z", "j"),
        ("f", "p"),
        ("ee", "i"),
        ("oo", "u"),
        ("aa", "a"),
    )
    for src, dst in replacements:
        s = s.replace(src, dst)
    # Collapse consecutive duplicate characters
    out: list[str] = []
    for ch in s:
        if not out or out[-1] != ch:
            out.append(ch)
    return "".join(out)


def _edit_distance(a: str, b: str, max_dist: int = 2) -> int:
    if abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        row_min = i
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[-1]


def build_asr_biasing(facts: TenantFacts) -> AsrBiasing:
    """Extract keyterms and domain prompt from a tenant's verified facts for Sarvam ASR."""
    seen: set[str] = set()
    terms: list[str] = []

    def add_term(raw: str | None) -> None:
        if not raw:
            return
        cleaned = " ".join(raw.strip().split())
        if not cleaned or len(cleaned) > 40:
            return
        key = cleaned.lower()
        if key in seen:
            return
        seen.add(key)
        terms.append(cleaned)

    add_term(facts.brand)
    add_term(facts.persona)

    # Item names and synonyms from the compiled lexicon
    lexicon = facts.data.document.get("item_lexicon", {})
    if isinstance(lexicon, Mapping):
        for phrases in lexicon.values():
            if isinstance(phrases, Iterable):
                for phrase in phrases:
                    if isinstance(phrase, str):
                        add_term(phrase)
                        if len(terms) >= _MAX_KEYTERMS - 8:
                            break
            if len(terms) >= _MAX_KEYTERMS - 8:
                break

    for common in _COMMON_COMMERCIAL_TERMS:
        if len(terms) >= _MAX_KEYTERMS:
            break
        add_term(common)

    prompt = (
        f"Phone enquiry for {facts.brand}. "
        f"Mix of Telugu, Hindi and Indian English words such as {', '.join(terms[:8])}."
    )[:_MAX_PROMPT_CHARS]
    return AsrBiasing(prompt=prompt, keyterms=tuple(terms[:_MAX_KEYTERMS]))


class AsrNormalizer:
    """Domain-anchored post-ASR repair for Indian accents and code-mixed transcripts."""

    def __init__(self, vocabulary: Iterable[str] = ()) -> None:
        # Map lowercase canonical -> original display casing for single Latin tokens >= 4 chars
        self._latin_vocab: dict[str, str] = {}
        self._skeletons: dict[str, list[str]] = {}
        for term in (*_COMMON_COMMERCIAL_TERMS, *vocabulary):
            for token in _WORD_RE.findall(term):
                if len(token) < 4:
                    continue
                low = token.lower()
                if low not in self._latin_vocab:
                    self._latin_vocab[low] = token
                    skel = _phonetic_skeleton(low)
                    self._skeletons.setdefault(skel, []).append(low)

    @classmethod
    def from_facts(cls, facts: TenantFacts) -> AsrNormalizer:
        vocab: list[str] = [facts.brand, facts.persona]
        lexicon = facts.data.document.get("item_lexicon", {})
        if isinstance(lexicon, Mapping):
            for phrases in lexicon.values():
                if isinstance(phrases, Iterable):
                    vocab.extend(p for p in phrases if isinstance(p, str))
        return cls(vocab)

    def normalize(self, text: str, language: str = "en-IN") -> NormalizedTranscript:
        del language  # Repairs preserve all scripts and use language-agnostic Indian phonetics
        original = " ".join(text.split())
        if not original or not _HAS_SPEECH_CHARS.search(original):
            return NormalizedTranscript(text="", original_text=text, repairs=(), is_unclear=True)

        # Pure punctuation/noise symbols or single stray consonant without vowels in Latin
        alpha_only = re.sub(r"[^A-Za-z\u0C00-\u0C7F\u0900-\u097F0-9]", "", original)
        if len(alpha_only) <= 1 and not alpha_only.isdigit():
            return NormalizedTranscript(text=original, original_text=text, repairs=(), is_unclear=True)

        repairs: list[str] = []

        def replace_token(match: re.Match[str]) -> str:
            token = match.group(0)
            low = token.lower()
            if low in self._latin_vocab:
                return token
            direct = _COMMON_REPAIRS.get(low)
            if direct is not None:
                if direct != token:
                    repairs.append(f"{token}->{direct}")
                return direct
            if len(low) < 4:
                return token
            skel = _phonetic_skeleton(low)
            candidates = self._skeletons.get(skel, ())
            max_dist = 1 if len(low) <= 5 else 2
            best_target: str | None = None
            best_dist = max_dist + 1
            for cand in candidates:
                dist = _edit_distance(low, cand, max_dist=max_dist)
                if dist < best_dist:
                    best_dist = dist
                    best_target = cand
            if best_target is not None:
                replacement = self._latin_vocab[best_target]
                repairs.append(f"{token}->{replacement}")
                return replacement
            return token

        repaired = _WORD_RE.sub(replace_token, original)
        return NormalizedTranscript(
            text=repaired,
            original_text=text,
            repairs=tuple(repairs),
            is_unclear=False,
        )
