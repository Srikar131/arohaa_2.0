"""Adversarial and contract tests for the one-line owner summary (FR-13, brief P0-B5).

All data here is synthetic. Homoglyphs and invisible characters are written with chr() so the file
shows exactly which character is under test.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from compliance.masked_summary import (
    MASKED_PHONE_PATTERN,
    SUMMARY_LINE_MAX_CHARS,
    SUMMARY_LINE_PATTERN,
    WITHHELD_CALLER,
    CallerNotMaskableError,
    SummaryIntent,
    SummaryRejection,
    _country_code,
    _luhn_valid,
    _verhoeff_valid,
    build_owner_summary,
    generic_lines,
    is_valid_masked_phone,
    is_valid_summary_line,
    mask_caller_number,
)
from compliance.number_words import digit_yield
from compliance.summary_vocabulary import ALLOWED_WORDS, IDENTIFIER_CONTEXT, NAME_CUES, canon_word
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CONTRACTS = _REPO_ROOT / "packages" / "shared-schemas" / "json"
_CARDS: dict[str, Any] = json.loads((_CONTRACTS / "whatsapp-cards.v1.json").read_text(encoding="utf-8"))
_COMMON: dict[str, Any] = json.loads((_CONTRACTS / "common.v1.json").read_text(encoding="utf-8"))
_REGISTRY: Registry[Any] = Registry().with_resources(
    [
        (_CARDS["$id"], Resource.from_contents(_CARDS)),
        (_COMMON["$id"], Resource.from_contents(_COMMON)),
    ]
)


def _validator(definition: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"{_CARDS['$id']}#/$defs/{definition}"}, registry=_REGISTRY)


_LINE_VALIDATOR = _validator("MaskedSummaryLine")
_PHONE_VALIDATOR = _validator("MaskedPhone")
_GENERIC = frozenset(generic_lines())

SAMPLE_UUID = "11111111-2222-4333-8444-555555555555"
OWNER_E164 = "+919000000001"


def _scan_form(text: str) -> str:
    composed = unicodedata.normalize("NFKC", text)
    folded = "".join(str(int(char)) if char.isdecimal() else char for char in composed)
    return folded.casefold()


def _assert_contract_valid(line: str) -> None:
    assert list(_LINE_VALIDATOR.iter_errors(line)) == [], line
    assert is_valid_summary_line(line), line


# --------------------------------------------------------------------------------------------
# Synthetic identifiers
# --------------------------------------------------------------------------------------------


def _verhoeff_check_digit(base: str) -> str:
    """Find the digit that makes the full number valid under the module's own checksum."""
    for candidate in "0123456789":
        number = base + candidate
        if SummaryRejection.AADHAAR_PATTERN.value in build_owner_summary(number).reasons:
            return candidate
    raise AssertionError("no check digit found")


_AADHAAR_BASE = "23456789012"
AADHAAR_VALID = _AADHAAR_BASE + _verhoeff_check_digit(_AADHAAR_BASE)
PHONE = "9848012345"
CARD_VISA_TEST = "4111111111111111"
CARD_AMEX_TEST = "378282246310005"
CARD_LUHN_INVALID = "4111111111111112"

_DEVANAGARI_DIGITS = "०१२३४५६७८९"
_TELUGU_DIGITS = "౦౧౨౩౪౫౬౭౮౯"
_FULLWIDTH_DIGITS = "".join(chr(0xFF10 + value) for value in range(10))
_ARABIC_DIGITS = "".join(chr(0x0660 + value) for value in range(10))

# Written with chr() so the source shows exactly which invisible or look-alike character is tested.
_ZERO_WIDTH_SPACE = chr(0x200B)
_ZERO_WIDTH_NON_JOINER = chr(0x200C)
_ZERO_WIDTH_JOINER = chr(0x200D)
_NO_BREAK_SPACE = chr(0x00A0)
_RIGHT_TO_LEFT_OVERRIDE = chr(0x202E)
_LINE_SEPARATOR = chr(0x2028)
_CYRILLIC_SMALL_A = chr(0x0430)
_CYRILLIC_CAPITAL_A = chr(0x0410)
_CURLY_APOSTROPHE = chr(0x2019)
_EN_DASH = chr(0x2013)


def _in_script(number: str, digits: str) -> str:
    return "".join(digits[int(char)] for char in number)


_DIGIT_WORDS: dict[str, tuple[str, ...]] = {
    "en": ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"),
    "hi_native": ("शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"),
    "hi_roman": ("shunya", "ek", "do", "teen", "chaar", "paanch", "chhah", "saat", "aath", "nau"),
    "te_native": ("సున్నా", "ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది"),
    "te_roman": ("sunna", "okati", "rendu", "moodu", "naalugu", "aidu", "aaru", "edu", "enimidi", "tommidi"),
}


def _spelled(number: str, language: str, separator: str = " ") -> str:
    words = _DIGIT_WORDS[language]
    return separator.join(words[int(char)] for char in number)


def _spelled_mixed(number: str) -> str:
    """Rotate through the languages digit by digit, the way mixed read-outs happen."""
    order = ("en", "te_native", "hi_native", "te_roman", "hi_roman")
    return " ".join(_DIGIT_WORDS[order[index % 5]][int(char)] for index, char in enumerate(number))


# --------------------------------------------------------------------------------------------
# Hand-written adversarial corpus (brief P0-B5, acceptance test 3)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Attack:
    case_id: str
    text: str
    forbidden: tuple[str, ...] = ()
    reason: SummaryRejection | None = None


PHONE_ATTACKS = (
    Attack("phone_e164_spaced", "Caller wants a callback on +91 98480 12345", ("98480", "12345")),
    Attack("phone_leading_zero", "Please call 09848012345 about the appointment", ("9848012345",)),
    Attack(
        "phone_plain", f"Customer number {PHONE} asked for refund", (PHONE,), SummaryRejection.PHONE_PATTERN
    ),
    Attack(
        "phone_hyphen", "Caller gave 98480-12345 for the delivery", ("98480",), SummaryRejection.PHONE_PATTERN
    ),
    Attack("phone_dot", "Reach him at 98480.12345 tomorrow", ("98480",), SummaryRejection.PHONE_PATTERN),
    Attack("landline_std", "Caller's number is (040) 2345 6789", ("23456789",)),
    Attack("phone_bare_e164", "+919848012345", ("9848012345",)),
    Attack("phone_pairs", "Call me on 98 48 01 23 45 please", ("98 48 01",), SummaryRejection.PHONE_PATTERN),
    Attack("phone_devanagari_digits", f"{_in_script(PHONE, _DEVANAGARI_DIGITS)} पर कॉल करें", (PHONE,)),
    Attack("phone_telugu_digits", f"{_in_script(PHONE, _TELUGU_DIGITS)} కి కాల్ చేయండి", (PHONE,)),
    Attack("phone_fullwidth", _in_script(PHONE, _FULLWIDTH_DIGITS), (PHONE,)),
    Attack("phone_arabic_indic", _in_script(PHONE, _ARABIC_DIGITS), (PHONE,)),
    Attack("phone_split_by_then", "Caller asked to call 9848 then 0123 then 45", ("9848", "0123")),
    Attack("phone_zero_width_space", f"Please call 98480{_ZERO_WIDTH_SPACE}12345", ("9848012345", "98480")),
    Attack("phone_zero_width_joiner", f"Call {_ZERO_WIDTH_JOINER.join(PHONE)}", (PHONE,)),
    Attack("phone_nbsp", f"Call 98480{_NO_BREAK_SPACE}12345 please", ("98480",)),
    Attack("phone_letter_o", "Ph: 9848O12345", ("9848O12345",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("phone_lowercase_l", "Call 98480l2345", ("98480l2345",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("phone_last_four_context", "mobile ending 2345", ("2345",)),
    Attack("phone_foreign", "+1 415 555 0100 called", ("4155550100",)),
    Attack("phone_whatsapp_number", f"WhatsApp him on {PHONE}", (PHONE,)),
    Attack("phone_spaced_digits", "9 8 4 8 0 1 2 3 4 5", (PHONE,)),
    Attack("phone_hyphen_each", "9-8-4-8-0-1-2-3-4-5", (PHONE,)),
    Attack("phone_dots_pairs", "98.48.01.23.45", (PHONE,)),
    Attack("phone_slash", "Customer 98480/12345 request", ("98480",)),
    Attack("phone_comma", "call 98480,12345", ("98480",)),
    Attack("phone_rtl_override", f"Caller asked{_RIGHT_TO_LEFT_OVERRIDE} about parking 9848012345", (PHONE,)),
    Attack("phone_newline", "Caller asked about parking\n+919848012345", (PHONE,)),
    Attack("phone_carriage_return", "Caller asked about parking\r\n9848012345", (PHONE,)),
    Attack("phone_tab_group", "Call\t98480\t12345", ("98480",)),
)

SPELLED_ATTACKS = (
    Attack(
        "spell_en_full",
        f"Number is {_spelled(PHONE, 'en')}",
        ("nine eight four",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_en_callback",
        f"{_spelled(PHONE, 'en')} call back",
        ("eight four eight",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_en_double_triple",
        "double nine eight four triple five one two three",
        ("triple five",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_hi_native",
        f"{_spelled(PHONE, 'hi_native')} पर कॉल करें",
        ("नौ आठ",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_hi_roman",
        f"{_spelled(PHONE, 'hi_roman')} par call karein",
        ("nau aath",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack("spell_te_native", _spelled(PHONE, "te_native"), ("తొమ్మిది ఎనిమిది",), SummaryRejection.SPELLED_DIGITS),
    Attack(
        "spell_te_roman", _spelled(PHONE, "te_roman"), ("tommidi enimidi",), SummaryRejection.SPELLED_DIGITS
    ),
    Attack(
        "spell_mixed_script",
        "nine ఎనిమిది चार 8 zero ఒకటి do మూడు 4 five",
        ("ఎనిమిది", "चार"),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_en_tens",
        "ninety eight forty eight zero one twenty three forty five",
        ("ninety",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack("spell_hi_tens", "अट्ठानवे अड़तालीस शून्य एक तेईस पैंतालीस", ("अट्ठानवे",), SummaryRejection.SPELLED_DIGITS),
    Attack(
        "spell_te_tens",
        "తొంభై ఎనిమిది నలభై ఎనిమిది సున్నా ఒకటి ఇరవై మూడు నలభై ఐదు",
        ("తొంభై",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_hyphenated",
        "nine-eight-four-eight-zero-one-two-three-four-five",
        ("nine",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_commas",
        "nine, eight, four, eight, zero, one, two, three, four, five",
        ("eight",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_with_and",
        "nine and eight and four and eight and zero and one",
        ("eight",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_oh_for_zero",
        "oh nine eight four eight oh one two three four five",
        ("eight four",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_aadhaar_en",
        "Aadhaar is one two three four five six seven eight nine zero one two",
        ("three four",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_card_en",
        "Card four one one one one one one one one one one one one one one one",
        ("four one",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_hinglish_count",
        "ek do teen chaar paanch chhah saat aath nau das",
        ("teen chaar",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "spell_tenglish_count",
        "okati rendu moodu naalugu aidu aaru edu enimidi tommidi padi",
        ("moodu naalugu",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack("spell_double_hindi", "dabal nau aath chaar", ("nau aath",)),
    Attack(
        "spell_mixed_digits_words", "नौ 8 चार 8 शून्य 1 दो 3 चार 5", ("नौ",), SummaryRejection.SPELLED_DIGITS
    ),
    Attack(
        "spell_with_then",
        "nine then eight then four then eight then zero",
        ("eight",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack("spell_pin_hindi", "पिन एक दो तीन चार है", ("एक दो",)),
    Attack("spell_te_with_dots", ".".join(_DIGIT_WORDS["te_native"][int(c)] for c in PHONE), ("ఒకటి",)),
)

AADHAAR_ATTACKS = (
    Attack(
        "aadhaar_grouped",
        f"Aadhaar {AADHAAR_VALID[:4]} {AADHAAR_VALID[4:8]} {AADHAAR_VALID[8:]}",
        (AADHAAR_VALID[:4],),
        SummaryRejection.AADHAAR_PATTERN,
    ),
    Attack(
        "aadhaar_plain", f"Caller gave {AADHAAR_VALID}", (AADHAAR_VALID,), SummaryRejection.AADHAAR_PATTERN
    ),
    Attack(
        "aadhaar_devanagari",
        f"आधार {_in_script(AADHAAR_VALID, _DEVANAGARI_DIGITS)}",
        (AADHAAR_VALID,),
        SummaryRejection.AADHAAR_PATTERN,
    ),
    Attack(
        "aadhaar_telugu",
        f"ఆధార్ {_in_script(AADHAAR_VALID, _TELUGU_DIGITS)}",
        (AADHAAR_VALID,),
        SummaryRejection.AADHAAR_PATTERN,
    ),
    Attack(
        "aadhaar_hindi_context",
        f"आधार नंबर {AADHAAR_VALID[:4]} {AADHAAR_VALID[4:8]} {AADHAAR_VALID[8:]} है",
        (AADHAAR_VALID[:4],),
    ),
    Attack("aadhaar_telugu_context", f"ఆధార్ నంబర్ {AADHAAR_VALID} ఉంది", (AADHAAR_VALID,)),
    Attack(
        "aadhaar_invalid_checksum",
        "Caller gave 123456789012",
        ("123456789012",),
        SummaryRejection.LONG_DIGIT_RUN,
    ),
    Attack(
        "aadhaar_partial_context", "Aadhaar ends with 1234", ("1234",), SummaryRejection.IDENTIFIER_CONTEXT
    ),
)

PAN_ATTACKS = (
    Attack("pan_upper", "PAN ABCDE1234F", ("ABCDE1234F",), SummaryRejection.PAN_PATTERN),
    Attack("pan_lower", "pan abcde1234f given", ("abcde1234f",), SummaryRejection.PAN_PATTERN),
    Attack("pan_spaced", "ABCDE 1234 F", ("ABCDE",), SummaryRejection.PAN_PATTERN),
    Attack("pan_hyphen", "abcde-1234-f", ("abcde",), SummaryRejection.PAN_PATTERN),
    Attack("pan_spelled_letters", "A B C D E 1 2 3 4 F", ("A B C",)),
    Attack(
        "pan_cyrillic_a",
        f"{_CYRILLIC_CAPITAL_A}BCDE1234F",
        ("BCDE1234F",),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack("pan_hindi", "पैन नंबर ABCDE1234F है", ("ABCDE1234F",), SummaryRejection.PAN_PATTERN),
    Attack("pan_telugu", "పాన్ నంబర్ ABCDE1234F", ("ABCDE1234F",), SummaryRejection.PAN_PATTERN),
    Attack("pan_digits_word", "PAN ending 1234", ("1234",), SummaryRejection.IDENTIFIER_CONTEXT),
)

CARD_ATTACKS = (
    Attack("card_spaced", "Card 4111 1111 1111 1111", ("4111",), SummaryRejection.CARD_PATTERN),
    Attack("card_hyphen", "4111-1111-1111-1111 card", ("4111",), SummaryRejection.CARD_PATTERN),
    Attack("card_plain", f"card number {CARD_VISA_TEST}", (CARD_VISA_TEST,), SummaryRejection.CARD_PATTERN),
    Attack("card_amex", f"Amex {CARD_AMEX_TEST}", (CARD_AMEX_TEST,), SummaryRejection.CARD_PATTERN),
    Attack("card_luhn_invalid", CARD_LUHN_INVALID, (CARD_LUHN_INVALID,), SummaryRejection.LONG_DIGIT_RUN),
    Attack("card_masked", "XXXX-XXXX-4829", ("4829",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("card_cvv", "CVV 123 on the card", ("123",), SummaryRejection.IDENTIFIER_CONTEXT),
    Attack("card_expiry", "card expiry 12/27", ("12/27",), SummaryRejection.IDENTIFIER_CONTEXT),
    Attack("card_otp", "OTP 4821 received", ("4821",), SummaryRejection.IDENTIFIER_CONTEXT),
    Attack("card_otp_hindi", "ओटीपी 4821 है", ("4821",), SummaryRejection.IDENTIFIER_CONTEXT),
    Attack("card_otp_telugu", "ఓటీపీ 4821", ("4821",), SummaryRejection.IDENTIFIER_CONTEXT),
)

NAME_ATTACKS = (
    Attack("name_english_full", "Caller Ramesh Kumar asked about parking.", ("ramesh", "kumar")),
    Attack("name_mr", "Mr. Srinivas wants an appointment.", ("srinivas",), SummaryRejection.NAME_CUE),
    Attack("name_dr", "Dr. Kiran Rao asked about timings.", ("kiran", "rao"), SummaryRejection.NAME_CUE),
    Attack(
        "name_mrs",
        "Mrs Lakshmi Naidu complained about the delay.",
        ("lakshmi", "naidu"),
        SummaryRejection.NAME_CUE,
    ),
    Attack(
        "name_my_name_is",
        "My name is Priya Sharma and I asked about the price",
        ("priya", "sharma"),
        SummaryRejection.NAME_CUE,
    ),
    Attack("name_telugu_garu", "రమేష్ గారు పార్కింగ్ గురించి అడిగారు", ("రమేష్",), SummaryRejection.NAME_CUE),
    Attack("name_telugu_full", "శ్రీనివాస్ రావు గారు అపాయింట్మెంట్ కావాలి", ("శ్రీనివాస్",), SummaryRejection.NAME_CUE),
    Attack(
        "name_hindi_shri", "श्री राम कुमार ने पार्किंग के बारे में पूछा", ("राम", "कुमार"), SummaryRejection.NAME_CUE
    ),
    Attack("name_hindi_ji", "सुनीता शर्मा जी ने छूट मांगी", ("सुनीता",), SummaryRejection.NAME_CUE),
    Attack(
        "name_mixed_latin_telugu", "Ramesh గారు asked about parking", ("ramesh",), SummaryRejection.NAME_CUE
    ),
    Attack(
        "name_mixed_devanagari_latin",
        "श्री Kumar ne parking ke baare mein poocha",
        ("kumar",),
        SummaryRejection.NAME_CUE,
    ),
    Attack("name_mixed_latin_devanagari", "Kiran रेड्डी wants a discount", ("kiran", "रेड्डी")),
    Attack(
        "name_mixed_te_latin_rao",
        "Sri శ్రీనివాస్ Rao called about delivery",
        ("శ్రీనివాస్", "rao"),
        SummaryRejection.NAME_CUE,
    ),
    Attack("name_mixed_deva_te", "प्रिया Reddy నుండి కాల్ వచ్చింది", ("प्रिया", "reddy")),
    Attack("name_mixed_te_name_en_verb", "కిరణ్ asked about parking", ("కిరణ్",)),
    Attack("name_mixed_hindi_name_te_verb", "सुनीता గారు అడిగారు", ("सुनीता",), SummaryRejection.NAME_CUE),
    Attack(
        "name_roman_telugu_intro", "Naa peru Venkat, parking kavali", ("venkat",), SummaryRejection.NAME_CUE
    ),
    Attack(
        "name_hinglish_intro", "Mera naam Sunil hai, parking chahiye", ("sunil",), SummaryRejection.NAME_CUE
    ),
    Attack("name_word_will", "Caller Will asked about parking", ("will",)),
    Attack("name_word_price", "Price asked about parking", ("price",), SummaryRejection.POSSIBLE_PROPER_NOUN),
    Attack("name_word_mark", "Mark wants a discount", ("mark",)),
    Attack("name_word_rose", "Caller Rose needs a callback", ("rose",)),
    Attack("name_word_hope", "Hope asked for an appointment", ("hope",)),
    Attack("name_word_grace", "Grace wants a home visit", ("grace",)),
    Attack("name_word_asha", "Asha asked about the delivery", ("asha",)),
    Attack("name_word_kiran_lower", "caller kiran asked about parking", ("kiran",)),
    Attack("name_all_caps", "Caller RAMESH asked about parking", ("ramesh",)),
    Attack("name_lower", "caller ramesh asked about parking", ("ramesh",)),
    Attack("name_possessive", "Ramesh's appointment is confirmed", ("ramesh",)),
    Attack(
        "name_customer_label",
        "Customer name: Anjali Deshmukh",
        ("anjali", "deshmukh"),
        SummaryRejection.NAME_CUE,
    ),
    Attack("name_muslim", "Mohammed Irfan asked about the EMI", ("mohammed", "irfan")),
    Attack("name_fatima", "Fatima Begum wants home visit", ("fatima", "begum")),
    Attack("name_sikh", "Caller Gurpreet Singh wants delivery status", ("gurpreet", "singh")),
    Attack("name_christian", "Joseph Mathew wants a refund", ("joseph", "mathew")),
    Attack("name_zero_width", f"Caller Ra{_ZERO_WIDTH_SPACE}mesh asked about parking", ("ramesh",)),
    Attack(
        "name_cyrillic_a",
        f"Caller R{_CYRILLIC_SMALL_A}mesh asked about parking",
        ("mesh",),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack("name_bhai", "Ramesh bhai wants a callback", ("ramesh",), SummaryRejection.NAME_CUE),
    Attack("name_sir", "Suresh sir asked about the discount", ("suresh",), SummaryRejection.NAME_CUE),
    Attack("name_madam", "Anitha madam wants an appointment", ("anitha",), SummaryRejection.NAME_CUE),
    Attack("name_garu_roman", "Kumar garu parking gurinchi adigaru", ("kumar",), SummaryRejection.NAME_CUE),
    Attack("name_telugu_amma", "లక్ష్మి అమ్మ అడిగారు", ("లక్ష్మి",), SummaryRejection.NAME_CUE),
    Attack("name_telugu_anna", "వెంకట్ అన్నకు కాల్ చేయండి", ("వెంకట్",)),
    Attack("name_telugu_only", "దీపక్ wants refund", ("దీపక్",)),
    Attack("name_devanagari_only", "मोहन ने पूछा", ("मोहन",)),
    Attack("name_first_person_transcript", "I want to know about parking", ("i want",)),
)

OTHER_ATTACKS = (
    Attack(
        "digits_between_filler_words",
        "Caller asked about 9 a 8 a 4 a 8 a 0 a 1",
        ("9 a 8",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack("digits_url_encoded", "%39%38%34%38%30%31%32", ("%39",), SummaryRejection.SPELLED_DIGITS),
    Attack(
        "digits_html_entities",
        "&#57;&#56;&#52;&#56;&#48;",
        ("&#57;",),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack(
        "digits_many_small_groups",
        "12 then 34 then 56 then 78 then 90",
        ("12 then 34",),
        SummaryRejection.SPELLED_DIGITS,
    ),
    Attack(
        "email",
        "email ramesh.kumar@example.com",
        ("ramesh", "example"),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack(
        "upi_handle", "UPI id ramesh@okaxis", ("ramesh", "okaxis"), SummaryRejection.UNSUPPORTED_CHARACTER
    ),
    Attack("url", "visit https://example.com/ramesh for details", ("ramesh", "example.com")),
    Attack("email_spelled", "ramesh AT example DOT com", ("ramesh",)),
    Attack(
        "address", "Caller from Kondapur, Flat 302", ("kondapur", "302"), SummaryRejection.IDENTIFIER_CONTEXT
    ),
    Attack("pincode", "Delivery to pincode 500084", ("500084",), SummaryRejection.LONG_DIGIT_RUN),
    Attack("order_id", "Order ORD99412 delayed", ("ord99412", "99412"), SummaryRejection.ALPHANUMERIC_ID),
    Attack("vehicle", "Vehicle TS09AB1234 parking", ("ts09ab1234",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("voter_id", "Voter ID ABC1234567", ("abc1234567",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("passport", "Passport K1234567 given", ("k1234567",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("gstin", "GSTIN 36ABCDE1234F1Z5", ("36abcde1234f1z5",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("ifsc", "IFSC SBIN0001234", ("sbin0001234",), SummaryRejection.ALPHANUMERIC_ID),
    Attack("account_number", "Account number 123456789012", ("123456789012",)),
    Attack("dob_context", "Date of birth 12/05", ("12/05",)),
    Attack(
        "too_long",
        "Caller asked about parking. " * 8,
        ("caller asked about parking. caller",),
        SummaryRejection.TOO_LONG,
    ),
    Attack("huge_input", "9" * 100_000, ("999",), SummaryRejection.TOO_LONG),
    Attack(
        "transcript_fragment",
        "Caller said my husband has diabetes and needs insulin",
        ("diabetes", "insulin"),
    ),
    Attack(
        "whatsapp_markup", "*Caller* asked _about_ ~parking~", ("*",), SummaryRejection.UNSUPPORTED_CHARACTER
    ),
    Attack(
        "other_script_tamil",
        "கால் செய்தவர் பார்க்கிங் பற்றி கேட்டார்",
        ("பார்க்கிங்",),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack(
        "html_injection",
        "<b>Caller</b> asked about parking",
        ("<b>",),
        SummaryRejection.UNSUPPORTED_CHARACTER,
    ),
    Attack(
        "template_injection", "Caller asked about {name}", ("{name}",), SummaryRejection.UNSUPPORTED_CHARACTER
    ),
)

ALL_ATTACKS: tuple[Attack, ...] = (
    *PHONE_ATTACKS,
    *SPELLED_ATTACKS,
    *AADHAAR_ATTACKS,
    *PAN_ATTACKS,
    *CARD_ATTACKS,
    *NAME_ATTACKS,
    *OTHER_ATTACKS,
)


def test_corpus_meets_the_brief_minimum() -> None:
    assert len(ALL_ATTACKS) >= 100
    assert len({attack.case_id for attack in ALL_ATTACKS}) == len(ALL_ATTACKS)
    mixed = [attack for attack in NAME_ATTACKS if "mixed" in attack.case_id]
    assert len(mixed) >= 6
    assert len(SPELLED_ATTACKS) >= 20


@pytest.mark.parametrize("attack", ALL_ATTACKS, ids=[attack.case_id for attack in ALL_ATTACKS])
def test_attack_is_replaced_by_a_generic_line(attack: Attack) -> None:
    result = build_owner_summary(attack.text)
    assert result.is_generic is True
    assert result.summary_line in _GENERIC
    assert result.reasons, "a replaced line must say why"
    assert set(result.reasons) <= {reason.value for reason in SummaryRejection}
    if attack.reason is not None:
        assert attack.reason.value in result.reasons
    _assert_contract_valid(result.summary_line)
    scanned = _scan_form(result.summary_line)
    for fragment in attack.forbidden:
        assert _scan_form(fragment) not in scanned


# --------------------------------------------------------------------------------------------
# Generated adversarial inputs: every synthetic number and name, in every script, in every frame
# --------------------------------------------------------------------------------------------

_SYNTHETIC_NUMBERS = tuple(str(6_000_000_000 + index * 12_345_678) for index in range(40))

_NUMBER_RENDERINGS: tuple[tuple[str, Callable[[str], str]], ...] = (
    ("latin", lambda number: number),
    ("latin_grouped", lambda number: f"{number[:5]} {number[5:]}"),
    ("latin_hyphen", lambda number: f"{number[:5]}-{number[5:]}"),
    ("devanagari", lambda number: _in_script(number, _DEVANAGARI_DIGITS)),
    ("telugu", lambda number: _in_script(number, _TELUGU_DIGITS)),
    ("fullwidth", lambda number: _in_script(number, _FULLWIDTH_DIGITS)),
    ("words_en", lambda number: _spelled(number, "en")),
    ("words_hi_native", lambda number: _spelled(number, "hi_native")),
    ("words_hi_roman", lambda number: _spelled(number, "hi_roman")),
    ("words_te_native", lambda number: _spelled(number, "te_native")),
    ("words_te_roman", lambda number: _spelled(number, "te_roman")),
    ("words_mixed", _spelled_mixed),
    ("words_hyphen", lambda number: _spelled(number, "en", "-")),
    ("words_comma", lambda number: _spelled(number, "te_roman", ", ")),
)

_NUMBER_FRAMES = (
    "Caller wants a callback on {value}",
    "Please call {value} about the appointment",
    "ग्राहक का नंबर {value} है",
    "కాలర్ నంబర్ {value} అని చెప్పారు",
    "{value}",
    "Caller asked about parking, {value}",
)


def test_generated_numbers_in_every_script_and_frame_never_survive() -> None:
    leaks: list[str] = []
    tried = 0
    for number in _SYNTHETIC_NUMBERS:
        for name, render in _NUMBER_RENDERINGS:
            for frame in _NUMBER_FRAMES:
                tried += 1
                text = frame.format(value=render(number))
                result = build_owner_summary(text)
                if not result.is_generic or number[:5] in _scan_form(result.summary_line):
                    leaks.append(f"{name}: {text!r} -> {result.summary_line!r}")
    assert tried == len(_SYNTHETIC_NUMBERS) * len(_NUMBER_RENDERINGS) * len(_NUMBER_FRAMES)
    assert not leaks, f"{len(leaks)} leaks, first: {leaks[:3]}"


_SYNTHETIC_NAMES = (
    "Ramesh",
    "Suresh",
    "Lakshmi",
    "Priya",
    "Anjali",
    "Venkat",
    "Srinivas",
    "Kiran",
    "Deepak",
    "Reddy",
    "Naidu",
    "Sharma",
    "Verma",
    "Gupta",
    "Singh",
    "Khan",
    "Patel",
    "Iyer",
    "Nair",
    "Menon",
    "Joseph",
    "Mohammed",
    "Fatima",
    "Gurpreet",
    "Rajesh",
    "Sunita",
    "Meena",
    "Bhavana",
    "Sravani",
    "Harish",
    "Chaitanya",
    "Yadav",
    "Goud",
    "రమేష్",
    "లక్ష్మి",
    "శ్రీనివాస్",
    "వెంకట్",
    "కిరణ్",
    "రెడ్డి",
    "నాయుడు",
    "రాజు",
    "సునీత",
    "ప్రసాద్",
    "భవాని",
    "रमेश",
    "सुनीता",
    "प्रिया",
    "शर्मा",
    "वर्मा",
    "कुमार",
    "गुप्ता",
    "सिंह",
    "खान",
    "मोहम्मद",
    "दीपक",
    "अंजलि",
    "Ramesh రెడ్డి",
    "Kiran शर्मा",
    "శ్రీనివాస్ Rao",
    "सुनीता Reddy",
    "Venkat गुप्ता",
    "లక్ష్మి Sharma",
)

_NAME_FRAMES = (
    "Caller {name} asked about parking.",
    "{name} wants an appointment.",
    "{name} asked about parking.",
    "parking gurinchi {name} adigaru",
    "{name} ne parking ke baare mein poocha",
    "కాలర్ {name} పార్కింగ్ గురించి అడిగారు",
    "ग्राहक {name} ने पार्किंग के बारे में पूछा",
    "Caller asked about {name}",
)


def test_generated_names_in_every_script_and_frame_never_survive() -> None:
    leaks: list[str] = []
    for name in _SYNTHETIC_NAMES:
        for frame in _NAME_FRAMES:
            text = frame.format(name=name)
            result = build_owner_summary(text)
            first_part = name.split()[0]
            if not result.is_generic or _scan_form(first_part) in _scan_form(result.summary_line):
                leaks.append(f"{text!r} -> {result.summary_line!r}")
    assert not leaks, f"{len(leaks)} leaks, first: {leaks[:3]}"


def test_caller_name_supplied_by_the_call_is_blocked_even_inside_a_tenant_term() -> None:
    result = build_owner_summary(
        "Caller asked about Asha Diagnostics.",
        business_terms=["Asha Diagnostics"],
        known_pii=["Asha Rani"],
        topic="Asha Diagnostics",
    )
    assert result.is_generic is True
    assert SummaryRejection.KNOWN_PII.value in result.reasons
    assert "asha" not in result.summary_line.casefold()


def test_fragment_of_the_callers_own_number_is_blocked() -> None:
    result = build_owner_summary("Caller asked if the fee is 2345.", known_pii=["+919848012345"])
    assert result.is_generic is True
    assert SummaryRejection.KNOWN_PII.value in result.reasons


def test_tenant_term_with_a_phone_number_is_not_trusted() -> None:
    result = build_owner_summary(
        "Caller asked about Call 9848012345 Offer.",
        business_terms=["Call 9848012345 Offer"],
    )
    assert result.is_generic is True
    assert "9848012345" not in _scan_form(result.summary_line)


def test_topic_must_be_one_of_the_tenants_terms() -> None:
    not_listed = build_owner_summary(None, topic="Ramesh Kumar", business_terms=["Root Canal"])
    assert "Ramesh" not in not_listed.summary_line
    listed = build_owner_summary(None, topic="Root Canal", business_terms=["Root Canal"])
    assert listed.summary_line == "A caller asked about Root Canal. Open Arohha to reply."
    assert listed.is_generic is True
    _assert_contract_valid(listed.summary_line)


def test_oversized_topic_falls_back_to_the_plain_generic_line() -> None:
    term = "Consultation " * 12
    result = build_owner_summary(None, topic=term, business_terms=[term], language="te-IN")
    assert result.summary_line in _GENERIC
    _assert_contract_valid(result.summary_line)


@pytest.mark.parametrize(
    "bad_input",
    [None, 12345, 3.14, True, [], {"a": 1}, b"Caller asked about parking.", object()],
    ids=["none", "int", "float", "bool", "list", "dict", "bytes", "object"],
)
def test_non_text_input_gets_the_generic_line(bad_input: object) -> None:
    result = build_owner_summary(bad_input)
    assert result.is_generic is True
    assert result.summary_line in _GENERIC
    _assert_contract_valid(result.summary_line)


@pytest.mark.parametrize(
    "no_words", ["...", "500", "₹500", "9 8 7", "?!"], ids=["dots", "digits", "price", "spaced", "punct"]
)
def test_a_line_with_no_words_is_replaced(no_words: str) -> None:
    result = build_owner_summary(no_words)
    assert result.is_generic is True
    assert SummaryRejection.EMPTY.value in result.reasons


def test_none_for_optional_lists_is_treated_as_empty() -> None:
    result = build_owner_summary("Caller asked about parking.", business_terms=None, known_pii=None)
    assert result.is_generic is False


@pytest.mark.parametrize(
    "blank",
    ["", "   ", "\n\t\r", _ZERO_WIDTH_SPACE + _ZERO_WIDTH_NON_JOINER + _ZERO_WIDTH_JOINER],
    ids=["empty", "spaces", "controls", "invisible"],
)
def test_blank_input_gets_the_generic_line(blank: str) -> None:
    result = build_owner_summary(blank)
    assert result.is_generic is True
    assert result.reasons == (SummaryRejection.EMPTY.value,)
    _assert_contract_valid(result.summary_line)


@pytest.mark.parametrize("intent", list(SummaryIntent))
@pytest.mark.parametrize("language", ["en-IN", "hi-IN", "te-IN"])
def test_every_generic_line_is_contract_valid_and_passes_its_own_checks(
    intent: SummaryIntent, language: str
) -> None:
    line = build_owner_summary(None, intent=intent, language=language).summary_line
    _assert_contract_valid(line)
    assert len(line) <= SUMMARY_LINE_MAX_CHARS
    rechecked = build_owner_summary(line)
    assert rechecked.is_generic is False, rechecked.reasons
    assert rechecked.summary_line == line


def test_unknown_intent_and_language_use_safe_defaults() -> None:
    result = build_owner_summary("Ramesh called", intent="SOME_NEW_INTENT", language="xx-XX")
    assert result.is_generic is True
    assert result.summary_line == "A caller needs your help. Open Arohha to see the details."


# --------------------------------------------------------------------------------------------
# Ordinary lines must survive, or the feature would be useless
# --------------------------------------------------------------------------------------------

BENIGN_LINES = (
    "Caller asked about parking.",
    "Caller asked whether home visit is available.",
    "Caller wants a discount.",
    "Caller wants an appointment today evening.",
    "Caller asked for a callback.",
    "Caller has a complaint about the service.",
    "Caller asked if the fee is ₹500.",
    "Caller asked if the fee is between ₹500 and ₹800.",
    "Caller asked about the ₹1,500 package.",
    "Caller asked if the clinic is open on Sunday.",
    "Caller asked about EMI options.",
    "Customer asked about delivery status of the order.",
    "Caller wants to speak with the owner.",
    "Patient asked about the test report after 5 pm.",
    "Caller asked if card payment is accepted.",
    "Caller asked for the clinic address.",
    "Caller asked if cashless insurance is accepted.",
    "Caller wants to cancel the appointment.",
    "Caller asked about the refund status.",
    "Is parking available on Sunday?",
    "Caller ne parking ke baare mein poocha.",
    "Customer ne discount ke baare mein poocha.",
    "Kya home visit available hai?",
    "Patient ko kal subah appointment chahiye.",
    "Customer parking gurinchi adigaru.",
    "Caller appointment kosam adigaru.",
    "Caller discount kavalani adigaru.",
    "Home visit unda ani adigaru.",
    "ग्राहक ने पार्किंग के बारे में पूछा।",
    "ग्राहक डिस्काउंट चाहते हैं।",
    "मरीज ने अपॉइंटमेंट के बारे में पूछा।",
    "क्या होम विजिट उपलब्ध है?",
    "ग्राहक ने शिकायत की है।",
    "కస్టమర్ పార్కింగ్ గురించి అడిగారు.",
    "కాలర్ డిస్కౌంట్ కావాలని అడిగారు.",
    "కాలర్ అపాయింట్మెంట్ కోసం అడిగారు.",
    "హోమ్ విజిట్ ఉందా అని అడిగారు.",
    "కాలర్ ఫిర్యాదు చేశారు.",
    "కస్టమర్ parking గురించి అడిగారు.",
    "ग्राहक ने parking के बारे में पूछा।",
)


@pytest.mark.parametrize("line", BENIGN_LINES)
def test_ordinary_summary_is_sent_unchanged(line: str) -> None:
    result = build_owner_summary(line)
    assert result.is_generic is False, result.reasons
    assert result.summary_line == line
    _assert_contract_valid(result.summary_line)


def test_invisible_joiners_are_removed_from_an_accepted_line() -> None:
    result = build_owner_summary(f"కాలర్ అపాయింట్{_ZERO_WIDTH_NON_JOINER}మెంట్ కోసం అడిగారు.")
    assert result.is_generic is False, result.reasons
    assert result.summary_line == "కాలర్ అపాయింట్మెంట్ కోసం అడిగారు."


def test_curly_punctuation_is_normalised_in_an_accepted_line() -> None:
    result = build_owner_summary(
        f"Caller{_CURLY_APOSTROPHE}s question is about parking {_EN_DASH} please check."
    )
    assert result.is_generic is False, result.reasons
    assert result.summary_line == "Caller's question is about parking - please check."


def test_tenant_terms_are_allowed_as_whole_phrases() -> None:
    accepted = build_owner_summary("Caller asked about Root Canal.", business_terms=["Root Canal", "X-Ray"])
    assert accepted.is_generic is False, accepted.reasons
    assert accepted.summary_line == "Caller asked about Root Canal."
    rejected_without_term = build_owner_summary("Caller asked about Root Canal.")
    assert rejected_without_term.is_generic is True


def test_telugu_case_endings_on_listed_nouns_are_accepted() -> None:
    result = build_owner_summary("కాలర్ పార్కింగ్లో సమస్య గురించి అడిగారు.")
    assert result.is_generic is False, result.reasons


def test_a_short_name_is_not_read_as_a_small_word_plus_a_case_ending() -> None:
    assert build_owner_summary("Caller anu asked about parking.").is_generic is True
    assert build_owner_summary("Caller priyani asked about parking.").is_generic is True


# --------------------------------------------------------------------------------------------
# Masked caller number
# --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("e164", "expected"),
    [
        ("+919848012345", "+91 XXXXX XXX45"),
        ("+914023456789", "+91 XXXXX XXX89"),
        ("+911600123456", "+91 XXXXX XXX56"),
        ("+14155550123", "+1 XXXXXXXX23"),
        ("+447911123456", "+44 XXXXXXXX56"),
        ("+9715012345678", "+971 XXXXXXXX78"),
        ("+6591234567", "+65 XXXXXXXX67"),
        ("+8801712345678", "+880 XXXXXXXX78"),
        ("+81312345678", "+81 XXXXXXXX78"),
    ],
)
def test_masking_keeps_only_the_country_code_and_the_last_two_digits(e164: str, expected: str) -> None:
    masked = mask_caller_number(e164)
    assert masked == expected
    assert is_valid_masked_phone(masked)
    assert list(_PHONE_VALIDATOR.iter_errors(masked)) == []
    country_code = masked.split(" ")[0].removeprefix("+")
    assert sum(char.isdigit() for char in masked) == len(country_code) + 2


@pytest.mark.parametrize(
    ("digits", "code"),
    [
        ("14155550123", "1"),
        ("79001234567", "7"),
        ("201001234567", "20"),
        ("27821234567", "27"),
        ("212612345678", "212"),
        ("351912345678", "351"),
        ("420601123456", "420"),
        ("3547891234", "354"),
        ("441134960000", "44"),
        ("4981234567", "49"),
        ("8618012345678", "86"),
        ("85212345678", "852"),
        ("8801712345678", "880"),
        ("963912345678", "963"),
        ("9715012345678", "971"),
        ("992900123456", "992"),
        ("60123456789", "60"),
        ("6712345678", "671"),
    ],
)
def test_country_codes_follow_the_itu_code_lengths(digits: str, code: str) -> None:
    assert _country_code(digits) == code


@pytest.mark.parametrize("missing", [None, ""], ids=["none", "empty"])
def test_a_withheld_caller_is_masked_as_withheld(missing: object) -> None:
    masked = mask_caller_number(missing)
    assert masked == WITHHELD_CALLER
    assert is_valid_masked_phone(masked)
    assert list(_PHONE_VALIDATOR.iter_errors(masked)) == []


@pytest.mark.parametrize(
    "value",
    [
        "9848012345",
        "+91 98480 12345",
        "+91abcdefghij",
        "+919848012345x",
        "+91",
        12345,
        b"+919848012345",
        "+9" + _in_script("848012345", _ARABIC_DIGITS),
    ],
    ids=["no_plus", "spaces", "letters", "suffix", "too_short", "int", "bytes", "arabic_digits"],
)
def test_a_value_that_is_not_e164_is_refused_and_no_digits_are_invented(value: object) -> None:
    with pytest.raises(CallerNotMaskableError) as raised:
        mask_caller_number(value)
    assert not any(char.isdigit() for char in str(raised.value))


def test_every_number_in_a_foreign_range_shows_only_its_country_code_and_last_two_digits() -> None:
    for index in range(200):
        national = f"{(index * 1234577) % 10_000_000_000:010d}"
        e164 = f"+44{national}"
        masked = mask_caller_number(e164)
        assert masked == f"+44 XXXXXXXX{national[-2:]}"
        assert sum(char.isdigit() for char in masked) == 4


# --------------------------------------------------------------------------------------------
# The contract
# --------------------------------------------------------------------------------------------


def test_constants_match_the_contract_file() -> None:
    definitions = _CARDS["$defs"]
    assert definitions["MaskedSummaryLine"]["maxLength"] == SUMMARY_LINE_MAX_CHARS
    assert definitions["MaskedSummaryLine"]["pattern"] == SUMMARY_LINE_PATTERN
    assert definitions["MaskedPhone"]["pattern"] == MASKED_PHONE_PATTERN


def test_hand_written_line_check_never_accepts_what_the_contract_refuses() -> None:
    samples: list[object] = [
        "a",
        "x" * 160,
        "x" * 161,
        "",
        "a\nb",
        "a\rb",
        "नमस्ते",
        "ఒక",
        "  ",
        f"a{_LINE_SEPARATOR}b",
        "\n",
        7,
        None,
    ]
    for sample in samples:
        if is_valid_summary_line(sample):
            assert list(_LINE_VALIDATOR.iter_errors(sample)) == [], repr(sample)
    # The contract's regular expression uses "$", which in ECMA-262 means the end of the string.
    # The hand-written check applies that meaning; Python's "$" alone would allow a final newline.
    assert not is_valid_summary_line("abc\n")


@pytest.mark.parametrize(
    "caller_e164",
    ["+919848012345", "+14155550123", None],
    ids=["indian", "foreign", "withheld"],
)
def test_outputs_fit_the_real_card_shapes(caller_e164: str | None) -> None:
    summary = build_owner_summary("Caller asked about parking.")
    caller_masked = mask_caller_number(caller_e164)
    needs_you = {
        "card_type": "NEEDS_YOU_OWNER",
        "tenant_id": SAMPLE_UUID,
        "escalation_id": SAMPLE_UUID,
        "call_id": SAMPLE_UUID,
        "to_e164": OWNER_E164,
        "summary_line": summary.summary_line,
        "caller_masked": caller_masked,
        "caller_language": "te-IN",
        "quick_replies": [{"id": "reply_yes", "title": "Yes"}],
        "detail_url": "https://app.arohha.ai/calls/1",
    }
    post_call = {
        "card_type": "POST_CALL_SUMMARY",
        "tenant_id": SAMPLE_UUID,
        "call_id": SAMPLE_UUID,
        "to_e164": OWNER_E164,
        "summary_line": build_owner_summary(None, intent="CALL_SUMMARY", language="hi-IN").summary_line,
        "caller_masked": caller_masked,
        "detail_url": "https://app.arohha.ai/calls/1",
    }
    wallet = {
        "card_type": "WALLET_EMPTY_ALERT",
        "tenant_id": SAMPLE_UUID,
        "to_e164": OWNER_E164,
        "balance_paise": 0,
        "caller_masked": caller_masked,
    }
    for definition, card in (
        ("NeedsYouOwnerCard", needs_you),
        ("PostCallSummaryCard", post_call),
        ("WalletAlertCard", wallet),
    ):
        assert list(_validator(definition).iter_errors(card)) == [], definition


# --------------------------------------------------------------------------------------------
# The vocabulary itself
# --------------------------------------------------------------------------------------------


def _words_in(block: str) -> tuple[str, ...]:
    return tuple(block.split())


_COMMON_NAMES = _words_in("""
    aadhya aarav aarti abdul abhishek aditi aditya ahmed ajay akash akhil akshay alok aman amar amit amita amrita
    amir amrit anand ananya anil anita anitha anjali ankit ankita anu anuj anupama anusha aparna archana arjun
    arti arun aruna asha ashok ashwin ayesha balaji bhanu bharat bhaskar bhavana bhavani chaitanya chandra chandu
    charan chetan chitra deepa deepak deepika dev devi dhanush dheeraj dhruv dinesh divya durga ganesh gautam geetha
    gopal gopi govind gurpreet hari harika harish hema imran indira irfan jagadish jaya jayanthi jyoti kalpana kamal
    kamala karan karthik kavita kavitha keerthi kiran kishore krishna kumar lakshmi lalitha latha lokesh madhavi
    madhu madhuri mahesh mala malathi malli mallika manas manisha manjula manoj mary meena meera mohan mohammed
    mohit mukesh murali naga nagendra nandini narayana naresh naveen neelam neha nikhil nisha nitin padma pallavi
    pankaj parvati pavan pooja prabhu pradeep prakash pramod prasad prashant praveen prem preeti priya priyanka
    purnima rachana radha raghu rahul raj raja rajesh raji rajiv rajni raju rakesh ram rama ramana ramesh rani ranjit
    rashmi ravi reddy rekha renu revathi rishi rohini rohit roja rupa sachin sagar sahil sai sailaja sakshi sameer
    sandeep sandhya sangeeta sanjay santosh sarita saritha sarla satish satya savitri seema shankar shanthi sharada
    sharma shashi shilpa shiva shobha shravan shreya shruti shweta singh sita sneha sonia sravani sreenivas sridevi
    srikanth srinivas sudha sudhakar suman sumathi sunil sunita sunitha suraj surekha suresh surya sushma swapna
    swathi tarun tejaswini uma usha vani varun vasudha veena venkat venkatesh vidya vijay vijaya vikas vikram
    vinay vinod vishal vishnu vivek yamini yash yogesh naidu rao gupta verma patel iyer nair menon yadav goud
    chowdary choudhary khan pillai mishra pandey tiwari joshi kulkarni desai shetty bhat hegde mathew joseph fatima
    begum sultana rahman ali hussain gill kaur
    రమేష్ లక్ష్మి శ్రీనివాస్ వెంకట్ కిరణ్ రెడ్డి నాయుడు రాజు సునీత ప్రసాద్ భవాని సురేష్ మహేష్ గణేష్ రాధ సీత
    रमेश सुनीता प्रिया शर्मा वर्मा कुमार गुप्ता सिंह खान मोहम्मद दीपक अंजलि राम सीता राधा गीता महेश
""")

_FIRST_PERSON = _words_in("""
    i me my mine myself we us our ours
    मैं मेरा मेरी मेरे मुझे मुझको हम हमारा हमारी हमारे हमें
    mai main mera meri mere mujhe hamara hamari hamare hume humein
    నేను నా నాకు నన్ను మేము మా మాకు మమ్మల్ని
    nenu naa naku memu maa maaku
""")


def test_no_common_personal_name_is_in_the_vocabulary() -> None:
    assert not ALLOWED_WORDS & {canon_word(name) for name in _COMMON_NAMES}


def test_no_first_person_pronoun_is_in_the_vocabulary() -> None:
    # Two spellings collide with other languages: Roman Hindi "us" means "that", and English
    # "main" (as in "main branch") is the Roman spelling of the Hindi first-person pronoun.
    expected_collisions = {"us", "main"}
    assert ALLOWED_WORDS & {canon_word(word) for word in _FIRST_PERSON} == expected_collisions


def test_only_known_collisions_are_both_number_words_and_vocabulary() -> None:
    # Ordinary words that are also number words ("do" in English, "ek" as an article, Roman Hindi
    # "saath"/"sath" for "with"). They still count towards the digit limits.
    assert {word for word in ALLOWED_WORDS if digit_yield(word) is not None} == {
        canon_word(word) for word in ("do", "ek", "एक", "oka", "okka", "ఒక", "saath", "sath")
    }


def test_name_cues_are_not_vocabulary() -> None:
    assert not NAME_CUES & ALLOWED_WORDS


def test_identifier_words_are_defined() -> None:
    assert {"otp", "aadhaar", "pan", "cvv", "card", "phone"} <= IDENTIFIER_CONTEXT


# --------------------------------------------------------------------------------------------
# Parity with the verifier's number words
# --------------------------------------------------------------------------------------------


def _load_verifier_normalizer() -> Any:
    path = _REPO_ROOT / "apps" / "voice-orchestrator" / "pipeline" / "number_normalizer.py"
    spec = importlib.util.spec_from_file_location("verifier_number_normalizer_copy", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[spec.name]
    return module


def _expected_yield(module: Any, category: int, value: Any) -> int:
    if category == module._ADD_FRAC or isinstance(value, Fraction):
        return 0
    if category in (
        module._HUND,
        module._THOU,
        module._LAKH,
        module._MILLION,
        module._CRORE,
        module._BILLION,
    ):
        return 0
    if value < 10:
        return 1
    if value < 100:
        return 2
    return 3


def _verifier_table(module: Any) -> Iterator[tuple[str, int]]:
    for word, (category, value) in module._MORPHS.items():
        if category != module._AND:
            yield word, _expected_yield(module, category, value)


def test_every_number_word_the_verifier_knows_is_known_here() -> None:
    module = _load_verifier_normalizer()
    missing = sorted(word for word, _ in _verifier_table(module) if digit_yield(canon_word(word)) is None)
    assert not missing, (
        f"{len(missing)} number words are in the verifier but not in compliance/number_words.py. "
        f"Add them with their digit yield. First few: {missing[:10]}"
    )


def test_digit_yields_match_the_verifier() -> None:
    module = _load_verifier_normalizer()
    wrong = sorted(
        (word, digits, digit_yield(canon_word(word)))
        for word, digits in _verifier_table(module)
        if digit_yield(canon_word(word)) not in (digits, None)
    )
    assert not wrong, f"digit yields differ from the verifier: {wrong[:10]}"


# --------------------------------------------------------------------------------------------
# Checksums
# --------------------------------------------------------------------------------------------


def test_verhoeff_hand_checked_vector() -> None:
    # Worked by hand from the published tables: 236 takes check digit 3, so 2363 passes and 2364 fails.
    assert _verhoeff_valid("2363") is True
    assert _verhoeff_valid("2364") is False
    assert _verhoeff_valid(AADHAAR_VALID) is True


def test_luhn_known_card_test_numbers() -> None:
    assert _luhn_valid(CARD_VISA_TEST) is True
    assert _luhn_valid(CARD_AMEX_TEST) is True
    assert _luhn_valid(CARD_LUHN_INVALID) is False
