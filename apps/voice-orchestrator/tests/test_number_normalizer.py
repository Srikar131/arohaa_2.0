"""Number-normalizer tests: the hand-checked table, the property test and the
fail-closed cases (acceptance test 2 and brief rule 3)."""

from __future__ import annotations

from fractions import Fraction

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pipeline.number_normalizer import NumberExpression, NumberKind, find_numbers, is_near_miss, tokenize

from tests.number_cases import EN, FAIL_CLOSED_CASES, HI, HINGLISH, NUMBER_CASES, TE, TENGLISH
from tests.number_renderers import en_words, hi_native_words, hi_roman_words, te_native_words, te_roman_words


def _single(text: str) -> NumberExpression:
    expressions = find_numbers(text)
    assert len(expressions) == 1, f"{text!r} produced {expressions}"
    return expressions[0]


@pytest.mark.parametrize(
    ("mode", "text", "value", "kind"),
    NUMBER_CASES,
    ids=[f"{i}-{mode}" for i, (mode, *_rest) in enumerate(NUMBER_CASES)],
)
def test_hand_checked_table(mode: str, text: str, value: object, kind: str) -> None:
    expression = _single(text)
    assert expression.kind.value == kind, f"{text!r}: {expression}"
    assert expression.value == value, f"{text!r}: {expression}"
    assert expression.text.strip() != ""
    assert 0 <= expression.start < expression.end <= len(text)


def test_table_size_and_modes() -> None:
    assert len(NUMBER_CASES) >= 300
    modes = {mode for mode, *_rest in NUMBER_CASES}
    assert modes == {EN, HI, TE, HINGLISH, TENGLISH}
    per_mode = {mode: sum(1 for m, *_ in NUMBER_CASES if m == mode) for mode in modes}
    assert min(per_mode.values()) >= 60, per_mode


@pytest.mark.parametrize(
    "example",
    [
        "five hundred",
        "twenty-four hundred",
        "paanch sau",
        "pandrah sau",
        "dedh hazaar",
        "dhai hazaar",
        "saadhe teen sau",
        "sava do sau",
        "paune teen sau",
        "aidu vandalu",
        "rendu vela naluguvandala",
    ],
)
def test_brief_rule_2_examples_are_in_the_table(example: str) -> None:
    assert example in {text for _mode, text, _value, _kind in NUMBER_CASES}, example


def test_lakh_and_crore_examples() -> None:
    assert _single("one lakh").value == 100000
    assert _single("ek lakh").value == 100000
    assert _single("oka laksha").value == 100000
    assert _single("two crore").value == 20_000_000
    assert _single("do crore").value == 20_000_000
    assert _single("rendu kotlu").value == 20_000_000


# ---------------------------------------------------------------------------
# Property test: 0 to 99,99,999 rendered in words
# ---------------------------------------------------------------------------

_INTEGERS = st.integers(min_value=0, max_value=9_999_999)


@settings(max_examples=400, deadline=None)
@given(_INTEGERS)
def test_property_en_words_recovered(n: int) -> None:
    text = f"{en_words(n)} rupees"
    expression = _single(text)
    assert expression.kind is NumberKind.CURRENCY, text
    assert expression.value == n, text


@settings(max_examples=400, deadline=None)
@given(_INTEGERS)
def test_property_hi_native_words_recovered(n: int) -> None:
    text = f"{hi_native_words(n)} रुपये"
    expression = _single(text)
    assert expression.kind is NumberKind.CURRENCY, text
    assert expression.value == n, text


@settings(max_examples=400, deadline=None)
@given(_INTEGERS)
def test_property_hi_roman_words_recovered(n: int) -> None:
    text = f"{hi_roman_words(n)} rupaye"
    expression = _single(text)
    assert expression.kind is NumberKind.CURRENCY, text
    assert expression.value == n, text


@settings(max_examples=400, deadline=None)
@given(_INTEGERS)
def test_property_te_native_words_recovered(n: int) -> None:
    text = f"{te_native_words(n)} రూపాయలు"
    expression = _single(text)
    assert expression.kind is NumberKind.CURRENCY, text
    assert expression.value == n, text


@settings(max_examples=400, deadline=None)
@given(_INTEGERS)
def test_property_te_roman_words_recovered(n: int) -> None:
    text = f"{te_roman_words(n)} rupayalu"
    expression = _single(text)
    assert expression.kind is NumberKind.CURRENCY, text
    assert expression.value == n, text


def test_renderers_cover_boundaries() -> None:
    """Exact boundary values, in case hypothesis misses them."""
    for n in (
        0,
        1,
        19,
        20,
        21,
        99,
        100,
        101,
        110,
        199,
        200,
        999,
        1000,
        1001,
        99999,
        100000,
        100001,
        999999,
        1000000,
        9999999,
    ):
        for render, unit in (
            (en_words, "rupees"),
            (hi_native_words, "रुपये"),
            (hi_roman_words, "rupaye"),
            (te_native_words, "రూపాయలు"),
            (te_roman_words, "rupayalu"),
        ):
            text = f"{render(n)} {unit}"
            expressions = find_numbers(text)
            assert len(expressions) == 1, (text, expressions)
            assert expressions[0].value == n, (text, expressions)


def test_digit_forms_in_every_script() -> None:
    assert _single("₹1,23,456").value == 123456
    assert _single("₹१,२३,४५६").value == 123456
    assert _single("₹౧,౨౩,౪౫౬").value == 123456
    assert _single("1,50,000").value == 150000
    assert _single("150,000").value == 150000
    assert _single("₹500.00").value == 500
    half_rupee = _single("₹1,500.50")
    assert half_rupee.value == Fraction(3001, 2)


# ---------------------------------------------------------------------------
# Fail-closed behaviour (brief rule 3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "text"), FAIL_CLOSED_CASES, ids=[f"{i}-{m}" for i, (m, _t) in enumerate(FAIL_CLOSED_CASES)]
)
def test_fail_closed_cases_produce_unknown(mode: str, text: str) -> None:
    expressions = find_numbers(text)
    assert any(e.kind is NumberKind.UNKNOWN for e in expressions), f"{text!r} -> {expressions}"


@pytest.mark.parametrize(
    "word",
    ["hazzar", "thousnad", "hunderd", "paanchh", "lakshalau", "padamooodu", "निन्यानवें", "పద్నాలగు"],
)
def test_near_miss_detection(word: str) -> None:
    from pipeline.number_normalizer import normalize_word

    assert is_near_miss(normalize_word(word)), word


@pytest.mark.parametrize(
    "word",
    [
        "there",
        "weight",
        "right",
        "night",
        "your",
        "hour",
        "fifth",
        "sixth",
        "mumbai",
        "clinic",
        "doctor",
        "kotha",
        "meeku",
        "undi",
    ],
)
def test_common_words_are_not_near_misses(word: str) -> None:
    from pipeline.number_normalizer import normalize_word

    assert not is_near_miss(normalize_word(word)), word


# ---------------------------------------------------------------------------
# Idiom allow-list and determiners (brief rule 3, SC-032)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("ek minute please", "hi-IN"),
        ("okka nimisham sir", "te-IN"),
        ("one moment please", "en-IN"),
        ("just a moment", "en-IN"),
        ("ఒక్క నిమిషం సార్", "te-IN"),
        ("ఒక క్షణం", "te-IN"),
        ("एक मिनट जी", "hi-IN"),
        ("ek second ji", "hi-IN"),
    ],
)
def test_idioms_are_allowed(text: str, language: str) -> None:
    assert find_numbers(text, language=language) == []


def test_idioms_are_per_language() -> None:
    # "ek minute" is a Hindi idiom; in a Telugu call it is not excused.
    expressions = find_numbers("ek minute", language="te-IN")
    assert expressions
    assert expressions[0].kind is NumberKind.DURATION


@pytest.mark.parametrize(
    "text",
    [
        "oka appointment book chestanu",
        "main aapki ek madad kar sakti hoon",
        "one of our doctors will speak to you",
        "which one do you want",
        "ఒక అపాయింట్మెంట్ బుక్ చేస్తాను",
        "एक सवाल है",
    ],
)
def test_determiner_one_is_not_a_number(text: str) -> None:
    assert find_numbers(text) == []


def test_determiner_with_a_unit_is_a_number() -> None:
    assert _single("ek ghanta").value == 60
    assert _single("oka rupayi").kind is NumberKind.CURRENCY
    assert _single("one rupee").value == 1


@pytest.mark.parametrize(
    "text",
    [
        "Dr. Das will see you",
        "aapke saath baat kar sakti hoon",
        "main wahan se aa rahi hoon",
        "Koti branch lo unnam",
    ],
)
def test_ambiguous_words_without_numeric_context_are_ignored(text: str) -> None:
    assert find_numbers(text) == []


def test_ambiguous_words_with_numeric_context_are_numbers() -> None:
    assert _single("do sau").value == 200
    assert _single("saath hazaar").value == 60000
    assert _single("das rupaye").value == 10


# ---------------------------------------------------------------------------
# Spans and adversarial inputs
# ---------------------------------------------------------------------------


def test_spans_point_into_the_original_text() -> None:
    text = "fee is ₹1,500 for that"
    expression = _single(text)
    assert text[expression.start : expression.end] == "₹1,500"


def test_span_with_zero_width_joiner() -> None:
    text = "ధర ఐదు‌వందలు రూపాయలు"
    expressions = find_numbers(text)
    assert expressions
    assert text[expressions[0].start : expressions[0].end].endswith("రూపాయలు")


def test_zero_width_space_inside_digits_fails_closed() -> None:
    zero_width_space = chr(0x200B)
    expressions = find_numbers(f"₹5{zero_width_space}00")
    assert any(e.kind is NumberKind.UNKNOWN or e.value != 500 for e in expressions)


def test_digit_lookalike_letters_fail_closed() -> None:
    assert _single("₹5OO").kind is NumberKind.UNKNOWN
    assert _single("₹5\u041e\u041e").kind is NumberKind.UNKNOWN  # Cyrillic O


def test_spaced_digits_fail_closed() -> None:
    assert _single("₹ 5 0 0").kind is NumberKind.UNKNOWN


def test_fraction_glyph_fails_closed() -> None:
    assert any(e.kind is NumberKind.UNKNOWN for e in find_numbers("½ rupees"))


def test_long_input_terminates_quickly() -> None:
    long_text = "paanch sau, " * 500
    expressions = find_numbers(long_text)
    assert len(expressions) == 500
    assert all(e.value == 500 for e in expressions)
    # Adjacent numbers with nothing between them cannot be separated safely and
    # collapse into one unknown expression.
    assert all(e.kind is NumberKind.UNKNOWN for e in find_numbers("paanch sau " * 500))


def test_tokenize_keeps_indic_words_whole() -> None:
    tokens = tokenize("రూ.500 ५०० रुपये")
    assert [t.text for t in tokens] == ["రూ", ".", "500", "५००", "रुपये"]
