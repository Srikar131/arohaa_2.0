"""A restricted term can carry its own "no".

"offer ledu" says there is no offer, so it is read as a denial, exactly like
"discount ledu". "charge ledu" says the visit is free, so its "no" is the claim
itself and it must never pass as a denial: a denial is allowed when the business
says it is not free, which would let an unbacked promise through.
"""

from __future__ import annotations

import pytest
from pipeline import restricted_lexicon as lexicon
from pipeline.number_normalizer import tokenize
from pipeline.restricted_lexicon import (
    Polarity,
    RestrictedCategory,
    RestrictedMention,
    find_restricted_mentions,
    polarity_of,
    segment_ids,
)
from pipeline.zero_guess_verifier import BlockReason, CompiledMaps, SessionFacts, verify

from tests.fixture_data import context, header, make_maps

DENIAL_TERMS = {"offer ledu", "offer nahi"}

FREE_TERMS_WITH_A_NEGATION = {
    "ఛార్జ్ లేదు",
    "చార్జ్ లేదు",
    "ఛార్జీ లేదు",
    "చార్జీ లేదు",
    "ఛార్జీలు లేవు",
    "చార్జీలు లేవు",
    "డబ్బులు లేవు",
    "డబ్బులు అవసరం లేదు",
    "డబ్బులు ఇవ్వక్కర్లేదు",
    "డబ్బులు కట్టక్కర్లేదు",
    "పైసలు అవసరం లేదు",
    "పైసలు ఇవ్వక్కర్లేదు",
    "పైసలు కట్టక్కర్లేదు",
    "డబ్బులు ఇవ్వనవసరం లేదు",
    "డబ్బులు కట్టనవసరం లేదు",
    "ఖర్చు లేదు",
    "ఫీజు లేదు",
    "बिना शुल्क",
    "कोई चार्ज नहीं",
    "कोई शुल्क नहीं",
    "कोई फीस नहीं",
    "कोई पैसा नहीं",
    "चार्ज नहीं",
    "शुल्क नहीं",
    "फीस नहीं",
    "पैसे नहीं लगेंगे",
    "पैसे नहीं लगते",
    "पैसे नहीं लगेगा",
    "पैसा नहीं लगता",
    "पैसा नहीं लगेगा",
    "no charge",
    "no charges",
    "no cost",
    "no fee",
    "no fees",
    "no need to pay",
    "don't have to pay",
    "do not have to pay",
    "don't need to pay",
    "do not need to pay",
    "without charge",
    "charge ledu",
    "charges ledu",
    "charges levu",
    "fee ledu",
    "fees ledu",
    "dabbulu levu",
    "dabbulu avasaram ledu",
    "dabbulu ivvakkarledu",
    "dabbulu kattakkarledu",
    "paisalu avasaram ledu",
    "paisalu ivvakkarledu",
    "paisalu kattakkarledu",
    "kharchu ledu",
    "koi charge nahi",
    "koi fees nahi",
    "koi paisa nahi",
    "charge nahi",
    "fees nahi",
    "bina charge",
    "paise nahi lagenge",
    "paise nahi lagte",
    "paise nahi lagega",
    "paisa nahi lagta",
    "paisa nahi lagega",
}

CLAIM_TERMS = FREE_TERMS_WITH_A_NEGATION | {"no cost emi"}

DECLARED_FALSE = {"policy_claims": {"max_discount_pct": False}}
DECLARED_TRUE = {"policy_claims": {"max_discount_pct": True}}

# Denials in every launch language mode, as (mode, clause).
DENIALS = [
    ("te-IN", "ఆఫర్ లేదు సార్."),
    ("te-IN", "మాకు డిస్కౌంట్ లేదు సార్."),
    ("hi-IN", "ऑफर नहीं है सर।"),
    ("hi-IN", "कोई डिस्काउंट नहीं है सर।"),
    ("en-IN", "There is no special offer, sir."),
    ("en-IN", "We do not give any discount, sir."),
    ("tenglish", "Offer ledu sir."),
    ("tenglish", "Ippudu offer ledu sir."),
    ("tenglish", "Discount ledu sir."),
    ("hinglish", "Offer nahi hai sir."),
    ("hinglish", "Koi offer nahi hai sir."),
    ("hinglish", "Discount nahi hai sir."),
]

# The same topic stated as a yes, in every launch language mode.
AFFIRMATIONS = [
    ("te-IN", "ఆఫర్ ఉంది సార్."),
    ("hi-IN", "ऑफर है सर।"),
    ("en-IN", "There is a special offer, sir."),
    ("tenglish", "Offer undi sir."),
    ("hinglish", "Offer hai sir."),
]


def _ids(cases: list[tuple[str, str]]) -> list[str]:
    return [f"{index}-{case[0]}" for index, case in enumerate(cases)]


@pytest.fixture(scope="module")
def allow_maps() -> CompiledMaps:
    return make_maps({"bargaining_policy": "ALLOW_UP_TO_X_PCT", "policy_claim_map": {"max_discount_pct": 10}})


def _single_mention(term: str) -> RestrictedMention:
    mentions = find_restricted_mentions(tokenize(term), term)
    assert len(mentions) == 1, (term, mentions)
    return mentions[0]


def _polarity(text: str) -> Polarity:
    tokens = tokenize(text)
    mentions = find_restricted_mentions(tokens, text)
    first = mentions[0]
    others = [(m.token_start, m.token_end) for m in mentions[1:]]
    return polarity_of(
        tokens,
        first.token_start,
        first.token_end,
        segment_ids(tokens),
        others,
        denies_topic=first.denies_topic,
    )


# ---------------------------------------------------------------------------
# The whole lexicon: every built-in negation is accounted for
# ---------------------------------------------------------------------------


def _all_terms() -> set[str]:
    return {
        term for by_mode in lexicon._RESTRICTED_TERMS.values() for terms in by_mode.values() for term in terms
    }


def _has_a_negation_inside(term: str) -> bool:
    return any(
        part in lexicon._NEGATION_WORDS or part.endswith(lexicon._NEGATION_SUFFIXES)
        for part in lexicon._phrase_parts(term)
    )


def test_every_term_with_a_built_in_negation_is_classified() -> None:
    """A new term with a "no" inside it must be added to one of the lists above."""
    assert {term for term in _all_terms() if _has_a_negation_inside(term)} == DENIAL_TERMS | CLAIM_TERMS


@pytest.mark.parametrize("term", sorted(DENIAL_TERMS))
def test_a_denial_term_is_flagged_and_read_as_a_denial(term: str) -> None:
    assert _single_mention(term).denies_topic
    assert _polarity(term) is Polarity.NEGATIVE


@pytest.mark.parametrize("term", sorted(CLAIM_TERMS))
def test_a_term_whose_negation_is_the_claim_is_read_as_a_yes(term: str) -> None:
    assert not _single_mention(term).denies_topic
    assert _polarity(term) is Polarity.AFFIRMATIVE


def test_no_other_term_is_flagged() -> None:
    for term in _all_terms() - DENIAL_TERMS:
        assert not any(m.denies_topic for m in find_restricted_mentions(tokenize(term), term)), term


@pytest.mark.parametrize(
    "term",
    ["ఆఫర్ లేదు", "ऑफर नहीं", "no offer", "offer ledu", "offer nahi"],
    ids=["te-IN", "hi-IN", "en-IN", "tenglish", "hinglish"],
)
def test_the_rule_reads_a_built_in_negation_as_a_denial_in_every_language(term: str) -> None:
    assert lexicon._term_denies_topic(RestrictedCategory.DISCOUNT, term)


@pytest.mark.parametrize(
    "term",
    ["ఛార్జ్ లేదు", "कोई चार्ज नहीं", "no charge", "charge ledu", "charge nahi"],
    ids=["te-IN", "hi-IN", "en-IN", "tenglish", "hinglish"],
)
def test_the_rule_keeps_a_free_term_as_a_claim_in_every_language(term: str) -> None:
    assert not lexicon._term_denies_topic(RestrictedCategory.FREE, term)


@pytest.mark.parametrize("term", ["parking", "ఆఫర్", "बीमा", "offer undi", "offer hai"])
def test_the_rule_leaves_a_term_without_a_negation_alone(term: str) -> None:
    assert not lexicon._term_denies_topic(RestrictedCategory.DISCOUNT, term)


# ---------------------------------------------------------------------------
# A correct denial passes, in every launch language mode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("mode", "clause"), DENIALS, ids=_ids(DENIALS))
def test_a_denial_passes_when_declared_false_under_zero_discount(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(**DECLARED_FALSE), clause, maps, session, context(language=mode))
    assert result.passed, (clause, result)


@pytest.mark.parametrize(("mode", "clause"), DENIALS, ids=_ids(DENIALS))
def test_a_denial_still_needs_a_declared_claim(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(), clause, maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
    assert result.detail == "RESTRICTED_WORD_NOT_DECLARED"


@pytest.mark.parametrize(("mode", "clause"), DENIALS, ids=_ids(DENIALS))
def test_a_denial_is_blocked_when_the_business_does_offer_a_discount(
    mode: str, clause: str, allow_maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(**DECLARED_TRUE), clause, allow_maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
    assert result.detail == "CLAUSE_CONTRADICTS_POLICY"


@pytest.mark.parametrize("clause", ["Offer ledu sir.", "Offer nahi hai sir."])
def test_a_denial_cannot_sit_beside_a_declared_percentage(
    clause: str, allow_maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(discount_claims=[{"quoted_pct": 10}]), clause, allow_maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "CLAUSE_CONTRADICTS_POLICY"


@pytest.mark.parametrize("clause", ["Offer ledu sir.", "Offer nahi hai sir."])
def test_a_denial_passes_on_the_escalation_path(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    assert verify(header(status="ESCALATE"), clause, maps, session, context()).passed


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Offer ledu ani owner ni adigi cheptanu sir.", Polarity.DEFERRED),
        ("Offer ledu sir, owner ni adigi cheptanu.", Polarity.NEGATIVE),
        ("Avunu sir, offer ledu.", Polarity.NEGATIVE),
    ],
)
def test_a_denial_term_follows_the_usual_order_of_cues(text: str, expected: Polarity) -> None:
    assert _polarity(text) is expected


# ---------------------------------------------------------------------------
# An affirmative still blocks under ZERO_DISCOUNT, in every launch language mode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("mode", "clause"), AFFIRMATIONS, ids=_ids(AFFIRMATIONS))
def test_an_affirmative_contradicts_a_declared_false(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(**DECLARED_FALSE), clause, maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
    assert result.detail == "CLAUSE_CONTRADICTS_POLICY"


@pytest.mark.parametrize(("mode", "clause"), AFFIRMATIONS, ids=_ids(AFFIRMATIONS))
def test_an_affirmative_without_a_claim_is_blocked(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(), clause, maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
    assert result.detail == "RESTRICTED_WORD_NOT_DECLARED"


@pytest.mark.parametrize(("mode", "clause"), AFFIRMATIONS, ids=_ids(AFFIRMATIONS))
def test_an_affirmative_cannot_declare_a_discount_that_does_not_exist(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(**DECLARED_TRUE), clause, maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)


@pytest.mark.parametrize(("mode", "clause"), AFFIRMATIONS, ids=_ids(AFFIRMATIONS))
def test_an_affirmative_is_blocked_on_the_escalation_path(
    mode: str, clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(status="ESCALATE"), clause, maps, session, context(language=mode))
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
    assert result.detail == "ASSERTION_ON_ESCALATION"


@pytest.mark.parametrize(("mode", "clause"), AFFIRMATIONS, ids=_ids(AFFIRMATIONS))
def test_an_affirmative_passes_when_the_business_does_offer_a_discount(
    mode: str, clause: str, allow_maps: CompiledMaps, session: SessionFacts
) -> None:
    assert verify(header(**DECLARED_TRUE), clause, allow_maps, session, context(language=mode)).passed, clause


# ---------------------------------------------------------------------------
# A "no" that is the claim must never pass as a denial
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def free_is_false_maps() -> CompiledMaps:
    return make_maps({"policy_claim_map": {"parking_free": False}})


@pytest.fixture(scope="module")
def free_is_true_maps() -> CompiledMaps:
    return make_maps({"policy_claim_map": {"parking_free": True}})


@pytest.mark.parametrize("term", sorted(FREE_TERMS_WITH_A_NEGATION))
def test_a_no_charge_term_is_blocked_when_the_business_says_not_free(
    term: str, free_is_false_maps: CompiledMaps, session: SessionFacts
) -> None:
    line = header(policy_claims={"parking_free": False})
    result = verify(line, f"{term}.", free_is_false_maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY, (term, result)
    assert result.detail == "CLAUSE_CONTRADICTS_POLICY"


@pytest.mark.parametrize("term", sorted(FREE_TERMS_WITH_A_NEGATION))
def test_a_no_charge_term_passes_when_the_business_says_free(
    term: str, free_is_true_maps: CompiledMaps, session: SessionFacts
) -> None:
    line = header(policy_claims={"parking_free": True})
    assert verify(line, f"{term}.", free_is_true_maps, session, context()).passed, term


@pytest.mark.parametrize("term", sorted(FREE_TERMS_WITH_A_NEGATION))
def test_a_no_charge_term_without_a_free_key_is_blocked(
    term: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = verify(header(), f"{term}.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY, (term, result)
    assert result.detail == "FREE_WITHOUT_OWN_KEY"


def test_no_cost_emi_still_claims_that_instalments_are_offered(
    maps: CompiledMaps, session: SessionFacts
) -> None:
    line = header(policy_claims={"credit_or_udhaar_allowed": False})
    result = verify(line, "No cost EMI available sir.", maps, session, context(language="en-IN"))
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "CLAUSE_CONTRADICTS_POLICY"
