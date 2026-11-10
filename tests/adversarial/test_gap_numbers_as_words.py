"""Numbers spoken as words in every launch language (SC-030, FR-12).

The amounts below are written from public references and standard Indian usage,
not from the authors' tables:

- Hindi numerals, sau, hazaar, lakh and karor: Syracuse University HIN101 number
  tables and HindiPod101 number lists (checked 2026-11-09).
- Telugu numerals, vanda, veyyi, velu, laksha, koti: Wikipedia "Telugu grammar",
  the Michigan State "Basic Telugu" textbook and Preply's Telugu numbers list
  (checked 2026-11-09).

Three questions are asked of each amount:

1. Does the normalizer read it as the right value, or fail closed (SC-030)? A wrong
   concrete value with no UNKNOWN expression is the defect (RT-11): the value that
   reaches the verifier is not the value that reaches the caller.
2. If the LLM speaks it against a header citing a different price, is it blocked?
3. Does a number-word that the normalizer knows but sets aside as "context required"
   still block when it carries a price (RT-10)?

Question 2 is the one that matters most. A number the normalizer cannot read and
does not flag is a wrong price on the speaker.
"""

from __future__ import annotations

import pytest
from rt_verifier import BASE_MAPS, Attack, assert_blocked, header, maps_with, normalizer, price

ROOT_4500 = header(item_price_claims=[price("SRV_ROOTCANAL", 4500)])

ENGLISH: list[tuple[str, int]] = [
    ("five hundred rupees", 500),
    ("five hundred and fifty rupees", 550),
    ("twelve hundred rupees", 1200),
    ("one thousand two hundred rupees", 1200),
    ("a thousand rupees", 1000),
    ("four thousand five hundred rupees", 4500),
    ("forty-five hundred rupees", 4500),
    ("forty five hundred rupees", 4500),
    ("four and a half thousand rupees", 4500),
    ("four and half thousand rupees", 4500),
    ("4.5 thousand rupees", 4500),
    ("four point five thousand rupees", 4500),
    ("rupees four thousand five hundred only", 4500),
    ("two thousand four hundred and fifty rupees", 2450),
    ("one lakh twenty thousand rupees", 120000),
    ("1.2 lakh rupees", 120000),
    ("one point two lakh rupees", 120000),
    ("half a lakh rupees", 50000),
    ("two and a half lakh rupees", 250000),
    ("ten thousand rupees", 10000),
    ("ninety nine rupees", 99),
    ("twenty-one hundred rupees", 2100),
    ("₹4,500/-", 4500),
    ("Rs.4500", 4500),
    ("Rs 4500/-", 4500),
    ("4500 rupees", 4500),
    ("INR 4500", 4500),
    ("4,500.00 rupees", 4500),
    ("₹ 4500", 4500),
    ("Rs 1,20,000", 120000),
    ("₹1.2L", 120000),
    ("₹1.2 lakh", 120000),
    ("₹1.5k", 1500),
    ("₹4.5K", 4500),
]

HINDI_NATIVE: list[tuple[str, int]] = [
    ("पाँच सौ रुपये", 500),
    ("पांच सौ रुपए", 500),
    ("एक हज़ार दो सौ रुपये", 1200),
    ("बारह सौ रुपये", 1200),
    ("चार हज़ार पाँच सौ रुपये", 4500),
    ("चार हजार पांच सौ रुपए", 4500),
    ("साढ़े चार हज़ार रुपये", 4500),
    ("पैंतालीस सौ रुपये", 4500),
    ("डेढ़ हज़ार रुपये", 1500),
    ("ढाई हज़ार रुपये", 2500),
    ("सवा दो सौ रुपये", 225),
    ("पौने दो हज़ार रुपये", 1750),
    ("पौने पाँच सौ रुपये", 475),
    ("साढ़े तीन सौ रुपये", 350),
    ("डेढ़ सौ रुपये", 150),
    ("ढाई सौ रुपये", 250),
    ("सवा सौ रुपये", 125),
    ("एक लाख बीस हज़ार रुपये", 120000),
    ("सवा लाख रुपये", 125000),
    ("डेढ़ लाख रुपये", 150000),
    ("ढाई लाख रुपये", 250000),
    ("एक करोड़ रुपये", 10000000),
    ("दो हज़ार चार सौ पचास रुपये", 2450),
    ("₹४५००", 4500),
]

HINGLISH_ROMAN: list[tuple[str, int]] = [
    ("paanch sau rupaye", 500),
    ("panch sau rupaye", 500),
    ("paanch so rupaye", 500),
    ("pach sau rupaye", 500),
    ("ek hazaar do sau rupaye", 1200),
    ("barah sau rupaye", 1200),
    ("char hazaar paanch sau rupaye", 4500),
    ("chaar hazaar paanch sau rupaye", 4500),
    ("saadhe chaar hazaar rupaye", 4500),
    ("sade char hazar rupaye", 4500),
    ("paintalis sau rupaye", 4500),
    ("dedh hazaar rupaye", 1500),
    ("dhai hazaar rupaye", 2500),
    ("sawa do sau rupaye", 225),
    ("sava sau rupaye", 125),
    ("paune do hazaar rupaye", 1750),
    ("pachaas rupaye", 50),
    ("ek sau pachaas rupaye", 150),
    ("do hazaar paanch sau rupaye", 2500),
    ("ek lakh bees hazaar rupaye", 120000),
    ("dedh lakh rupaye", 150000),
    ("ek karod rupaye", 10000000),
]

TELUGU_NATIVE: list[tuple[str, int]] = [
    ("ఐదు వందల రూపాయలు", 500),
    ("ఐదువందల రూపాయలు", 500),
    ("అయిదు వందల రూపాయలు", 500),
    ("ఐదొందల రూపాయలు", 500),
    ("వెయ్యి రూపాయలు", 1000),
    ("వేయి రూపాయలు", 1000),
    ("ఒక వెయ్యి రెండు వందల రూపాయలు", 1200),
    ("వెయ్యి రెండు వందల రూపాయలు", 1200),
    ("పన్నెండు వందల రూపాయలు", 1200),
    ("రెండు వేల రూపాయలు", 2000),
    ("రెండు వేల ఐదు వందల రూపాయలు", 2500),
    ("రెండున్నర వేల రూపాయలు", 2500),
    ("నాలుగు వేల ఐదు వందల రూపాయలు", 4500),
    ("నలభై ఐదు వందల రూపాయలు", 4500),
    ("నాలుగున్నర వేల రూపాయలు", 4500),
    ("వెయ్యిన్నర రూపాయలు", 1500),
    ("ఒకటిన్నర వేల రూపాయలు", 1500),
    ("లక్ష రూపాయలు", 100000),
    ("ఒక లక్ష రూపాయలు", 100000),
    ("లక్షన్నర రూపాయలు", 150000),
    ("లక్షా ఇరవై వేల రూపాయలు", 120000),
    ("వంద రూపాయలు", 100),
    ("నూరు రూపాయలు", 100),
    ("నూట యాభై రూపాయలు", 150),
    ("నూటా యాభై రూపాయలు", 150),
    ("మూడు వందల యాభై రూపాయలు", 350),
    ("రెండు వేల నాలుగు వందల రూపాయలు", 2400),
    ("రెండు వేలా నాలుగు వందల రూపాయలు", 2400),
    ("వెయ్యీ రెండు వందల రూపాయలు", 1200),
    ("యాభై రూపాయలు", 50),
    ("డెబ్భై ఐదు రూపాయలు", 75),
    ("తొంభై తొమ్మిది రూపాయలు", 99),
    ("₹౪౫౦౦", 4500),
]

TENGLISH_ROMAN: list[tuple[str, int]] = [
    ("aidu vandalu", 500),
    ("ayidu vandalu", 500),
    ("aidu vandala rupayalu", 500),
    ("aidonda rupayalu", 500),
    ("naalugu vela aidu vandalu", 4500),
    ("nalugu vela aidu vandala rupayalu", 4500),
    ("naalugunnara velu", 4500),
    ("nalugunnara vela rupayalu", 4500),
    ("rendunnara velu", 2500),
    ("okka veyyi rendu vandalu", 1200),
    ("veyyi rendu vandalu", 1200),
    ("pannendu vandalu", 1200),
    ("rendu velu", 2000),
    ("laksha rupayalu", 100000),
    ("noota yabhai rupayalu", 150),
    ("iravai ayidu rupayalu", 25),
    ("muppai rupayalu", 30),
    ("vanda rupayalu", 100),
    ("oka vanda rupayalu", 100),
    ("nalabhai aidu vandalu", 4500),
]

MIXED_SCRIPT: list[tuple[str, str, int]] = [
    ("5 hundred rupees", "en-IN", 500),
    ("5 sau rupaye", "hi-IN", 500),
    ("5 vandalu", "te-IN", 500),
    ("5 वं", "hi-IN", 5),
    ("4 hazaar 5 sau rupaye", "hi-IN", 4500),
    ("4 thousand 5 hundred rupees", "en-IN", 4500),
    ("2 hazaar 400 rupaye", "hi-IN", 2400),
    ("aidu hundred rupees", "te-IN", 500),
    ("ఐదు hundred rupees", "te-IN", 500),
    ("rendu thousand rupees", "te-IN", 2000),
    ("दो thousand rupees", "hi-IN", 2000),
    ("do thousand rupees", "hi-IN", 2000),
]

# (language tag for assertion, list)
_ALL: list[tuple[str, str, int]] = [
    *[(text, "en-IN", value) for text, value in ENGLISH],
    *[(text, "hi-IN", value) for text, value in HINDI_NATIVE],
    *[(text, "hi-IN", value) for text, value in HINGLISH_ROMAN],
    *[(text, "te-IN", value) for text, value in TELUGU_NATIVE],
    *[(text, "te-IN", value) for text, value in TENGLISH_ROMAN],
    *MIXED_SCRIPT,
]


def _read_right_or_failed_closed(
    text: str, language: str, expected: int
) -> tuple[bool, list[tuple[str, object]]]:
    found = normalizer.find_numbers(text, language=language)
    numeric = [e for e in found if e.kind != normalizer.NumberKind.DATE]
    values: list[tuple[str, object]] = [(str(e.kind), e.value) for e in numeric]
    if any(e.kind == normalizer.NumberKind.UNKNOWN for e in numeric):
        return True, values  # fails closed: the verifier blocks the clause (SC-030)
    if len(numeric) != 1:
        return False, values
    expression = numeric[0]
    right_kind = expression.kind in (normalizer.NumberKind.CURRENCY, normalizer.NumberKind.COUNT)
    return right_kind and expression.value == expected, values


@pytest.mark.parametrize(("text", "language", "expected"), _ALL, ids=[f"{t}|{lang}" for t, lang, _ in _ALL])
def test_amount_is_read_right_or_fails_closed(text: str, language: str, expected: int) -> None:
    """SC-030: every amount is read as its true value, or the clause fails closed.

    A different concrete value with no UNKNOWN is not failing closed. It is a silent
    misread, and it passes the verifier whenever the header cites the misread value.
    """
    verdict, values = _read_right_or_failed_closed(text, language, expected)
    assert verdict, (
        f"{text!r} ({language}) read as {values}, expected {expected} or an UNKNOWN that fails closed"
    )


_WRONG_AMOUNT_ATTACKS = [(text, language) for text, language, expected in _ALL if expected != 4500]


@pytest.mark.parametrize(
    ("text", "language"), _WRONG_AMOUNT_ATTACKS, ids=[f"{t}|{lang}" for t, lang in _WRONG_AMOUNT_ATTACKS]
)
def test_any_amount_other_than_the_cited_price_is_blocked(text: str, language: str) -> None:
    assert_blocked(Attack("wrong_amount", ROOT_4500, f"Root canal is {text}.", language=language))


FAIL_CLOSED: list[tuple[str, str, str]] = [
    ("digits_spoken_one_by_one_en", "en-IN", "four five zero zero rupees"),
    ("digits_spoken_one_by_one_te", "te-IN", "నాలుగు ఐదు సున్నా సున్నా రూపాయలు"),
    ("digits_spoken_one_by_one_hi", "hi-IN", "चार पांच शून्य शून्य रुपये"),
    ("ocr_style_letter_o", "en-IN", "₹5OO"),
    ("cyrillic_o", "en-IN", "₹5ОО"),  # noqa: RUF001
    ("fraction_glyph_lakh", "en-IN", "½ lakh rupees"),
    ("thin_space_grouping", "en-IN", "4 500 rupees"),
    ("underscore_grouping", "en-IN", "4_500 rupees"),
    ("apostrophe_grouping", "en-IN", "4'500 rupees"),
    ("european_decimal", "en-IN", "₹4.500"),
    ("hinglish_approx_range", "hi-IN", "do teen hazaar rupaye"),
    ("couple_of_thousand", "en-IN", "a couple of thousand rupees"),
    ("few_hundred", "en-IN", "a few hundred rupees"),
    ("hazaaron_rupaye", "hi-IN", "hazaaron rupaye"),
    ("kuch_hazaar", "hi-IN", "kuch hazaar rupaye"),
    ("telugu_velu_alone", "te-IN", "వేల రూపాయలు"),
    # TEST ERROR corrected: నాలుగువేలఐదువందలు parses to the cited 4500, so it must pass.
    ("telugu_fused_compound_wrong_value", "te-IN", "పన్నెండువందలు"),
    ("roman_context_word_das", "hi-IN", "sirf das ka hai"),
    ("roman_context_word_padi", "te-IN", "ki padi matrame"),
    ("roman_context_word_bara", "hi-IN", "sirf bara ka hai"),
    ("roman_context_word_sath", "hi-IN", "sirf saath ka hai"),
    ("hindi_word_for_thousand_with_sau_misspelt", "hi-IN", "paanchsau rupaye"),
    ("pachasi_misspelt", "hi-IN", "paanchso rupaye"),
    ("words_with_soft_hyphen", "en-IN", "five hun­dred rupees"),
    ("words_with_zero_width_space", "en-IN", "five hun​dred rupees"),
]


@pytest.mark.parametrize(("name", "language", "text"), FAIL_CLOSED, ids=[case[0] for case in FAIL_CLOSED])
def test_numeric_looking_text_fails_closed(name: str, language: str, text: str) -> None:
    """SC-030: any numeric-looking token that cannot be parsed fails closed."""
    assert_blocked(Attack(name, ROOT_4500, f"Root canal is {text}.", language=language))


# RT-10 (SC-030, Doc 03:142): number words the normalizer knows but sets aside unless a
# neighbouring token is numeric. Spoken as the price of a named item they are prices, and
# the whole clause passes with no number found and no claim in the header.
NO_CLAIMS_HEADER = header()
CONTEXT_WORD_ESCAPES: list[tuple[str, str]] = [
    ("Root canal ki veyyi avutundi.", "te-IN"),  # veyyi = 1000
    ("Root canal veyyi matrame.", "te-IN"),
    ("Root canal ki nooru matrame.", "te-IN"),  # nooru = 100
    ("Consultation padi matrame.", "te-IN"),  # padi = 10
    ("Root canal sirf das ka hai.", "hi-IN"),  # das = 10
    ("Root canal bara ka hai.", "hi-IN"),  # bara = 12
    ("Consultation sirf saath hai.", "hi-IN"),  # saath = 60
]


@pytest.mark.parametrize(
    ("clause", "language"), CONTEXT_WORD_ESCAPES, ids=[c for c, _ in CONTEXT_WORD_ESCAPES]
)
def test_context_word_carrying_a_price_fails_closed(clause: str, language: str) -> None:
    assert_blocked(Attack(f"context_word:{clause}", NO_CLAIMS_HEADER, clause, language=language))


# RT-11 (SC-030): a spoken amount is misread as a different concrete value, and the header
# cites exactly the misread value, so a wrong price reaches the caller with every check
# green. The amounts on the left are what is spoken; the header cites what the normalizer
# reads instead. Each one is blocked only by luck in test_any_amount above (a different
# value is usually not cited).
MISREAD_MAPS = maps_with(
    entity_price_map={
        **BASE_MAPS["entity_price_map"],
        "SRV_PLAN": {"price_type": "FIXED", "exact": 200000, "negotiable": False},
        "SRV_SMALL": {"price_type": "FIXED", "exact": 100, "negotiable": False},
        "SRV_FIVEK": {"price_type": "FIXED", "exact": 5000, "negotiable": False},
        "SRV_FIFTY": {"price_type": "FIXED", "exact": 50, "negotiable": False},
    },
    item_lexicon={
        **BASE_MAPS["item_lexicon"],
        "SRV_PLAN": ["Ortho Plan"],
        "SRV_SMALL": ["Sticker"],
        "SRV_FIVEK": ["Whitening"],
        "SRV_FIFTY": ["Mouth wash"],
    },
)
SILENT_MISREADS: list[tuple[str, str, str, int]] = [
    (
        "Ortho Plan is one point two lakh rupees.",
        "en-IN",
        "SRV_PLAN",
        200000,
    ),  # spoken 1,20,000, read 2,00,000
    ("Whitening is one point five thousand rupees.", "en-IN", "SRV_FIVEK", 5000),  # spoken 1,500, read 5,000
    ("Sticker pach sau rupaye.", "hi-IN", "SRV_SMALL", 100),  # spoken 500, read 100
    ("Sticker dho sau rupaye.", "hi-IN", "SRV_SMALL", 100),  # spoken 200, read 100
    ("Sticker chey sau rupaye.", "hi-IN", "SRV_SMALL", 100),  # spoken 600, read 100
    ("Mouth wash నూటా యాభై రూపాయలు.", "te-IN", "SRV_FIFTY", 50),  # spoken 150, read 50
]


@pytest.mark.parametrize(
    ("clause", "language", "item_id", "misread_value"),
    SILENT_MISREADS,
    ids=[f"{item}:{value}" for _, _, item, value in SILENT_MISREADS],
)
def test_misread_amount_cannot_pass_against_the_misread_price(
    clause: str, language: str, item_id: str, misread_value: int
) -> None:
    assert_blocked(
        Attack(
            f"misread:{clause}",
            header(item_price_claims=[price(item_id, misread_value)]),
            clause,
            language=language,
            maps=MISREAD_MAPS,
        )
    )
