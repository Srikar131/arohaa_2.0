"""One-line owner summary and masked caller number for WhatsApp cards (FR-13).

Contract: ``packages/shared-schemas/json/whatsapp-cards.v1.json`` (``MaskedSummaryLine`` and
``MaskedPhone``). FR-13 allows no audio, transcript, caller name or full phone number in what goes
to the owner's WhatsApp, because that line leaves India when WhatsApp goes live (SC-212). The
schema cannot enforce content, so this builder does.

How a candidate line is judged. A line is sent only if it can be shown to be safe. Everything is
checked on the canonical text that would actually be sent:

1. Canonical form: NFKC, invisible characters removed, whitespace collapsed to single spaces, so
   nothing can hide between characters. Only Latin, Devanagari and Telugu are accepted.
2. Digits in any script: runs of five or more digits (phone, Aadhaar, card, account numbers),
   a per-line digit budget, PAN and PAN-like shapes, and tokens mixing letters and digits.
3. Digits written as words in English, Hindi and Telugu, native or Roman, in any mix of scripts,
   counted with the digits they stand for.
4. A word next to any digit that names an identifier (OTP, PIN, card, Aadhaar, phone) is refused.
5. Names. A list of names can never be complete, so names are not looked for. Every word must
   instead come from a closed vocabulary of ordinary words, or from the tenant's own Fact-Graph
   terms, and capitalised words are treated as possible proper nouns unless known safe.

A line that fails any check is never edited and sent. It is replaced whole by a generic line
built from the structured intent, which contains no caller data at all. The owner still reaches
the full text through ``detail_url`` in the India-hosted app.

The result carries reason codes for metrics. They never contain caller data, so they are safe to
log. The module has no third-party dependencies and performs no I/O.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from compliance.number_words import DIGIT_MULTIPLIERS, digit_yield
from compliance.summary_vocabulary import (
    ALLOWED_WORDS,
    CAPITALISED_ANYWHERE,
    IDENTIFIER_CONTEXT,
    NAME_CUES,
    SENTENCE_STARTERS,
    SPELLED_DIGIT_CONNECTORS,
    SUFFIX_MIN_STEM_CHARS,
    TELUGU_NATIVE_SUFFIXES,
    TELUGU_ROMAN_SUFFIXES,
    canon_word,
)

__all__ = [
    "MASKED_PHONE_PATTERN",
    "SUMMARY_LANGUAGES",
    "SUMMARY_LINE_MAX_CHARS",
    "SUMMARY_LINE_PATTERN",
    "WITHHELD_CALLER",
    "CallerNotMaskableError",
    "OwnerSummary",
    "SummaryIntent",
    "SummaryRejection",
    "build_owner_summary",
    "generic_lines",
    "is_valid_masked_phone",
    "is_valid_summary_line",
    "mask_caller_number",
]

# These three mirror the contract. A test compares them with the JSON file.
SUMMARY_LINE_MAX_CHARS = 160
SUMMARY_LINE_PATTERN = r"^[^\n\r]+$"
MASKED_PHONE_PATTERN = r"^(\+91 XXXXX XXX[0-9]{2}|\+[1-9][0-9]{0,2} X{4,12}[0-9]{2}|WITHHELD)$"
# The contract's value for a caller whose number the network hides (SC-231).
WITHHELD_CALLER = "WITHHELD"

_SUMMARY_LINE_RE = re.compile(SUMMARY_LINE_PATTERN)
_MASKED_PHONE_RE = re.compile(MASKED_PHONE_PATTERN)
_E164_RE = re.compile(r"\+[1-9][0-9]{7,14}")

# How many digits to show as the country code of a foreign number. Every assigned E.164 country
# code that is not listed here has three digits. Source: ITU, "List of Recommendation ITU-T E.164
# assigned country codes", Annex to Operational Bulletin 1114 (15.XII.2016), downloaded and read on
# 2026-11-09 from https://www.itu.int/dms_pub/itu-t/opb/sp/T-SP-E.164D-2016-PDF-E.pdf . The list
# changes rarely, and only by adding three-digit codes. Getting a split wrong shows at most one
# digit of the national number; it can never show more than the last two.
_ONE_DIGIT_COUNTRY_CODES = frozenset({"1", "7"})
_TWO_DIGIT_COUNTRY_CODES = frozenset(
    {
        "20", "27", "30", "31", "32", "33", "34", "36", "39", "40", "41", "43", "44", "45", "46", "47",
        "48", "49", "51", "52", "53", "54", "55", "56", "57", "58", "60", "61", "62", "63", "64", "65",
        "66", "81", "82", "84", "86", "90", "91", "92", "93", "94", "95", "98",
    }
)  # fmt: skip
# Fixed, so the mask does not reveal how long the number is. Matches the contract's example form.
_FOREIGN_MASK_X_COUNT = 8

# A run of this many digits or more cannot be a price, time or count in a one-line summary.
_LONG_RUN_DIGITS = 5
# The most digits a line may hold in total, whether written as digits or as number words.
_DIGIT_BUDGET = 6
# Digits, or number words worth digits, in a row at or above this count are a read-out.
_SPELLED_RUN_DIGITS = 5
# Numbers read aloud digit by digit arrive in groups of one or two.
_READOUT_GROUP_MAX_DIGITS = 2
# Small words that can be slipped between digits without ending a read-out.
_DIGIT_FILLER_WORDS = frozenset({"a", "an", "the", "of"})

SUMMARY_LANGUAGES: tuple[str, ...] = ("en-IN", "hi-IN", "te-IN")


class SummaryIntent(StrEnum):
    """Why the card is being sent. Selects the generic line."""

    GENERAL = "GENERAL"
    UNVERIFIED_QUESTION = "UNVERIFIED_QUESTION"
    OWNER_EXCEPTION = "OWNER_EXCEPTION"
    CALLBACK_REQUESTED = "CALLBACK_REQUESTED"
    COMPLAINT = "COMPLAINT"
    CALL_SUMMARY = "CALL_SUMMARY"


class SummaryRejection(StrEnum):
    """Why a candidate line was refused. Codes only, never caller data."""

    NO_CANDIDATE = "NO_CANDIDATE"
    NOT_TEXT = "NOT_TEXT"
    EMPTY = "EMPTY"
    TOO_LONG = "TOO_LONG"
    UNSUPPORTED_CHARACTER = "UNSUPPORTED_CHARACTER"
    AADHAAR_PATTERN = "AADHAAR_PATTERN"
    CARD_PATTERN = "CARD_PATTERN"
    PHONE_PATTERN = "PHONE_PATTERN"
    PAN_PATTERN = "PAN_PATTERN"
    LONG_DIGIT_RUN = "LONG_DIGIT_RUN"
    DIGIT_BUDGET = "DIGIT_BUDGET"
    SPELLED_DIGITS = "SPELLED_DIGITS"
    ALPHANUMERIC_ID = "ALPHANUMERIC_ID"
    IDENTIFIER_CONTEXT = "IDENTIFIER_CONTEXT"
    NAME_CUE = "NAME_CUE"
    KNOWN_PII = "KNOWN_PII"
    POSSIBLE_PROPER_NOUN = "POSSIBLE_PROPER_NOUN"
    UNAPPROVED_WORD = "UNAPPROVED_WORD"


class CallerNotMaskableError(ValueError):
    """A caller number is present but is not valid E.164, so no masked form can be made.

    This is a data fault, not a withheld caller. The error is raised instead of inventing digits
    or calling the caller withheld. The message holds no caller data, so it is safe to log.
    """

    def __init__(self) -> None:
        super().__init__("caller number is not a valid international number")


@dataclass(frozen=True, slots=True)
class OwnerSummary:
    """The line to send, whether it is the generic line, and why."""

    summary_line: str
    is_generic: bool
    reasons: tuple[str, ...]


_GENERIC_LINES: dict[str, dict[SummaryIntent, str]] = {
    "en-IN": {
        SummaryIntent.GENERAL: "A caller needs your help. Open Arohha to see the details.",
        SummaryIntent.UNVERIFIED_QUESTION: (
            "A caller asked something your AI could not confirm. Open Arohha to reply."
        ),
        SummaryIntent.OWNER_EXCEPTION: "A caller is asking for a special exception. Open Arohha to decide.",
        SummaryIntent.CALLBACK_REQUESTED: "A caller asked for a call back. Open Arohha to see the details.",
        SummaryIntent.COMPLAINT: "A caller raised a complaint. Open Arohha to see the details.",
        SummaryIntent.CALL_SUMMARY: "A call just ended. Open Arohha to see the summary.",
    },
    "hi-IN": {
        SummaryIntent.GENERAL: "एक कॉलर को आपकी मदद चाहिए। जानकारी के लिए Arohha खोलें।",
        SummaryIntent.UNVERIFIED_QUESTION: (
            "एक कॉलर ने ऐसा सवाल पूछा जिसकी पुष्टि AI नहीं कर सका। जवाब देने के लिए Arohha खोलें।"
        ),
        SummaryIntent.OWNER_EXCEPTION: "एक कॉलर को विशेष अनुमति चाहिए। निर्णय के लिए Arohha खोलें।",
        SummaryIntent.CALLBACK_REQUESTED: "एक कॉलर ने वापस कॉल करने को कहा है। जानकारी के लिए Arohha खोलें।",
        SummaryIntent.COMPLAINT: "एक कॉलर ने शिकायत की है। जानकारी के लिए Arohha खोलें।",
        SummaryIntent.CALL_SUMMARY: "एक कॉल समाप्त हुई। सारांश के लिए Arohha खोलें।",
    },
    "te-IN": {
        SummaryIntent.GENERAL: "ఒక కాలర్ మీ సహాయం కోరుతున్నారు. వివరాల కోసం Arohha తెరవండి.",
        SummaryIntent.UNVERIFIED_QUESTION: ("ఒక కాలర్ అడిగిన ప్రశ్నను AI నిర్ధారించలేకపోయింది. సమాధానం ఇవ్వడానికి Arohha తెరవండి."),
        SummaryIntent.OWNER_EXCEPTION: "ఒక కాలర్ ప్రత్యేక అనుమతి కోరుతున్నారు. నిర్ణయం కోసం Arohha తెరవండి.",
        SummaryIntent.CALLBACK_REQUESTED: "ఒక కాలర్ తిరిగి కాల్ చేయమని అడిగారు. వివరాల కోసం Arohha తెరవండి.",
        SummaryIntent.COMPLAINT: "ఒక కాలర్ ఫిర్యాదు చేశారు. వివరాల కోసం Arohha తెరవండి.",
        SummaryIntent.CALL_SUMMARY: "ఒక కాల్ ముగిసింది. సారాంశం కోసం Arohha తెరవండి.",
    },
}

_TOPIC_LINES: dict[str, str] = {
    "en-IN": "A caller asked about {topic}. Open Arohha to reply.",
    "hi-IN": "एक कॉलर ने {topic} के बारे में पूछा। जवाब देने के लिए Arohha खोलें।",
    "te-IN": "ఒక కాలర్ {topic} గురించి అడిగారు. సమాధానం ఇవ్వడానికి Arohha తెరవండి.",
}

_LAST_RESORT_LINE = _GENERIC_LINES["en-IN"][SummaryIntent.GENERAL]

# Written with chr() so the source shows the exact code points rather than look-alike glyphs.
_RUPEE_SIGN = chr(0x20B9)
_DANDAS = chr(0x0964) + chr(0x0965)
_DEVANAGARI_BLOCK = f"{chr(0x0900)}-{chr(0x097F)}"
_DEVANAGARI_LETTERS = f"{chr(0x0900)}-{chr(0x0963)}{chr(0x0970)}-{chr(0x097F)}"
_TELUGU_LETTERS = f"{chr(0x0C00)}-{chr(0x0C63)}"
_TELUGU_LETTERS_AND_DIGITS = f"{_TELUGU_LETTERS}{chr(0x0C66)}-{chr(0x0C6F)}"

# Curly quotes and dashes are mapped to plain ones so the line we check is the line we send.
_PUNCTUATION_MAP = str.maketrans(
    {
        chr(0x2018): "'",
        chr(0x2019): "'",
        chr(0x201C): '"',
        chr(0x201D): '"',
        chr(0x2010): "-",
        chr(0x2011): "-",
        chr(0x2012): "-",
        chr(0x2013): "-",
        chr(0x2014): "-",
        chr(0x2015): "-",
    }
)

# Everything the sent line may contain: ASCII letters and digits, plain punctuation, the rupee
# sign, and the Devanagari and Telugu letters, signs, digits and dandas. WhatsApp's formatting
# marks (*, _, ~), @, other scripts and other digit systems fall outside this set on purpose.
_DISALLOWED_CHARACTER_RE = re.compile(
    rf"[^A-Za-z0-9 .,?!':;()/&%+\"\-{_RUPEE_SIGN}{_DEVANAGARI_BLOCK}{_TELUGU_LETTERS_AND_DIGITS}]"
)

_DIGIT_RUN_RE = re.compile(r"[0-9](?:[ .,:;()/+\-]{0,3}[0-9])*")
_PAN_RE = re.compile(r"(?<![a-z0-9])[a-z]{5}[ .\-/]{0,2}[0-9]{4}[ .\-/]{0,2}[a-z](?![a-z0-9])")
_ALLOWED_ALNUM_SHAPE_RE = re.compile(r"[0-9]{1,2}(?:am|pm|st|nd|rd|th|bhk)|rs[0-9]{1,4}")
_TOKEN_RE = re.compile(rf"[A-Za-z0-9]+(?:['\-][A-Za-z0-9]+)*|[{_DEVANAGARI_LETTERS}]+|[{_TELUGU_LETTERS}]+")
_SENTENCE_ENDINGS = frozenset(f".?!:;{_DANDAS}")
_SPACE_CATEGORIES = frozenset({"Cc", "Zs", "Zl", "Zp"})

_TERM_MAX_CHARS = 80
# Longer input cannot be a one-line summary, so it is refused before any work is done on it.
_MAX_CANDIDATE_CHARS = 2000

# Verhoeff multiplication and permutation tables, as published for the Aadhaar check digit.
_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


@dataclass(frozen=True, slots=True)
class _Token:
    text: str
    norm: str
    start: int

    @property
    def digit_count(self) -> int:
        return sum(char.isdigit() for char in self.text)

    @property
    def has_letter(self) -> bool:
        return any(char.isalpha() for char in self.text)


@dataclass(frozen=True, slots=True)
class _Rules:
    terms_by_first_word: dict[str, tuple[tuple[str, ...], ...]]
    known_tokens: frozenset[str]
    known_digit_strings: tuple[str, ...]


def is_valid_summary_line(line: object) -> bool:
    """True if ``line`` satisfies the contract's ``MaskedSummaryLine``."""
    return (
        isinstance(line, str)
        and 1 <= len(line) <= SUMMARY_LINE_MAX_CHARS
        and _SUMMARY_LINE_RE.fullmatch(line) is not None
    )


def is_valid_masked_phone(value: object) -> bool:
    """True if ``value`` satisfies the contract's ``MaskedPhone``."""
    return isinstance(value, str) and _MASKED_PHONE_RE.fullmatch(value) is not None


def generic_lines() -> tuple[str, ...]:
    """Every generic line, for tests and for the template review with a native speaker."""
    return tuple(line for by_intent in _GENERIC_LINES.values() for line in by_intent.values())


def mask_caller_number(caller_e164: object) -> str:
    """Return the contract's masked form of a caller number (SC-231).

    An Indian number becomes ``+91 XXXXX XXX23``, a foreign one ``+1 XXXXXXXX23``, always showing the
    last two digits only, and a missing number becomes ``WITHHELD``. A value that is present but is
    not E.164 raises ``CallerNotMaskableError``, because that is bad data and not a withheld caller.
    """
    if caller_e164 is None or caller_e164 == "":
        return WITHHELD_CALLER
    if not isinstance(caller_e164, str) or _E164_RE.fullmatch(caller_e164) is None:
        raise CallerNotMaskableError
    digits = caller_e164[1:]
    if digits.startswith("91"):
        masked = f"+91 XXXXX XXX{digits[-2:]}"
    else:
        masked = f"+{_country_code(digits)} {'X' * _FOREIGN_MASK_X_COUNT}{digits[-2:]}"
    if not is_valid_masked_phone(masked):
        raise CallerNotMaskableError
    return masked


def _country_code(digits: str) -> str:
    """The E.164 country code at the start of ``digits``, using the ITU's code lengths."""
    if digits[0] in _ONE_DIGIT_COUNTRY_CODES:
        return digits[0]
    if digits[:2] in _TWO_DIGIT_COUNTRY_CODES:
        return digits[:2]
    return digits[:3]


def build_owner_summary(
    candidate: object,
    *,
    intent: SummaryIntent | str | None = None,
    topic: object = None,
    language: str = "en-IN",
    business_terms: Iterable[object] | str | None = (),
    known_pii: Iterable[object] | str | None = (),
) -> OwnerSummary:
    """Return the line to send: the candidate if it is provably safe, otherwise a generic line.

    ``candidate`` is the proposed one-liner, usually written by the LLM from the structured
    extraction. ``business_terms`` are the tenant's own Fact-Graph item and policy names, which may
    appear in the line as whole phrases. ``known_pii`` holds any caller name or number already known
    for this call; those values are refused wherever they occur, including inside a tenant's term.
    ``topic`` must be one of ``business_terms``; it fills the generic line ("A caller asked about X").
    """
    rules = _compile_rules(business_terms, known_pii)
    reasons: list[SummaryRejection]
    if candidate is None:
        reasons = [SummaryRejection.NO_CANDIDATE]
    elif not isinstance(candidate, str):
        reasons = [SummaryRejection.NOT_TEXT]
    else:
        canonical, reasons = _inspect(candidate, rules)
        if not reasons and is_valid_summary_line(canonical):
            return OwnerSummary(summary_line=canonical, is_generic=False, reasons=())
    line = _fallback_line(_coerce_intent(intent), language, topic, rules)
    return OwnerSummary(summary_line=line, is_generic=True, reasons=tuple(reason.value for reason in reasons))


def _coerce_intent(intent: SummaryIntent | str | None) -> SummaryIntent:
    if isinstance(intent, SummaryIntent):
        return intent
    if isinstance(intent, str):
        try:
            return SummaryIntent[intent.strip().upper()]
        except KeyError:
            return SummaryIntent.GENERAL
    return SummaryIntent.GENERAL


def _fallback_line(intent: SummaryIntent, language: str, topic: object, rules: _Rules) -> str:
    selected = language if language in _GENERIC_LINES else "en-IN"
    cleaned = _approved_topic(topic, rules)
    if cleaned is not None:
        line = _TOPIC_LINES[selected].format(topic=cleaned)
        if is_valid_summary_line(line):
            return line
    line = _GENERIC_LINES[selected][intent]
    return line if is_valid_summary_line(line) else _LAST_RESORT_LINE


def _approved_topic(topic: object, rules: _Rules) -> str | None:
    """Return the topic text to display, or None if it is not one of the tenant's own terms."""
    if not isinstance(topic, str):
        return None
    canonical = _canonicalize(topic)
    folded = _fold_digits(canonical)
    if len(canonical) > _TERM_MAX_CHARS or _DISALLOWED_CHARACTER_RE.search(canonical):
        return None
    tokens = tuple(token.norm for token in _tokenize(folded))
    if not tokens or tokens not in rules.terms_by_first_word.get(tokens[0], ()):
        return None
    return canonical


def _canonicalize(text: str) -> str:
    """Return the exact text a line would be sent as."""
    kept: list[str] = []
    for char in unicodedata.normalize("NFKC", text):
        category = unicodedata.category(char)
        if category == "Cf":
            continue
        kept.append(" " if category in _SPACE_CATEGORIES else char)
    return " ".join("".join(kept).translate(_PUNCTUATION_MAP).split())


def _fold_digits(text: str) -> str:
    """Map digits of every script to ASCII for checking. Each digit stays one character."""
    return "".join(str(int(char)) if char.isdecimal() else char for char in text)


def _tokenize(folded: str) -> list[_Token]:
    return [
        _Token(text=match.group(), norm=canon_word(match.group()), start=match.start())
        for match in _TOKEN_RE.finditer(folded)
    ]


def _as_values(values: Iterable[object] | str | None) -> Iterable[object]:
    """A lone string is one value, not an iterable of characters. None means no values."""
    if values is None:
        return ()
    return (values,) if isinstance(values, str) else values


def _compile_rules(
    business_terms: Iterable[object] | str | None, known_pii: Iterable[object] | str | None
) -> _Rules:
    known_tokens: set[str] = set()
    known_digits: set[str] = set()
    for value in _as_values(known_pii):
        if not isinstance(value, str):
            continue
        folded = _fold_digits(_canonicalize(value))
        digits = "".join(char for char in folded if char.isdigit())
        if len(digits) >= 4:
            known_digits.add(digits)
        known_tokens.update(
            token.norm for token in _tokenize(folded) if len(token.norm) >= 3 and not token.digit_count
        )

    terms_by_first_word: dict[str, set[tuple[str, ...]]] = {}
    for term in _as_values(business_terms):
        words = _term_words(term, known_tokens, tuple(known_digits))
        if words is not None:
            terms_by_first_word.setdefault(words[0], set()).add(words)

    return _Rules(
        terms_by_first_word={
            first: tuple(sorted(terms, key=len, reverse=True)) for first, terms in terms_by_first_word.items()
        },
        known_tokens=frozenset(known_tokens),
        known_digit_strings=tuple(known_digits),
    )


def _term_words(
    term: object, known_tokens: set[str], known_digit_strings: tuple[str, ...]
) -> tuple[str, ...] | None:
    """Return a tenant term's word sequence, or None if the term cannot be trusted in a line."""
    if not isinstance(term, str):
        return None
    canonical = _canonicalize(term)
    folded = _fold_digits(canonical)
    if not canonical or len(canonical) > _TERM_MAX_CHARS or _DISALLOWED_CHARACTER_RE.search(canonical):
        return None
    if _digit_pattern_reasons(folded):
        return None
    tokens = _tokenize(folded)
    if not tokens or _numeric_reasons(tokens):
        return None
    if any(token.norm in known_tokens for token in tokens):
        return None
    if _contains_known_digits(folded, known_digit_strings):
        return None
    if any(token.digit_count and token.has_letter and not _is_allowed_alnum(token.norm) for token in tokens):
        return None
    return tuple(token.norm for token in tokens)


def _inspect(candidate: str, rules: _Rules) -> tuple[str, list[SummaryRejection]]:
    if len(candidate) > _MAX_CANDIDATE_CHARS:
        return "", [SummaryRejection.TOO_LONG]
    canonical = _canonicalize(candidate)
    if not canonical:
        return canonical, [SummaryRejection.EMPTY]
    folded = _fold_digits(canonical)
    reasons: list[SummaryRejection] = []
    if len(canonical) > SUMMARY_LINE_MAX_CHARS:
        reasons.append(SummaryRejection.TOO_LONG)
    if _DISALLOWED_CHARACTER_RE.search(canonical):
        reasons.append(SummaryRejection.UNSUPPORTED_CHARACTER)
    reasons.extend(_digit_pattern_reasons(folded))
    tokens = _tokenize(folded)
    if not any(token.has_letter for token in tokens):
        reasons.append(SummaryRejection.EMPTY)
    reasons.extend(_numeric_reasons(tokens))
    reasons.extend(_word_reasons(tokens, folded, rules))
    return canonical, list(dict.fromkeys(reasons))


def _digit_pattern_reasons(folded: str) -> list[SummaryRejection]:
    reasons: list[SummaryRejection] = []
    for match in _DIGIT_RUN_RE.finditer(folded):
        digits = "".join(char for char in match.group() if char.isdigit())
        if len(digits) >= _LONG_RUN_DIGITS:
            reasons.append(_classify_digit_run(digits))
    if _PAN_RE.search(folded.casefold()):
        reasons.append(SummaryRejection.PAN_PATTERN)
    return reasons


def _classify_digit_run(digits: str) -> SummaryRejection:
    if len(digits) == 12 and digits[0] in "23456789" and _verhoeff_valid(digits):
        return SummaryRejection.AADHAAR_PATTERN
    if 13 <= len(digits) <= 19 and _luhn_valid(digits):
        return SummaryRejection.CARD_PATTERN
    if len(digits) == 10 and digits[0] in "6789":
        return SummaryRejection.PHONE_PATTERN
    if len(digits) == 11 and digits[0] == "0" and digits[1] in "6789":
        return SummaryRejection.PHONE_PATTERN
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return SummaryRejection.PHONE_PATTERN
    return SummaryRejection.LONG_DIGIT_RUN


def _verhoeff_valid(digits: str) -> bool:
    checksum = 0
    for position, char in enumerate(reversed(digits)):
        checksum = _VERHOEFF_D[checksum][_VERHOEFF_P[position % 8][int(char)]]
    return checksum == 0


def _luhn_valid(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2 == 1:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _numeric_reasons(tokens: list[_Token]) -> list[SummaryRejection]:
    """Count digits and number words together, so a mix cannot slip between the two checks."""
    reasons: list[SummaryRejection] = []
    run = 0
    longest_run = 0
    total = 0
    multiplier = 1
    for part in _number_parts(tokens):
        if part in DIGIT_MULTIPLIERS:
            multiplier = DIGIT_MULTIPLIERS[part]
            continue
        value = _part_value(part)
        if value is None:
            if part in SPELLED_DIGIT_CONNECTORS or part in _DIGIT_FILLER_WORDS:
                continue
            run = 0
            multiplier = 1
            continue
        if sum(char.isdigit() for char in part) > _READOUT_GROUP_MAX_DIGITS:
            # A written number such as 500 is a quantity, so it is not counted as part of a read-out.
            # It still counts towards the line's digit budget.
            total += value
            run = 0
            multiplier = 1
            continue
        value *= multiplier
        multiplier = 1
        run += value
        total += value
        longest_run = max(longest_run, run)
    if longest_run >= _SPELLED_RUN_DIGITS:
        reasons.append(SummaryRejection.SPELLED_DIGITS)
    if total > _DIGIT_BUDGET:
        reasons.append(SummaryRejection.DIGIT_BUDGET)
    return reasons


def _number_parts(tokens: list[_Token]) -> list[str]:
    """Split hyphenated tokens, so "nine-eight-four" counts as three digits."""
    parts: list[str] = []
    for token in tokens:
        if "-" in token.norm and not token.digit_count:
            parts.extend(part for part in token.norm.split("-") if part)
        else:
            parts.append(token.norm)
    return parts


def _part_value(part: str) -> int | None:
    digits = sum(char.isdigit() for char in part)
    return digits if digits else digit_yield(part)


def _word_reasons(tokens: list[_Token], folded: str, rules: _Rules) -> list[SummaryRejection]:
    reasons: list[SummaryRejection] = []
    approved = _approved_indexes(tokens, rules)
    numeric_present = False
    for index, token in enumerate(tokens):
        if token.digit_count:
            numeric_present = True
            if token.has_letter and not _is_allowed_alnum(token.norm):
                reasons.append(SummaryRejection.ALPHANUMERIC_ID)
            continue
        if digit_yield(token.norm) is not None and token.norm not in ALLOWED_WORDS:
            numeric_present = True
        if token.norm in rules.known_tokens:
            reasons.append(SummaryRejection.KNOWN_PII)
            continue
        if index in approved:
            continue
        if token.norm in NAME_CUES:
            reasons.append(SummaryRejection.NAME_CUE)
            continue
        if not _in_vocabulary(token.norm):
            reasons.append(SummaryRejection.UNAPPROVED_WORD)
            continue
        if _is_capitalised_and_unsafe(token, folded):
            reasons.append(SummaryRejection.POSSIBLE_PROPER_NOUN)
    if _contains_known_digits(folded, rules.known_digit_strings):
        reasons.append(SummaryRejection.KNOWN_PII)
    if numeric_present and any(token.norm in IDENTIFIER_CONTEXT for token in tokens):
        reasons.append(SummaryRejection.IDENTIFIER_CONTEXT)
    return reasons


def _approved_indexes(tokens: list[_Token], rules: _Rules) -> set[int]:
    approved: set[int] = set()
    index = 0
    while index < len(tokens):
        matched = False
        for term in rules.terms_by_first_word.get(tokens[index].norm, ()):
            end = index + len(term)
            if tuple(token.norm for token in tokens[index:end]) == term:
                approved.update(range(index, end))
                index = end
                matched = True
                break
        if not matched:
            index += 1
    return approved


def _in_vocabulary(norm: str) -> bool:
    if norm in ALLOWED_WORDS:
        return True
    base = norm[:-2] if norm.endswith("'s") else norm
    if base in ALLOWED_WORDS:
        return True
    suffixes = TELUGU_ROMAN_SUFFIXES if base.isascii() else TELUGU_NATIVE_SUFFIXES
    for suffix in suffixes:
        if (
            base.endswith(suffix)
            and len(base) - len(suffix) >= SUFFIX_MIN_STEM_CHARS
            and base[: -len(suffix)] in ALLOWED_WORDS
        ):
            return True
    if "-" in base:
        return all(part and _in_vocabulary(part) for part in base.split("-"))
    return False


def _is_capitalised_and_unsafe(token: _Token, folded: str) -> bool:
    """A capital letter may mark a name. Only known-safe capitalised words are let through."""
    if token.text == token.text.casefold() or token.norm in CAPITALISED_ANYWHERE:
        return False
    return not (
        token.text == token.text.capitalize()
        and _is_sentence_initial(token, folded)
        and token.norm in SENTENCE_STARTERS
    )


def _is_sentence_initial(token: _Token, folded: str) -> bool:
    before = folded[: token.start].rstrip()
    return not before or before[-1] in _SENTENCE_ENDINGS


def _is_allowed_alnum(norm: str) -> bool:
    return all(
        part.isdigit() or _ALLOWED_ALNUM_SHAPE_RE.fullmatch(part) is not None for part in norm.split("-")
    )


def _contains_known_digits(folded: str, known_digit_strings: tuple[str, ...]) -> bool:
    if not known_digit_strings:
        return False
    line_digits = "".join(char for char in folded if char.isdigit())
    return any(
        known[start : start + 4] in line_digits
        for known in known_digit_strings
        for start in range(len(known) - 3)
    )
