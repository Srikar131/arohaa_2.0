"""Clause boundaries: Doc 02:85 as corrected by SC-056."""

from __future__ import annotations

import pytest
from clause_boundary import (
    KIND_CONJUNCTION,
    KIND_END_OF_STREAM,
    KIND_PUNCTUATION,
    find_first_clause_boundary,
)


def first_clause(text: str, *, final: bool = False) -> str | None:
    boundary = find_first_clause_boundary(text, final=final)
    return text[: boundary.end] if boundary is not None else None


# ---- SC-056: abbreviations and numbers never split ------------------------------------------------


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


def test_initial_is_not_a_boundary() -> None:
    assert first_clause("Dr K. Rao will see you. Thank you.") == "Dr K. Rao will see you."


def test_telugu_abbreviation_is_not_a_boundary() -> None:
    assert first_clause("డా. రావు గారు రేపు ఉంటారు. రండి.") == "డా. రావు గారు రేపు ఉంటారు."


def test_hindi_abbreviation_is_not_a_boundary() -> None:
    assert first_clause("डॉ. शर्मा कल मिलेंगे। आइए।") == "डॉ. शर्मा कल मिलेंगे।"


def test_a_comma_after_a_number_is_still_a_boundary_when_no_unit_follows() -> None:
    assert first_clause("The fee is ₹500, and the X-ray is extra.") == "The fee is ₹500,"


# ---- Doc 02:85 punctuation ---------------------------------------------------------------------


@pytest.mark.parametrize("mark", ["?", "!", "।", "—", ";"])
def test_marks_that_need_no_context_are_immediate(mark: str) -> None:
    text = f"Okay{mark} then"
    boundary = find_first_clause_boundary(text)
    assert boundary is not None
    assert boundary.kind == KIND_PUNCTUATION
    assert text[: boundary.end] == f"Okay{mark}"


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


@pytest.mark.parametrize("conjunction", ["kani", "lekin", "mariyu", "aur", "కానీ", "మరియు", "लेकिन", "और"])
def test_conjunctions_in_latin_and_native_script(conjunction: str) -> None:
    text = f"one two three four five six {conjunction} seven eight"
    boundary = find_first_clause_boundary(text)
    assert boundary is not None
    assert boundary.kind == KIND_CONJUNCTION


def test_conjunction_inside_a_longer_word_is_not_a_boundary() -> None:
    assert first_clause("one two three four five six android seven") is None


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


def test_incomplete_conjunction_waits() -> None:
    assert find_first_clause_boundary("one two three four five six and") is None
    boundary = find_first_clause_boundary("one two three four five six and ")
    assert boundary is not None
    assert boundary.kind == KIND_CONJUNCTION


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


def test_empty_text_has_no_boundary() -> None:
    assert find_first_clause_boundary("   ", final=True) is None
    assert find_first_clause_boundary("") is None
