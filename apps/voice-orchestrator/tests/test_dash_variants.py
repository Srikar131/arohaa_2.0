"""An en dash behaves exactly like a hyphen wherever a hyphen joins words.

The speech path must read "home visit" joined by an en dash as a restricted
phrase, and "twenty five" joined by one as a single number. The en dash is built
with ``chr`` so the character cannot be lost or respelled when this file is edited.
"""

from __future__ import annotations

import pytest
from pipeline.number_normalizer import NumberKind, find_numbers, tokenize
from pipeline.restricted_lexicon import RestrictedCategory, find_restricted_mentions

EN_DASH = chr(0x2013)


def _summary(text: str) -> list[tuple[object, ...]]:
    return [(e.kind, e.value, e.start, e.end, e.detail) for e in find_numbers(text)]


def test_an_en_dash_joins_a_compound_number() -> None:
    expressions = find_numbers(f"twenty{EN_DASH}five rupees")
    assert len(expressions) == 1
    assert expressions[0].kind is NumberKind.CURRENCY
    assert expressions[0].value == 25


@pytest.mark.parametrize(
    "text",
    [
        "twenty-five rupees",
        "one-hundred rupees",
        "do-teen sau rupees",
        "paanch-saat minute",
        "ten-fifteen minutes",
    ],
)
def test_numbers_read_the_same_with_an_en_dash_as_with_a_hyphen(text: str) -> None:
    assert _summary(text.replace("-", EN_DASH)) == _summary(text), text


@pytest.mark.parametrize(
    ("words", "category"),
    [
        ("home visit", RestrictedCategory.HOME_VISIT),
        ("cash less", RestrictedCategory.INSURANCE),
        ("no charge", RestrictedCategory.FREE),
    ],
)
@pytest.mark.parametrize("joiner", ["-", EN_DASH], ids=["hyphen", "en-dash"])
def test_a_restricted_phrase_is_found_across_either_dash(
    words: str, category: RestrictedCategory, joiner: str
) -> None:
    text = words.replace(" ", joiner)
    mentions = find_restricted_mentions(tokenize(text), text)
    assert [m.category for m in mentions] == [category], text
