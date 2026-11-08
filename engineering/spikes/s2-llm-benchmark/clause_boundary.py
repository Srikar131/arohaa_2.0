"""First-clause detection for the spoken part of a turn (Doc 02:85 as corrected by SC-056).

The boundary rules:
    * Punctuation: `. , ? ! । — ; :`
    * A conjunction after at least 6 words: kani, lekin, and, but, so, mariyu, aur, in Latin script and
      in native script (SC-143 has the model write Telugu and Hindi in native script).
    * SC-056: never split on abbreviations and numbers ("Dr. Ramesh", "10 a.m.", "₹1,500.50"), and never
      split a number from its unit or currency.

The text may still be growing while the stream is open, so a `.`, `,` or `:` at the very end of the buffer
is undecided: the next character settles it. With `final=True` the stream has ended and the end of the
text counts as a boundary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

KIND_PUNCTUATION: Final = "punctuation"
KIND_CONJUNCTION: Final = "conjunction"
KIND_END_OF_STREAM: Final = "end_of_stream"

_ALWAYS_BOUNDARY: Final = frozenset("?!।—;")
_NEEDS_CONTEXT: Final = frozenset(".,:")
_ALL_PUNCTUATION: Final = _ALWAYS_BOUNDARY | _NEEDS_CONTEXT

_MIN_WORDS_BEFORE_CONJUNCTION: Final = 6
_CONJUNCTIONS: Final = frozenset(
    {
        "kani",
        "lekin",
        "and",
        "but",
        "so",
        "mariyu",
        "aur",
        "కానీ",
        "కాని",
        "మరియు",
        "लेकिन",
        "और",
    }
)

#: Tokens that end in a period without ending a clause, compared in lower case without the final period.
_ABBREVIATIONS: Final = frozenset(
    {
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
        "no",
        "vs",
        "etc",
        "e.g",
        "i.e",
        "a.m",
        "p.m",
        "డా",
        "శ్రీ",
        "రూ",
        "डॉ",
        "डा",
        "श्री",
        "रु",
    }
)

#: A number followed by one of these stays attached to it (SC-056).
_UNIT_WORDS: Final = frozenset(
    {
        "rupees",
        "rupee",
        "rs",
        "inr",
        "minutes",
        "minute",
        "mins",
        "min",
        "hours",
        "hour",
        "hrs",
        "am",
        "pm",
        "a.m",
        "p.m",
        "రూపాయలు",
        "రూపాయి",
        "రూ",
        "నిమిషాలు",
        "గంటలు",
        "रुपये",
        "रुपए",
        "रु",
        "मिनट",
        "घंटे",
        "बजे",
    }
)

_WORD: Final = re.compile(r"\S+")
_STRIP_CHARS: Final = "\"'“”‘’()[]{}.,:;?!।—"  # noqa: RUF001 (the curly quotes are deliberate)


@dataclass(frozen=True)
class Boundary:
    """Where the first clause ends (exclusive index into the text) and which rule found it."""

    end: int
    kind: str


def _next_word(text: str, position: int) -> str:
    match = _WORD.search(text, position)
    if match is None:
        return ""
    return match.group(0).strip(_STRIP_CHARS).lower()


def _token_before(text: str, position: int) -> str:
    start = position
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    return text[start:position].lstrip(_STRIP_CHARS).lower()


def _is_digit(text: str, index: int) -> bool:
    return 0 <= index < len(text) and text[index].isdigit()


def _number_keeps_going(text: str, index: int) -> bool:
    """True when the punctuation at `index` follows a number whose unit or currency comes next."""
    return _is_digit(text, index - 1) and _next_word(text, index + 1) in _UNIT_WORDS


def _punctuation_is_boundary(text: str, index: int) -> bool:
    """Decide a `.`, `,` or `:` whose next character is known, or which ends the finished text."""
    char = text[index]
    following = text[index + 1] if index + 1 < len(text) else None
    if char == ",":
        # "1,500" and "1,50,000" keep their commas.
        if following is not None and _is_digit(text, index - 1) and following.isdigit():
            return False
        return not _number_keeps_going(text, index)
    if char == ":":
        # "10:30" keeps its colon.
        if following is not None and _is_digit(text, index - 1) and following.isdigit():
            return False
        return not _number_keeps_going(text, index)
    # The rest is a period. One followed directly by a non-space is a decimal or an abbreviation.
    if following is not None and not following.isspace():
        return False
    token = _token_before(text, index)
    if token in _ABBREVIATIONS:
        return False
    if len(token) == 1 and token.isalpha():
        # A single letter before a period is an initial ("K. Rao", or the "a" in "a.m.").
        return False
    return not _number_keeps_going(text, index)


def _first_punctuation(text: str, *, final: bool) -> tuple[int | None, bool]:
    """Returns (boundary end, undecided). `undecided` means the scan stopped at the end of a growing text."""
    for index, char in enumerate(text):
        if char not in _ALL_PUNCTUATION:
            continue
        if char in _ALWAYS_BOUNDARY:
            return index + 1, False
        if index + 1 >= len(text) and not final:
            return None, True
        if _punctuation_is_boundary(text, index):
            return index + 1, False
    return None, False


def _first_conjunction(text: str, *, final: bool) -> int | None:
    """Start of the first conjunction with at least 6 words before it, once the word is complete."""
    for word_index, match in enumerate(_WORD.finditer(text)):
        if word_index < _MIN_WORDS_BEFORE_CONJUNCTION:
            continue
        if match.end() >= len(text) and not final:
            return None
        if match.group(0).strip(_STRIP_CHARS).lower() in _CONJUNCTIONS:
            return match.start()
    return None


def find_first_clause_boundary(text: str, *, final: bool = False) -> Boundary | None:
    """Find the end of the first clause, or None if it cannot be decided yet."""
    punctuation_end, undecided = _first_punctuation(text, final=final)
    conjunction_start = _first_conjunction(text, final=final)
    if conjunction_start is not None and (punctuation_end is None or conjunction_start < punctuation_end):
        # A conjunction before an undecided punctuation mark is already settled.
        return Boundary(end=conjunction_start, kind=KIND_CONJUNCTION)
    if punctuation_end is not None:
        return Boundary(end=punctuation_end, kind=KIND_PUNCTUATION)
    if final and not undecided and text.strip():
        return Boundary(end=len(text), kind=KIND_END_OF_STREAM)
    return None
