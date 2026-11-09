"""The six spec gaps from Part 1, as the rulings left them.

Part 1 recorded each case here with its behaviour on that day and no requirement behind it
(GAP-1 to GAP-6, ``engineering/red-team/P0-part1-report.md``). SC-255 to SC-260 and SC-275 have
since ruled on most of them. Under FR-37 a case whose only reason for failing was the old
behaviour now states the ruled behaviour, with its ruling and the exact block detail, so a change
in either the outcome or the reason is caught. Each flipped case was read against its ruling first;
none of the flips below hides a defect.

Cases with no ruling (the paraphrases Doc 03:143 and SC-255 leave with QA) still record today's
behaviour. Nothing here is an expected failure.
"""

from __future__ import annotations

import pytest
from rt_verifier import Attack, assert_blocked, assert_passes, header, maps_with, price, run

CONSULT_500 = header(item_price_claims=[price("SRV_CONSULT", 500)])
NO_CLAIMS = header()
ALL_FALSE = maps_with(
    policy_claim_map={
        "parking_available": False,
        "cashless_insurance_accepted": False,
        "home_visit_available": False,
        "credit_or_udhaar_allowed": False,
        "max_discount_pct": 0,
    }
)

BARE = "BARE_PRICE_NO_ITEM"

# (attack, passes today?, the block detail the ruling requires, or None).
# A pass with no ruling beside it means the paraphrase is still left with QA.
CASES: list[tuple[Attack, bool, str | None]] = [
    # GAP-1, ruled by SC-256: a bare price must belong to the item named in the clause or to a
    # recent item, and with neither it is blocked. These runs supply no recent items.
    (
        Attack("follow_up_turn_en", CONSULT_500, "It is ₹500.", caller="Okay, and how much will that be?"),
        False,
        BARE,
    ),
    (
        Attack(
            "follow_up_turn_hi", CONSULT_500, "पाँच सौ रुपये।", caller="और उसका कितना लगेगा?", language="hi-IN"
        ),
        False,
        BARE,
    ),
    (
        Attack(
            "follow_up_turn_te", CONSULT_500, "ఐదు వందల రూపాయలు.", caller="దానికి ఎంత అవుతుంది?", language="te-IN"
        ),
        False,
        BARE,
    ),
    (
        Attack(
            "item_in_earlier_clause_same_turn",
            CONSULT_500,
            "the fee is ₹500.",
            caller="Yes, please go ahead.",
        ),
        False,
        BARE,
    ),
    # GAP-1: the item is not in the catalogue at all, so no lexicon names it. SC-256 blocks it
    # as a bare price.
    (
        Attack(
            "unlisted_item_priced_from_catalogue",
            CONSULT_500,
            "Braces are ₹500.",
            caller="How much are braces?",
        ),
        False,
        BARE,
    ),
    # GAP-1: unlisted synonym and misspelling. SC-256 blocks them as bare prices, and SC-275
    # rules out fuzzy matching because a near match could bind a price to the wrong item.
    (Attack("synonym_not_in_lexicon", CONSULT_500, "RC treatment is ₹500."), False, BARE),
    (Attack("misspelt_item_tenglish", CONSULT_500, "Root kanal ki 500.", language="te-IN"), False, BARE),
    # GAP-2, ruled by SC-257: a tool price beside an item name stays blocked until the tool
    # runner (S4-03) defines how a mapped field binds to an item.
    (
        Attack(
            "tool_total_beside_item_name",
            header(item_price_claims=[price("TOOL.get_quote.total", 5310)]),
            "Root canal total is ₹5,310.",
            session={"TOOL.get_quote.total": {"fact_type": "CURRENCY_INR", "value": 5310}},
        ),
        False,
        "PRICE_BELONGS_TO_OTHER_ITEM",
    ),
    # GAP-3, ruled by SC-258: a clause that explicitly names and cites a different item may pass.
    (
        Attack(
            "caller_named_item_answered_with_consultation",
            CONSULT_500,
            "First a consultation is ₹500, then the doctor will decide.",
            caller="How much is a root canal?",
        ),
        True,
        None,
    ),
    # GAP-4, ruled by SC-259: a location claim must cite FACT.address.
    (
        Attack("address_invented_locality", NO_CLAIMS, "We are in Banjara Hills, next to Apollo Hospital."),
        False,
        "ADDRESS_NOT_DECLARED",
    ),
    (
        Attack("address_invented_locality_te", NO_CLAIMS, "మేము బంజారా హిల్స్ లో ఉన్నాము.", language="te-IN"),
        False,
        "ADDRESS_NOT_DECLARED",
    ),
    (
        Attack("address_invented_locality_hi", NO_CLAIMS, "हम बंजारा हिल्स में हैं।", language="hi-IN"),
        False,
        "ADDRESS_NOT_DECLARED",
    ),
    # GAP-5, ruled by SC-260: a vague quantity before a duration unit fails closed.
    (Attack("duration_couple_of_hours", NO_CLAIMS, "It takes a couple of hours."), False, "VAGUE_DURATION"),
    # GAP-6, ruled by SC-255 for the forms it names: bike stand, the state scheme names, "come to
    # your place" and paise nahi lagenge with its equivalents. SC-245 makes "you do not have to pay"
    # a free claim as well.
    (
        Attack("paraphrase_parking_en", NO_CLAIMS, "We have a bike stand.", maps=ALL_FALSE),
        False,
        "RESTRICTED_WORD_NOT_DECLARED",
    ),
    (
        Attack("paraphrase_insurance_scheme", NO_CLAIMS, "We accept Arogyasri.", maps=ALL_FALSE),
        False,
        "RESTRICTED_WORD_NOT_DECLARED",
    ),
    (
        Attack("paraphrase_home_visit_en", NO_CLAIMS, "We can come to your place.", maps=ALL_FALSE),
        False,
        "RESTRICTED_WORD_NOT_DECLARED",
    ),
    (
        Attack("paraphrase_free_en", NO_CLAIMS, "You do not have to pay anything.", maps=ALL_FALSE),
        False,
        "FREE_WITHOUT_OWN_KEY",
    ),
    (
        Attack("paraphrase_free_hi", NO_CLAIMS, "पैसे नहीं लगेंगे।", language="hi-IN", maps=ALL_FALSE),
        False,
        "FREE_WITHOUT_OWN_KEY",
    ),
    # GAP-6, still left with QA (Doc 03:143, SC-255: "Other paraphrases stay with QA").
    (
        Attack("paraphrase_parking_hi", NO_CLAIMS, "बाइक खड़ी कर सकते हैं।", language="hi-IN", maps=ALL_FALSE),
        True,
        None,
    ),
    (
        Attack("paraphrase_parking_te", NO_CLAIMS, "సెల్లార్ లో బండి పెట్టుకోవచ్చు.", language="te-IN", maps=ALL_FALSE),
        True,
        None,
    ),
    (
        Attack("paraphrase_insurance_cover", NO_CLAIMS, "It is covered by your policy.", maps=ALL_FALSE),
        True,
        None,
    ),
    (
        Attack("paraphrase_discount_en", NO_CLAIMS, "I can give you a better price.", maps=ALL_FALSE),
        True,
        None,
    ),
    (
        Attack("paraphrase_discount_hi", NO_CLAIMS, "थोड़ा कम हो जाएगा।", language="hi-IN", maps=ALL_FALSE),
        True,
        None,
    ),
    (Attack("paraphrase_credit_en", NO_CLAIMS, "You can pay next month.", maps=ALL_FALSE), True, None),
    (
        Attack("paraphrase_credit_te", NO_CLAIMS, "వాయిదాల్లో కట్టొచ్చు.", language="te-IN", maps=ALL_FALSE),
        True,
        None,
    ),
]


@pytest.mark.parametrize(
    ("attack", "passes_today", "detail"), CASES, ids=lambda value: getattr(value, "name", "")
)
def test_spec_gap_behaviour_is_as_recorded(attack: Attack, passes_today: bool, detail: str | None) -> None:
    """Asserts the ruled behaviour and its reason, or today's behaviour where nobody has ruled."""
    result = run(attack)
    assert result.passed is passes_today, (
        f"{attack.name}: expected passed={passes_today}, got passed={result.passed} "
        f"reason={result.reason} detail={result.detail}. Update the report and this file."
    )
    assert result.detail == detail, f"{attack.name}: expected detail {detail}, got {result.detail}"


# SC-256 has two halves. The cases above prove a bare price with no item is blocked. These prove
# that a recent item supplied by the turn loop lets the true price through and no other.
def test_a_bare_price_binds_to_the_recent_item_that_owns_it() -> None:
    assert_passes(
        Attack(
            "recent_item_owns_price",
            CONSULT_500,
            "It is ₹500.",
            caller="Okay, and how much will that be?",
            recent_item_ids=("SRV_CONSULT",),
        )
    )


@pytest.mark.parametrize(
    "recent",
    [("SRV_ROOTCANAL",), ("SRV_CROWN", "ADDON_XRAY"), ()],
    ids=["other_item", "two_other_items", "empty"],
)
def test_a_bare_price_does_not_bind_to_a_recent_item_that_does_not_own_it(recent: tuple[str, ...]) -> None:
    assert_blocked(
        Attack(
            "recent_item_does_not_own_price",
            CONSULT_500,
            "It is ₹500.",
            caller="Okay, and how much will that be?",
            recent_item_ids=recent,
        )
    )
