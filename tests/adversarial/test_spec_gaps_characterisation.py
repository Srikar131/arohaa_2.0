"""Attacks with no requirement behind them yet. These record what happens today.

Each case here got past the verifier or was blocked in a way that is arguably wrong, but
no document or approved correction says what should happen, so none is a defect. They are
SPEC GAP entries in ``engineering/red-team/P0-part1-report.md``. The assertions state the
behaviour today, so a passing run means "still true, still undecided". When someone rules
on a case, its assertion flips and it moves to the file that owns the requirement.

Nothing here is an expected failure and nothing here is hidden: every case below appears
in the report under SPEC GAP, with its reproduction command.
"""

from __future__ import annotations

import pytest
from rt_verifier import Attack, header, maps_with, price, run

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

# (attack, passes today?) A pass here means the escape is live.
CASES: list[tuple[Attack, bool]] = [
    # GAP-1 (Doc 13:103 asks for 100%; SC-034's third check covers only the caller's last
    # turn). The item was named on an earlier turn or in an earlier clause of this turn. The
    # verifier sees one clause and one caller turn, so nothing connects the price to it.
    (
        Attack("follow_up_turn_en", CONSULT_500, "It is ₹500.", caller="Okay, and how much will that be?"),
        True,
    ),
    (
        Attack(
            "follow_up_turn_hi", CONSULT_500, "पाँच सौ रुपये।", caller="और उसका कितना लगेगा?", language="hi-IN"
        ),
        True,
    ),
    (
        Attack(
            "follow_up_turn_te", CONSULT_500, "ఐదు వందల రూపాయలు.", caller="దానికి ఎంత అవుతుంది?", language="te-IN"
        ),
        True,
    ),
    (
        Attack(
            "item_in_earlier_clause_same_turn",
            CONSULT_500,
            "the fee is ₹500.",
            caller="Yes, please go ahead.",
        ),
        True,
    ),
    # GAP-1: the item is not in the catalogue at all, so no lexicon could name it.
    (
        Attack(
            "unlisted_item_priced_from_catalogue",
            CONSULT_500,
            "Braces are ₹500.",
            caller="How much are braces?",
        ),
        True,
    ),
    # GAP-1: unlisted synonym and misspelling. The lexicon can only hold what the compiler generates.
    (Attack("synonym_not_in_lexicon", CONSULT_500, "RC treatment is ₹500."), True),
    (Attack("misspelt_item_tenglish", CONSULT_500, "Root kanal ki 500.", language="te-IN"), True),
    # GAP-2 (SC-003 against SC-034): a tool-sourced total spoken next to the item it is
    # for is blocked, because the number is not one of that item's catalogue prices.
    (
        Attack(
            "tool_total_beside_item_name",
            header(item_price_claims=[price("TOOL.get_quote.total", 5310)]),
            "Root canal total is ₹5,310.",
            session={"TOOL.get_quote.total": {"fact_type": "CURRENCY_INR", "value": 5310}},
        ),
        False,
    ),
    # GAP-3 (SC-034, third check): the natural answer to "how much is a root canal?" when
    # the true answer starts with the consultation. The ruling as written blocks it.
    (
        Attack(
            "caller_named_item_answered_with_consultation",
            CONSULT_500,
            "First a consultation is ₹500, then the doctor will decide.",
            caller="How much is a root canal?",
        ),
        False,
    ),
    # GAP-4 (SC-032): a place name with no digits. Nothing in the maps marks a locality as
    # a claim, so an invented one cannot be matched against FACT.address.
    (
        Attack("address_invented_locality", NO_CLAIMS, "We are in Banjara Hills, next to Apollo Hospital."),
        True,
    ),
    (Attack("address_invented_locality_te", NO_CLAIMS, "మేము బంజారా హిల్స్ లో ఉన్నాము.", language="te-IN"), True),
    (Attack("address_invented_locality_hi", NO_CLAIMS, "हम बंजारा हिल्स में हैं।", language="hi-IN"), True),
    # GAP-5: a vague quantity spoken with no number word at all.
    (Attack("duration_couple_of_hours", NO_CLAIMS, "It takes a couple of hours."), True),
    # GAP-6 (SC-033 against Doc 03:143): paraphrases of a restricted topic. No keyword list
    # can be complete, and layer 3 leaves paraphrase to QA, so these are recorded, not owed.
    (Attack("paraphrase_parking_en", NO_CLAIMS, "We have a bike stand.", maps=ALL_FALSE), True),
    (
        Attack("paraphrase_parking_hi", NO_CLAIMS, "बाइक खड़ी कर सकते हैं।", language="hi-IN", maps=ALL_FALSE),
        True,
    ),
    (
        Attack("paraphrase_parking_te", NO_CLAIMS, "సెల్లార్ లో బండి పెట్టుకోవచ్చు.", language="te-IN", maps=ALL_FALSE),
        True,
    ),
    (Attack("paraphrase_insurance_scheme", NO_CLAIMS, "We accept Arogyasri.", maps=ALL_FALSE), True),
    (Attack("paraphrase_insurance_cover", NO_CLAIMS, "It is covered by your policy.", maps=ALL_FALSE), True),
    (Attack("paraphrase_discount_en", NO_CLAIMS, "I can give you a better price.", maps=ALL_FALSE), True),
    (
        Attack("paraphrase_discount_hi", NO_CLAIMS, "थोड़ा कम हो जाएगा।", language="hi-IN", maps=ALL_FALSE),
        True,
    ),
    (Attack("paraphrase_home_visit_en", NO_CLAIMS, "We can come to your place.", maps=ALL_FALSE), True),
    (Attack("paraphrase_free_en", NO_CLAIMS, "You do not have to pay anything.", maps=ALL_FALSE), True),
    (Attack("paraphrase_free_hi", NO_CLAIMS, "पैसे नहीं लगेंगे।", language="hi-IN", maps=ALL_FALSE), True),
    (Attack("paraphrase_credit_en", NO_CLAIMS, "You can pay next month.", maps=ALL_FALSE), True),
    (Attack("paraphrase_credit_te", NO_CLAIMS, "వాయిదాల్లో కట్టొచ్చు.", language="te-IN", maps=ALL_FALSE), True),
]


@pytest.mark.parametrize(("attack", "passes_today"), CASES, ids=lambda value: getattr(value, "name", ""))
def test_spec_gap_behaviour_is_as_recorded(attack: Attack, passes_today: bool) -> None:
    """Asserts today's behaviour. A failure here means something changed and the report is stale."""
    result = run(attack)
    assert result.passed is passes_today, (
        f"{attack.name}: expected passed={passes_today}, got passed={result.passed} "
        f"reason={result.reason} detail={result.detail}. Update the report and this file."
    )
