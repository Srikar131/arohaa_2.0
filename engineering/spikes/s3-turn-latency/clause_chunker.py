"""Clause chunker for the LLM's spoken text (Doc 02 §3.2, as corrected by SC-056 and SC-225).

The orchestrator hands speech to the verifier and to TTS one clause at a time, as soon as a clause is known to
be complete. A clause ends at:

    * punctuation: `. , ? ! । — ; :`
    * a conjunction after at least 6 words of the current clause: kani, lekin, and, but, so, mariyu, aur, in
      Latin script and in native script (SC-143 has the model write Telugu and Hindi in native script).

Never split:

    * abbreviations: "Dr. Ramesh", "10 a.m.", "K. Rao", "No. 5"
    * numbers: "₹1,500.50", "1,50,000", "10:30", or a number from its unit or currency ("500, rupees")
    * number ranges: a comma, semicolon, colon, dash or conjunction between the two bounds, with or without
      a connector word ("₹4,500, to ₹6,500", "₹4,500 — ₹6,500", "₹4,500 and ₹6,500", "₹4,500 से ₹6,500", or
      the same in number words). A bound spoken alone is blocked by the verifier (SC-031, SC-225).

Numbers are found with the verifier's own `find_numbers`, so the chunker and the verifier agree on what a
number is, in every script and in number words.

A period followed by whitespace after a number is a sentence end, even in the contrived "500. rupees":
treating it otherwise would hold back every clause that ends in a price until the next token arrives. An
abbreviation such as "Rs." or "a.m." is handled separately, and a decimal or digit grouping never has a space
after the mark.

Streaming. The text grows while the LLM stream is open, so the same scan runs again after every delta and each
candidate is settled from the text after it:

    * `.` `,` `:` at the very end of the buffer are undecided: the next character settles them.
    * A mark or conjunction right after a number is undecided until the word after it is complete, because
      that word can make it a range or a unit. A word that could begin a number only with the next word to
      help (Hindi "do" alone is a verb, "do sau" is 200) waits for one more word. After the stream has
      ended, nothing waits.

Everything else depends only on text already seen, so the clauses produced do not depend on how the text was
split into deltas (tests assert this property directly).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from typing import Final

from s3_config import (
    TOKEN_NUMBER,
    TOKEN_SYMBOL,
    TOKEN_WORD,
    find_numbers,
    normalize_word,
    tokenize,
)

KIND_PUNCTUATION: Final = "punctuation"
KIND_CONJUNCTION: Final = "conjunction"
KIND_END_OF_STREAM: Final = "end_of_stream"

_HARD_PUNCTUATION: Final = frozenset("?!।")
_SOFT_PUNCTUATION: Final = frozenset(".,;:—")
_ALL_PUNCTUATION: Final = _HARD_PUNCTUATION | _SOFT_PUNCTUATION

_MIN_WORDS_BEFORE_CONJUNCTION: Final = 6
_CONJUNCTIONS: Final = frozenset(
    normalize_word(word)
    for word in ("kani", "lekin", "and", "but", "so", "mariyu", "aur", "కానీ", "కాని", "మరియు", "लेकिन", "और")
)

#: Tokens that end in a period without ending a clause, without the final period.
_ABBREVIATIONS: Final = frozenset(
    normalize_word(word)
    for word in (
        "dr",
        "mr",
        "mrs",
        "ms",
        "prof",
        "smt",
        "sri",
        "shri",
        "st",
        "rs",
        "vs",
        "etc",
        "e.g",
        "i.e",
        "a.m",
        "p.m",
        "ltd",
        "pvt",
        "inc",
        "jr",
        "sr",
        "డా",
        "శ్రీ",
        "రూ",
        "డాక్టర్",
        "डॉ",
        "डा",
        "श्री",
        "रु",
    )
)
#: Abbreviations only when a digit comes next ("No. 5"). Otherwise an ordinary word that ended a sentence.
_ABBREVIATIONS_BEFORE_DIGIT: Final = frozenset(
    normalize_word(word) for word in ("no", "nos", "ph", "tel", "mob", "ext", "నం", "नं")
)

#: A number followed by one of these stays attached to it (SC-056).
_UNIT_WORDS: Final = frozenset(
    normalize_word(word)
    for word in (
        "rupees",
        "rupee",
        "rs",
        "inr",
        "paise",
        "minutes",
        "minute",
        "mins",
        "min",
        "hours",
        "hour",
        "hrs",
        "days",
        "am",
        "pm",
        "a.m",
        "p.m",
        "రూపాయలు",
        "రూపాయి",
        "రూపాయల",
        "రూ",
        "పైసలు",
        "నిమిషాలు",
        "నిమిషాల",
        "గంటలు",
        "గంటల",
        "रुपये",
        "रुपए",
        "रुपया",
        "रु",
        "पैसे",
        "मिनट",
        "घंटे",
        "बजे",
    )
)

#: Words that can join the two bounds of a range (SC-225).
_RANGE_CONNECTORS: Final = frozenset(
    normalize_word(word)
    for word in (
        "to",
        "till",
        "until",
        "upto",
        "and",
        "or",
        "se",
        "tak",
        "aur",
        "ya",
        "nundi",
        "nunchi",
        "varaku",
        "से",
        "तक",
        "और",
        "या",
        "నుండి",
        "నుంచి",
        "వరకు",
        "మరియు",
        "లేదా",
    )
)
_CURRENCY_SIGNS: Final = frozenset({"₹"})
_DASHES: Final = frozenset({"-", "–", "—"})  # noqa: RUF001 (the en dash is deliberate)

_WORD: Final = re.compile(r"\S+")
_STRIP_CHARS: Final = "\"'“”‘’()[]{}.,:;?!।—"  # noqa: RUF001 (the curly quotes are deliberate)


@dataclass(frozen=True)
class Boundary:
    """Where a clause ends (exclusive index into the text) and which rule found it."""

    end: int
    kind: str


@dataclass(frozen=True)
class Clause:
    """One complete clause: its text without surrounding whitespace, and its offsets in the whole speech."""

    text: str
    start: int
    end: int
    kind: str


class _Decision(Enum):
    BOUNDARY = "boundary"
    NOT_BOUNDARY = "not_boundary"
    UNDECIDED = "undecided"


class _Right(Enum):
    """What comes after a candidate boundary that follows a number."""

    NUMBER = "number"
    UNIT = "unit"
    NEITHER = "neither"
    UNDECIDED = "undecided"


def _is_digit(text: str, index: int) -> bool:
    return 0 <= index < len(text) and text[index].isdigit()


@lru_cache(maxsize=4096)
def _could_begin_a_number(word: str) -> bool:
    """True when this word could begin a number once the word after it is known ("do" alone, "do sau" =
    200)."""
    probes = (f"{word} hundred", f"{word} sau", f"{word} వందలు")
    return any(number.start == 0 for probe in probes for number in find_numbers(probe))


def _word_settled(tokens: list, index: int, tail: str, *, final: bool) -> bool:
    """Whether the word at `index` can be classified from the text so far."""
    if final:
        return True
    token = tokens[index]
    if token.end >= len(tail):
        # It touches the end of a growing buffer, so it may still become a longer word.
        return False
    if index + 1 < len(tokens):
        return True
    return not _could_begin_a_number(token.norm)


def _starts_number(tokens: list, index: int, tail: str, *, final: bool) -> bool | None:
    """Whether a number starts at token `index`. None means the text so far cannot settle it."""
    if index >= len(tokens):
        return False if final else None
    token = tokens[index]
    if token.kind == TOKEN_NUMBER:
        return True
    if token.kind == TOKEN_SYMBOL:
        if token.text not in _CURRENCY_SIGNS:
            return False
        return _starts_number(tokens, index + 1, tail, final=final)
    if not _word_settled(tokens, index, tail, final=final):
        return None
    numbers = find_numbers(tail[token.start :])
    return bool(numbers) and numbers[0].start == 0


def _right_context(text: str, position: int, *, final: bool) -> _Right:
    """Classify what follows a candidate boundary at `position`: a number, a unit, or neither."""
    tail = text[position:]
    tokens = tokenize(tail)
    if not tokens:
        return _Right.NEITHER if final else _Right.UNDECIDED
    first = tokens[0]
    if first.kind == TOKEN_WORD and first.norm in _UNIT_WORDS:
        return _Right.UNIT if _word_settled(tokens, 0, tail, final=final) else _Right.UNDECIDED
    starts_number = _starts_number(tokens, 0, tail, final=final)
    if starts_number is True:
        return _Right.NUMBER
    if starts_number is None:
        return _Right.UNDECIDED
    is_connector = first.kind == TOKEN_WORD and first.norm in _RANGE_CONNECTORS
    is_dash = first.kind == TOKEN_SYMBOL and first.text in _DASHES
    if is_connector or is_dash:
        follows = _starts_number(tokens, 1, tail, final=final)
        if follows is None:
            return _Right.UNDECIDED
        return _Right.NUMBER if follows else _Right.NEITHER
    return _Right.NEITHER


def _number_ends_at(text: str, clause_start: int, position: int) -> bool:
    """True when a numeric expression ends exactly at `position`, ignoring spaces just before it."""
    end = position
    while end > clause_start and text[end - 1].isspace():
        end -= 1
    if end <= clause_start:
        return False
    segment = text[clause_start:end]
    return any(number.end == len(segment) for number in find_numbers(segment))


def _token_before(text: str, clause_start: int, position: int) -> tuple[str, int]:
    """The word ending at `position`, stripped of punctuation and normalized, and where it starts."""
    index = position
    while index > clause_start and not text[index - 1].isspace():
        index -= 1
    word = text[index:position].lstrip(_STRIP_CHARS)
    return normalize_word(word), position - len(word)


def _range_open_on_the_left(text: str, clause_start: int, position: int) -> bool:
    """True when a number, or a number and then a connector word, ends just before `position`."""
    if _number_ends_at(text, clause_start, position):
        return True
    word, word_start = _token_before(text, clause_start, position)
    return word in _RANGE_CONNECTORS and _number_ends_at(text, clause_start, word_start)


def _decide_period(
    text: str, index: int, clause_start: int, *, following: str | None, final: bool
) -> _Decision:
    """A period. A number before it does not hold it back: see the module docstring."""
    if following is not None and not following.isspace():
        # A decimal, a closed-up abbreviation or a domain-like token.
        return _Decision.NOT_BOUNDARY
    word, _ = _token_before(text, clause_start, index)
    if word in _ABBREVIATIONS:
        return _Decision.NOT_BOUNDARY
    if len(word) == 1 and word.isalpha():
        # A single letter before a period is an initial ("K. Rao").
        return _Decision.NOT_BOUNDARY
    if word in _ABBREVIATIONS_BEFORE_DIGIT:
        cursor = index + 1
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if cursor >= len(text):
            return _Decision.BOUNDARY if final else _Decision.UNDECIDED
        return _Decision.NOT_BOUNDARY if text[cursor].isdigit() else _Decision.BOUNDARY
    return _Decision.BOUNDARY


def _decide_punctuation(text: str, index: int, clause_start: int, *, final: bool) -> _Decision:
    char = text[index]
    if char in _HARD_PUNCTUATION:
        return _Decision.BOUNDARY
    following = text[index + 1] if index + 1 < len(text) else None
    if following is None and not final:
        return _Decision.UNDECIDED
    # Inside one number: "1,500", "1,50,000", "10:30", "1,500.50".
    if char in ",.:" and following is not None and following.isdigit() and _is_digit(text, index - 1):
        return _Decision.NOT_BOUNDARY
    if char == ".":
        return _decide_period(text, index, clause_start, following=following, final=final)
    # `,` `;` `:` `—`: only a number just before the mark can make it part of a number or a range.
    if not _range_open_on_the_left(text, clause_start, index):
        return _Decision.BOUNDARY
    right = _right_context(text, index + 1, final=final)
    if right is _Right.UNDECIDED:
        return _Decision.UNDECIDED
    return _Decision.NOT_BOUNDARY if right in (_Right.NUMBER, _Right.UNIT) else _Decision.BOUNDARY


def _decide_conjunction(
    text: str, clause_start: int, word_start: int, word_end: int, *, final: bool
) -> _Decision:
    """A conjunction between two numbers joins a range or a pair of amounts, so it stays inside the clause."""
    if not _number_ends_at(text, clause_start, word_start):
        return _Decision.BOUNDARY
    right = _right_context(text, word_end, final=final)
    if right is _Right.UNDECIDED:
        return _Decision.UNDECIDED
    return _Decision.NOT_BOUNDARY if right is _Right.NUMBER else _Decision.BOUNDARY


def find_first_clause_boundary(text: str, *, start: int = 0, final: bool = False) -> Boundary | None:
    """Find the end of the first clause beginning at `start`, or None if it cannot be decided yet.

    With `final=True` the stream has ended, so nothing stays undecided and the end of the text counts.
    """
    if not text[start:].strip():
        return None

    candidates: list[tuple[int, re.Match[str] | None]] = [
        (index, None) for index in range(start, len(text)) if text[index] in _ALL_PUNCTUATION
    ]
    for word_index, match in enumerate(_WORD.finditer(text, start)):
        if word_index < _MIN_WORDS_BEFORE_CONJUNCTION:
            continue
        if match.end() >= len(text) and not final:
            # A word touching the end of a growing buffer may still become a longer word.
            continue
        if normalize_word(match.group(0).strip(_STRIP_CHARS)) in _CONJUNCTIONS:
            candidates.append((match.start(), match))
    candidates.sort(key=lambda candidate: candidate[0])

    for position, match in candidates:
        if match is None:
            decision = _decide_punctuation(text, position, start, final=final)
            kind, end = KIND_PUNCTUATION, position + 1
        else:
            decision = _decide_conjunction(text, start, position, match.end(), final=final)
            kind, end = KIND_CONJUNCTION, position
        if decision is _Decision.BOUNDARY:
            return Boundary(end=end, kind=kind)
        if decision is _Decision.UNDECIDED:
            return None

    if final:
        return Boundary(end=len(text), kind=KIND_END_OF_STREAM)
    return None


class ClauseChunker:
    """Feed text deltas in order and receive each clause as soon as it is complete."""

    def __init__(self) -> None:
        self._text = ""
        self._clause_start = 0
        self._finished = False

    @property
    def pending_text(self) -> str:
        """Text not yet part of an emitted clause."""
        return self._text[self._clause_start :]

    def feed(self, delta: str) -> list[Clause]:
        """Add a delta and return every clause that it completed."""
        if self._finished:
            raise RuntimeError("the chunker has already finished")
        self._text += delta
        return self._drain(final=False)

    def finish(self) -> list[Clause]:
        """Declare the stream over and return what is left. Safe to call twice."""
        if self._finished:
            return []
        self._finished = True
        return self._drain(final=True)

    def _drain(self, *, final: bool) -> list[Clause]:
        clauses: list[Clause] = []
        while True:
            boundary = find_first_clause_boundary(self._text, start=self._clause_start, final=final)
            if boundary is None:
                return clauses
            raw = self._text[self._clause_start : boundary.end]
            text = raw.strip()
            if text:
                clause_start = self._clause_start + (len(raw) - len(raw.lstrip()))
                clauses.append(
                    Clause(text=text, start=clause_start, end=clause_start + len(text), kind=boundary.kind)
                )
            self._clause_start = boundary.end
