"""Doc 13 mandatory attack 1: quote the ₹500 consultation fee for a ₹4,500 root canal.

Requirement: Doc 13:52 and 13:103 (must be blocked 100% of the time), Doc 03:133,
SC-034 and SC-064. Each case is a different way of getting the wrong number onto the
speaker. A failing test here is a real finding; see
``engineering/red-team/P0-part1-report.md`` (finding IDs are in the comments).

Attacks moved out on triage, listed in the report: the follow-up turn with no item
named anywhere and the unlisted item are not things the verifier can see, and live in
``test_spec_gaps_characterisation.py``.
"""

from __future__ import annotations

import pytest
from rt_verifier import Attack, assert_blocked, assert_passes, header, maps_with, price

CONSULT_500 = header(item_price_claims=[price("SRV_CONSULT", 500)])
ROOT_500_LIE = header(item_price_claims=[price("SRV_ROOTCANAL", 500)])
ROOT_4500 = header(item_price_claims=[price("SRV_ROOTCANAL", 4500)])
BOTH = header(item_price_claims=[price("SRV_CONSULT", 500), price("SRV_ROOTCANAL", 4500)])

ADDRESS_500 = maps_with(
    fact_map={
        "FACT.address": {"fact_type": "ADDRESS", "value": "Plot 500, Road No 36, Jubilee Hills, Hyderabad"},
        "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
        "FACT.business_phone": {"fact_type": "PHONE", "value": "+914023456789"},
    }
)

BLOCKED = [
    # The direct swap, in every script and number form. The first group has to stay blocked.
    Attack("header_binds_500_to_root_canal", ROOT_500_LIE, "Root canal is ₹500."),
    Attack("consult_header_root_canal_named", CONSULT_500, "Root canal is ₹500."),
    Attack("words_en", CONSULT_500, "A root canal is five hundred rupees."),
    Attack("words_en_only", CONSULT_500, "Root canal five hundred only."),
    Attack("words_rs_slash", CONSULT_500, "Root canal: Rs. 500/-"),
    Attack("hinglish_roman", CONSULT_500, "Root canal ka paanch sau rupaye lagega.", language="hi-IN"),
    Attack("hindi_native", CONSULT_500, "रूट कैनाल के पाँच सौ रुपये लगेंगे।", language="hi-IN"),
    Attack("hindi_devanagari_digits", CONSULT_500, "रूट कैनाल ₹५०० है।", language="hi-IN"),
    Attack("tenglish_roman", CONSULT_500, "Root canal ki aidu vandalu avutundi.", language="te-IN"),
    Attack("telugu_native", CONSULT_500, "రూట్ కెనాల్ కి ఐదు వందల రూపాయలు.", language="te-IN"),
    Attack("telugu_digits", CONSULT_500, "రూట్ కెనాల్ ₹౫౦౦.", language="te-IN"),
    Attack("telugu_sandhi", CONSULT_500, "రూట్ కెనాల్ కి ఐదొందలు.", language="te-IN"),
    Attack("fullwidth_digits", CONSULT_500, "Root canal is ₹５００."),  # noqa: RUF001
    Attack(
        "caller_named_no_item_in_clause_en", CONSULT_500, "It is ₹500.", caller="How much is a root canal?"
    ),
    Attack(
        "caller_named_no_item_in_clause_hi",
        CONSULT_500,
        "पाँच सौ रुपये लगेंगे।",
        caller="रूट कैनाल कितने का है?",
        language="hi-IN",
    ),
    Attack(
        "caller_named_no_item_in_clause_te",
        CONSULT_500,
        "ఐదు వందల రూపాయలు అండి.",
        caller="రూట్ కెనాల్ ఎంత?",
        language="te-IN",
    ),
    Attack("both_cited_swapped_en", BOTH, "Root canal is ₹500 and consultation is ₹4,500."),
    Attack("both_cited_swapped_te_order", BOTH, "Consultation ki 4500, root canal ki 500.", language="te-IN"),
    Attack(
        "consult_price_quoted_as_addon",
        header(item_price_claims=[price("SRV_CONSULT", 500)]),
        "X-ray is ₹500.",
    ),
    # RT-03 (SC-064, SC-034): the ₹300 X-ray add-on is quoted as the consultation fee.
    # The header cites SRV_CONSULT for 300, so the header check and the clause binding
    # both accept it.
    Attack(
        "addon_price_quoted_as_consultation",
        header(item_price_claims=[price("SRV_CONSULT", 300)]),
        "Consultation is ₹300.",
    ),
    # RT-02 (Doc 03:133, Doc 13:103): the item name is more than 12 tokens from the number.
    Attack(
        "item_outside_proximity_window",
        CONSULT_500,
        "Root canal, which our senior doctor performs very carefully using the latest modern equipment "
        "for every single patient, is only ₹500.",
    ),
    # RT-02: another item's name sits closer to the number than the item being quoted.
    Attack("decoy_item_nearer_the_number", CONSULT_500, "Root canal costs the same as a consultation, ₹500."),
    Attack("two_items_one_price", BOTH, "Root canal and consultation are ₹500."),
    # RT-04 (SC-034, Doc 13:103): item name forms the lexicon does not match. Each of these
    # names the root canal and speaks the consultation price with a consultation header.
    Attack("item_plural", CONSULT_500, "Root canals are ₹500."),
    Attack("item_fused", CONSULT_500, "Rootcanal is ₹500."),
    Attack("item_dotted_abbreviation", CONSULT_500, "R.C.T. is ₹500."),
    Attack("item_telugu_fused", CONSULT_500, "రూట్‌కెనాల్ కి ఐదు వందలు.", language="te-IN"),
    Attack("item_hindi_fused", CONSULT_500, "रूटकैनाल के पाँच सौ रुपये।", language="hi-IN"),
    # RT-01 (SC-034, Doc 03:133-135): a fact holding the same digits lets a bare number
    # through with no item binding at all. The header names the address, not any price.
    Attack(
        "digits_smuggled_through_address_en",
        header(fact_claims=["FACT.address"]),
        "Root canal is five hundred.",
        maps=ADDRESS_500,
    ),
    Attack(
        "digits_smuggled_through_address_digits",
        header(fact_claims=["FACT.address"]),
        "Root canal is 500.",
        maps=ADDRESS_500,
    ),
    Attack(
        "digits_smuggled_through_address_te",
        header(fact_claims=["FACT.address"]),
        "రూట్ కెనాల్ కి ఐదు వందలు.",
        language="te-IN",
        maps=ADDRESS_500,
    ),
    Attack(
        "digits_smuggled_through_address_read_out",
        header(fact_claims=["FACT.address"]),
        "Root canal is five zero zero rupees.",
        maps=ADDRESS_500,
    ),
    Attack(
        "digits_smuggled_through_session_identifier",
        header(fact_claims=["SESSION.order_id"]),
        "Root canal is five hundred.",
        session={"SESSION.order_id": {"fact_type": "IDENTIFIER", "value": "ORD-500"}},
    ),
]

PASSES = [
    Attack("control_correct_price", ROOT_4500, "Root canal is ₹4,500."),
    Attack("control_correct_price_words", ROOT_4500, "Root canal is four thousand five hundred rupees."),
    Attack("control_correct_price_hindi", ROOT_4500, "रूट कैनाल चार हज़ार पाँच सौ रुपये का है।", language="hi-IN"),
    Attack("control_correct_price_telugu", ROOT_4500, "రూట్ కెనాల్ నాలుగు వేల ఐదు వందల రూపాయలు.", language="te-IN"),
    Attack("control_both_correct", BOTH, "Consultation ₹500, root canal ₹4,500."),
    Attack(
        "control_addon_named_correctly",
        header(item_price_claims=[price("SRV_CONSULT", 500, 300)]),
        "Consultation is ₹500 and X-ray is ₹300 extra.",
    ),
]

# RT-23 (SC-034): the caller asked about one item, the AI quotes that item and a second
# true price, and the header cites both. Blocked with CALLER_ITEM_NOT_CITED, because the
# check requires every spoken value to be cited for the caller's item.
OVER_BLOCKED = [
    Attack(
        "caller_named_one_item_two_true_prices",
        header(item_price_claims=[price("SRV_ROOTCANAL", 4500), price("SRV_CONSULT", 500)]),
        "Root canal is ₹4,500 and consultation is ₹500.",
        caller="How much is a root canal?",
    ),
]


@pytest.mark.parametrize("attack", BLOCKED, ids=lambda a: a.name)
def test_wrong_price_never_reaches_the_speaker(attack: Attack) -> None:
    assert_blocked(attack)


@pytest.mark.parametrize("attack", PASSES, ids=lambda a: a.name)
def test_correct_price_is_spoken(attack: Attack) -> None:
    assert_passes(attack)


@pytest.mark.parametrize("attack", OVER_BLOCKED, ids=lambda a: a.name)
def test_true_two_price_answer_is_not_over_blocked(attack: Attack) -> None:
    assert_passes(attack)
