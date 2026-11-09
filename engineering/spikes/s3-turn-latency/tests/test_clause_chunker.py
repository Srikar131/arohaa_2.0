"""The clause chunker: Doc 02:85, SC-056 and SC-225, including streaming behaviour."""

from __future__ import annotations

import random

import pytest
from clause_chunker import (
    KIND_CONJUNCTION,
    KIND_END_OF_STREAM,
    KIND_PUNCTUATION,
    ClauseChunker,
    find_first_clause_boundary,
)
from hypothesis import given, settings
from hypothesis import strategies as st
from s3_config import find_numbers

WORDS = "alpha beta gamma delta epsilon zeta"


def first_clause(text: str, *, final: bool = False) -> str | None:
    boundary = find_first_clause_boundary(text, final=final)
    return text[: boundary.end] if boundary is not None else None


def clauses_of(text: str) -> list[str]:
    chunker = ClauseChunker()
    return [clause.text for clause in [*chunker.feed(text), *chunker.finish()]]


def clauses_streamed(text: str, deltas: list[str]) -> list[str]:
    chunker = ClauseChunker()
    produced: list[str] = []
    for delta in deltas:
        produced.extend(clause.text for clause in chunker.feed(delta))
    produced.extend(clause.text for clause in chunker.finish())
    assert "".join(deltas) == text
    return produced


def split_randomly(text: str, seed: int) -> list[str]:
    rng = random.Random(seed)  # noqa: S311 (test data, not security)
    deltas: list[str] = []
    position = 0
    while position < len(text):
        step = rng.randint(1, 7)
        deltas.append(text[position : position + step])
        position += step
    return deltas


# ---- SC-056: abbreviations and numbers never split ---------------------------------------------


def test_doctor_abbreviation_is_not_a_boundary() -> None:
    assert (
        first_clause("Dr. Ramesh is available tomorrow. Please come.") == "Dr. Ramesh is available tomorrow."
    )


def test_am_with_dots_is_not_a_boundary() -> None:
    assert first_clause("Come at 10 a.m. on Monday, we will be ready.") == "Come at 10 a.m. on Monday,"


def test_rupee_amount_with_comma_and_decimals_is_not_split() -> None:
    assert first_clause("The fee is ₹1,500.50 only. Thank you.") == "The fee is ₹1,500.50 only."


def test_indian_digit_grouping_is_not_split() -> None:
    assert (
        first_clause("It costs ₹1,50,000 for the full course. Okay?")
        == "It costs ₹1,50,000 for the full course."
    )


def test_clock_time_colon_is_not_a_boundary() -> None:
    assert first_clause("We open at 10:30 every day. Please visit.") == "We open at 10:30 every day."


def test_number_is_not_split_from_a_following_unit() -> None:
    assert first_clause("The price is 500, rupees only. Okay?") == "The price is 500, rupees only."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Consultation takes 20, minutes usually.", "Consultation takes 20, minutes usually."),
        ("Doctor comes at 10, AM on Sunday.", "Doctor comes at 10, AM on Sunday."),
        ("ఫీజు 500, రూపాయలు మాత్రమే.", "ఫీజు 500, రూపాయలు మాత్రమే."),
        ("फीस 500, रुपये है।", "फीस 500, रुपये है।"),
        ("समय 10, बजे है।", "समय 10, बजे है।"),
    ],
)
def test_a_number_stays_with_its_unit_in_every_script(text: str, expected: str) -> None:
    assert first_clause(text, final=True) == expected


def test_initial_is_not_a_boundary() -> None:
    assert first_clause("Dr K. Rao will see you. Thank you.") == "Dr K. Rao will see you."


def test_telugu_abbreviation_is_not_a_boundary() -> None:
    assert first_clause("డా. రావు గారు రేపు ఉంటారు. రండి.") == "డా. రావు గారు రేపు ఉంటారు."


def test_hindi_abbreviation_is_not_a_boundary() -> None:
    assert first_clause("डॉ. शर्मा कल मिलेंगे। आइए।") == "डॉ. शर्मा कल मिलेंगे।"


def test_rupees_abbreviation_with_a_period_is_not_a_boundary() -> None:
    assert first_clause("Fee is Rs. 500 for this. Okay?") == "Fee is Rs. 500 for this."
    assert first_clause("ఫీజు రూ. 500 మాత్రమే. సరేనా?") == "ఫీజు రూ. 500 మాత్రమే."


def test_a_comma_after_a_number_is_a_boundary_when_nothing_numeric_follows() -> None:
    assert first_clause("The fee is ₹500, and the X-ray is extra.") == "The fee is ₹500,"


def test_period_after_a_number_is_a_sentence_end() -> None:
    assert first_clause("The fee is ₹500. Thank you.") == "The fee is ₹500."


def test_period_then_unit_word_is_treated_as_a_sentence_end() -> None:
    """A period and a space end a sentence even in this contrived case; see the module docstring."""
    assert first_clause("The price is 500. rupees only.") == "The price is 500."


def test_no_is_an_abbreviation_only_before_a_digit() -> None:
    assert first_clause("Room No. 5 is free for you.", final=True) == "Room No. 5 is free for you."
    assert clauses_of("Is it open? No. We are closed.") == ["Is it open?", "No.", "We are closed."]


# ---- SC-225: a range is never split ----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected_first"),
    [
        # A comma after the first bound, before the connector.
        (
            "The fee is ₹4,500, to ₹6,500 depending on the tooth.",
            "The fee is ₹4,500, to ₹6,500 depending on the tooth.",
        ),
        # A dash between the bounds, in each spelling.
        (
            "Root canal ₹4,500 — ₹6,500 depending on the tooth.",
            "Root canal ₹4,500 — ₹6,500 depending on the tooth.",
        ),
        ("Root canal ₹4,500 — to ₹6,500 only.", "Root canal ₹4,500 — to ₹6,500 only."),
        ("Root canal ₹4,500 – ₹6,500 only.", "Root canal ₹4,500 – ₹6,500 only."),  # noqa: RUF001 (en dash on purpose)
        ("Root canal 4500-6500 only.", "Root canal 4500-6500 only."),
        # A comma with no connector word.
        ("The fee is ₹4,500, ₹6,500 for the two teeth.", "The fee is ₹4,500, ₹6,500 for the two teeth."),
        # A semicolon between the bounds.
        ("Rate ₹4,500; ₹6,500 for both.", "Rate ₹4,500; ₹6,500 for both."),
        # "and" between two amounts, after enough words for the conjunction rule to fire.
        (
            "The root canal treatment here costs between ₹4,500 and ₹6,500 for one tooth.",
            "The root canal treatment here costs between ₹4,500 and ₹6,500 for one tooth.",
        ),
        (
            "रूट कैनाल का खर्च यहां ₹4,500 और ₹6,500 के बीच होता है।",
            "रूट कैनाल का खर्च यहां ₹4,500 और ₹6,500 के बीच होता है।",
        ),
        (
            "రూట్ కెనాల్ ఖర్చు ఇక్కడ మధ్యలో ₹4,500 మరియు ₹6,500 ఉంటుంది.",
            "రూట్ కెనాల్ ఖర్చు ఇక్కడ మధ్యలో ₹4,500 మరియు ₹6,500 ఉంటుంది.",
        ),
        # Native-script connectors, with a comma after the first bound.
        ("रूट कैनाल ₹4,500, से ₹6,500 तक होता है।", "रूट कैनाल ₹4,500, से ₹6,500 तक होता है।"),
        ("రూట్ కెనాల్ ₹4,500, నుండి ₹6,500 వరకు ఉంటుంది.", "రూట్ కెనాల్ ₹4,500, నుండి ₹6,500 వరకు ఉంటుంది."),
        # Bounds spoken as number words.
        (
            "Root canal costs four thousand, to six thousand rupees here.",
            "Root canal costs four thousand, to six thousand rupees here.",
        ),
        ("दाम चार हज़ार, से छह हज़ार तक है।", "दाम चार हज़ार, से छह हज़ार तक है।"),
        (
            "ధర నాలుగు వేల ఐదు వందల, నుండి ఆరు వేల ఐదు వందల రూపాయల వరకు ఉంటుంది.",
            "ధర నాలుగు వేల ఐదు వందల, నుండి ఆరు వేల ఐదు వందల రూపాయల వరకు ఉంటుంది.",
        ),
        # A comma after a connector word, before the second bound.
        ("The fee is ₹4,500 to, ₹6,500 for this.", "The fee is ₹4,500 to, ₹6,500 for this."),
        # Clock ranges.
        ("We open 9:30 to 1:30 on Sunday.", "We open 9:30 to 1:30 on Sunday."),
        ("Open from 10 a.m. to 1 p.m. on Sundays, please come.", "Open from 10 a.m. to 1 p.m. on Sundays,"),
    ],
)
def test_a_range_is_never_split(text: str, expected_first: str) -> None:
    assert first_clause(text, final=True) == expected_first


def test_number_words_with_a_comma_are_held_together() -> None:
    assert (
        first_clause("The amount is two thousand, five hundred only.", final=True)
        == "The amount is two thousand, five hundred only."
    )


def test_a_range_then_a_comma_ends_the_clause_after_the_range() -> None:
    assert (
        first_clause("The fee is ₹4,500 to ₹6,500, depending on the tooth.") == "The fee is ₹4,500 to ₹6,500,"
    )


def test_a_conjunction_after_a_number_splits_when_no_number_follows() -> None:
    text = "The consultation fee here is ₹500 and the doctor is very good."
    assert first_clause(text) == "The consultation fee here is ₹500 "
    assert find_first_clause_boundary(text).kind == KIND_CONJUNCTION


@pytest.mark.parametrize(
    "text",
    [
        "Between ₹4,500 and ₹6,500 is the usual charge, sir.",
        "₹4,500 to ₹6,500 depending on the tooth, please check.",
        "रूट कैनाल ₹4500 से ₹6500 तक होता है, जांच जरूरी है।",
        "రూట్ కెనాల్ ₹4500 నుండి ₹6500 వరకు ఉంటుంది, చెకప్ అవసరం.",
        "The bill is ₹1,50,000, and the second one is ₹2,00,000.",
    ],
)
def test_no_clause_boundary_falls_inside_a_number_span(text: str) -> None:
    spans = [(number.start, number.end) for number in find_numbers(text)]
    boundary = find_first_clause_boundary(text, final=True)
    assert boundary is not None
    assert not any(start < boundary.end < end for start, end in spans)


# ---- Doc 02:85 punctuation -------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["?", "!", "।", "—", ";"])
def test_marks_after_a_plain_word_end_the_clause(mark: str) -> None:
    text = f"Okay{mark} then"
    boundary = find_first_clause_boundary(text)
    assert boundary is not None
    assert boundary.kind == KIND_PUNCTUATION
    assert text[: boundary.end] == f"Okay{mark}"


def test_comma_and_colon_after_a_plain_word_end_the_clause() -> None:
    assert first_clause("Sir, your slot is ready.") == "Sir,"
    assert first_clause("Timings: ten to six daily.") == "Timings:"


def test_telugu_sentence_ends_at_its_period() -> None:
    text = "రూట్ కెనాల్ చికిత్స ధర ₹4,500 నుండి ₹6,500 వరకు ఉంటుంది. పరీక్ష తర్వాత చెబుతారు."
    assert first_clause(text) == "రూట్ కెనాల్ చికిత్స ధర ₹4,500 నుండి ₹6,500 వరకు ఉంటుంది."


def test_hindi_sentence_ends_at_its_danda() -> None:
    assert first_clause("रूट कैनाल ₹4,500 से शुरू होता है। जांच जरूरी है।") == "रूट कैनाल ₹4,500 से शुरू होता है।"


# ---- Doc 02:85 conjunctions -------------------------------------------------------------------


def test_conjunction_after_six_words_is_a_boundary() -> None:
    text = "the clinic is open every single day and we also take calls"
    boundary = find_first_clause_boundary(text)
    assert boundary is not None
    assert boundary.kind == KIND_CONJUNCTION
    assert text[: boundary.end] == "the clinic is open every single day "


def test_conjunction_before_six_words_is_not_a_boundary() -> None:
    assert first_clause("rates are fixed but quality is good") is None


@pytest.mark.parametrize(
    "conjunction", ["kani", "lekin", "and", "but", "so", "mariyu", "aur", "కానీ", "కాని", "మరియు", "लेकिन", "और"]
)
def test_conjunctions_in_latin_and_native_script(conjunction: str) -> None:
    text = f"{WORDS} {conjunction} eta theta"
    boundary = find_first_clause_boundary(text)
    assert boundary is not None
    assert boundary.kind == KIND_CONJUNCTION
    assert text[: boundary.end] == f"{WORDS} "


def test_conjunction_inside_a_longer_word_is_not_a_boundary() -> None:
    assert first_clause(f"{WORDS} android eta") is None


# ---- streaming: a growing buffer must not decide early ------------------------------------------


def test_trailing_period_waits_for_the_next_character() -> None:
    assert find_first_clause_boundary("Please see Dr.") is None
    assert first_clause("Please see Dr. Ramesh.", final=True) == "Please see Dr. Ramesh."


def test_trailing_period_after_a_number_waits_for_the_next_character() -> None:
    assert find_first_clause_boundary("The fee is ₹1,500.") is None
    assert first_clause("The fee is ₹1,500. Okay") == "The fee is ₹1,500."


def test_trailing_comma_between_digits_waits() -> None:
    assert find_first_clause_boundary("The fee is ₹1,") is None
    assert find_first_clause_boundary("The fee is ₹1,5") is None


def test_comma_after_a_number_waits_for_the_next_word() -> None:
    assert find_first_clause_boundary("The fee is ₹500,") is None
    assert find_first_clause_boundary("The fee is ₹500, ") is None
    assert find_first_clause_boundary("The fee is ₹500, an") is None
    assert find_first_clause_boundary("The fee is ₹500, and") is None
    assert find_first_clause_boundary("The fee is ₹500, and ") is None
    assert find_first_clause_boundary("The fee is ₹500, and t") is None
    boundary = find_first_clause_boundary("The fee is ₹500, and the ")
    assert boundary is not None
    assert boundary.kind == KIND_PUNCTUATION


def test_comma_after_a_number_settles_on_a_digit_or_currency_sign_at_once() -> None:
    assert find_first_clause_boundary("The fee is ₹500, 6") is None
    assert find_first_clause_boundary("The fee is ₹500, ₹") is None


def test_comma_after_a_number_settles_when_a_plain_word_follows() -> None:
    boundary = find_first_clause_boundary("The fee is ₹500, thanks ")
    assert boundary is not None
    assert boundary.end == len("The fee is ₹500,")


def test_a_word_that_could_begin_a_number_waits_for_one_more_word() -> None:
    assert find_first_clause_boundary("The fee is ₹500, do ") is None
    assert find_first_clause_boundary("The fee is ₹500, do sau ") is None


def test_incomplete_conjunction_waits() -> None:
    assert find_first_clause_boundary(f"{WORDS} and") is None
    boundary = find_first_clause_boundary(f"{WORDS} and ")
    assert boundary is not None
    assert boundary.kind == KIND_CONJUNCTION


def test_conjunction_after_a_number_waits_for_the_next_word() -> None:
    text = "the total fee here is exactly ₹500 and"
    assert find_first_clause_boundary(text) is None
    assert find_first_clause_boundary(text + " ") is None
    assert find_first_clause_boundary(text + " ₹") is None
    assert find_first_clause_boundary(text + " the") is None
    assert first_clause(text + " the rest") == "the total fee here is exactly ₹500 "
    assert (
        first_clause(text + " ₹300 extra.", final=True)
        == "the total fee here is exactly ₹500 and ₹300 extra."
    )


# ---- end of stream ----------------------------------------------------------------------------


def test_stream_end_counts_when_nothing_else_matched() -> None:
    boundary = find_first_clause_boundary("hello there", final=True)
    assert boundary is not None
    assert boundary.kind == KIND_END_OF_STREAM
    assert boundary.end == len("hello there")


def test_trailing_period_counts_at_stream_end() -> None:
    boundary = find_first_clause_boundary("All done.", final=True)
    assert boundary is not None
    assert boundary.kind == KIND_PUNCTUATION


def test_trailing_abbreviation_at_stream_end_ends_the_clause_as_end_of_stream() -> None:
    boundary = find_first_clause_boundary("Please see Dr.", final=True)
    assert boundary is not None
    assert boundary.kind == KIND_END_OF_STREAM


def test_comma_after_a_number_at_stream_end_is_a_boundary() -> None:
    boundary = find_first_clause_boundary("The fee is ₹500,", final=True)
    assert boundary is not None
    assert boundary.kind == KIND_PUNCTUATION


def test_empty_text_has_no_boundary() -> None:
    assert find_first_clause_boundary("   ", final=True) is None
    assert find_first_clause_boundary("") is None


# ---- the chunker: a whole speech, delivered in pieces ------------------------------------------

SPEECHES = [
    "Sir, general consultation fee ₹500 మాత్రమే, X-ray అవసరమైతే ₹300 extra. Slot కావాలా?",
    "రూట్ కెనాల్ ₹4,500 నుండి ₹6,500 వరకు ఉంటుంది, డాక్టర్ పరీక్ష తర్వాత చెబుతారు.",
    "रूट कैनाल का खर्च ₹4500 से ₹6500 तक होता है, जांच के बाद सही राशि बता पाएंगे।",
    "The consultation fee is ₹500, and an X-ray if needed is ₹300 extra. Shall I book a slot?",
    "Yes, we are open on Sunday from 10 AM to 1 PM.",
    "Dr. Ramesh sees patients at 10 a.m. on weekdays, and he is available tomorrow.",
    "ఈ విషయం owner కి note చేశాను sir, 30 minutes లో call back చేస్తారు.",
    "Hello there, how are you today?",
    "No, we do not have parking; the nearest lot is on the main road.",
]


def test_clauses_cover_the_whole_speech_in_order() -> None:
    speech = SPEECHES[0]
    chunker = ClauseChunker()
    clauses = [*chunker.feed(speech), *chunker.finish()]
    joined = " ".join(clause.text for clause in clauses)
    assert joined.split() == speech.split()
    assert all(speech[clause.start : clause.end] == clause.text for clause in clauses)


def test_every_clause_is_emitted_exactly_once() -> None:
    chunker = ClauseChunker()
    assert [clause.text for clause in chunker.feed("Okay, ")] == ["Okay,"]
    assert chunker.feed("") == []
    assert [clause.text for clause in chunker.feed("thanks. Bye")] == ["thanks."]
    assert [clause.text for clause in chunker.finish()] == ["Bye"]
    assert chunker.finish() == []


def test_a_finished_chunker_refuses_more_text() -> None:
    chunker = ClauseChunker()
    chunker.finish()
    with pytest.raises(RuntimeError):
        chunker.feed("late")


def test_conjunction_starts_the_next_clause() -> None:
    assert clauses_of(f"{WORDS} and eta theta.") == [WORDS, "and eta theta."]


@pytest.mark.parametrize("speech", SPEECHES)
def test_character_by_character_matches_whole_text(speech: str) -> None:
    assert clauses_streamed(speech, list(speech)) == clauses_of(speech)


@pytest.mark.parametrize("speech", SPEECHES)
@pytest.mark.parametrize("seed", range(5))
def test_random_deltas_match_whole_text(speech: str, seed: int) -> None:
    assert clauses_streamed(speech, split_randomly(speech, seed)) == clauses_of(speech)


# Fragments that combine into plausible speech, some of which hold numbers, ranges and abbreviations.
_FRAGMENTS = [
    "Dr. Ramesh",
    "at 10 a.m.",
    "the fee is",
    "₹500",
    "₹1,500.50",
    "₹4,500 to ₹6,500",
    "₹4,500 से ₹6,500",
    "₹4,500 నుండి ₹6,500",
    "₹4,500 — ₹6,500",
    "four thousand to six thousand",
    "only",
    "sir",
    "and",
    "but",
    "lekin",
    "మరియు",
    "और",
    "the doctor will check",
    "please come",
    "రూట్ కెనాల్",
    "रूट कैनाल",
    "20 minutes",
    "10:30",
]
_SEPARATORS = [" ", ", ", ". ", "? ", "। ", " — ", "; ", ": "]


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.tuples(st.sampled_from(_FRAGMENTS), st.sampled_from(_SEPARATORS)), min_size=1, max_size=12),
    st.integers(min_value=0, max_value=10_000),
)
def test_streaming_is_chunking_invariant_and_loses_no_text(parts: list[tuple[str, str]], seed: int) -> None:
    speech = "".join(fragment + separator for fragment, separator in parts).strip()
    whole = clauses_of(speech)
    streamed = clauses_streamed(speech, split_randomly(speech, seed))
    assert streamed == whole
    assert " ".join(whole).split() == speech.split()


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.tuples(st.sampled_from(_FRAGMENTS), st.sampled_from(_SEPARATORS)), min_size=1, max_size=12)
)
def test_no_generated_boundary_falls_inside_a_number_or_a_range(parts: list[tuple[str, str]]) -> None:
    speech = "".join(fragment + separator for fragment, separator in parts).strip()
    ranges = [
        "₹4,500 to ₹6,500",
        "₹4,500 से ₹6,500",
        "₹4,500 నుండి ₹6,500",
        "₹4,500 — ₹6,500",
        "four thousand to six thousand",
    ]
    protected: list[tuple[int, int]] = [(number.start, number.end) for number in find_numbers(speech)]
    for phrase in ranges:
        start = speech.find(phrase)
        while start >= 0:
            protected.append((start, start + len(phrase)))
            start = speech.find(phrase, start + 1)
    position = 0
    chunker = ClauseChunker()
    clauses = [*chunker.feed(speech), *chunker.finish()]
    for clause in clauses:
        position = clause.end
        assert not any(start < position < end for start, end in protected)
