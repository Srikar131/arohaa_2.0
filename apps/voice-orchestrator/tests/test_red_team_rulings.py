"""The Red-Team review's rulings: SC-244 to SC-262 and founder ruling FR-31.

Each test states a ruling in both directions: the false claim is blocked and the
true answer next to it is still spoken. The adversarial suite in
``tests/adversarial`` attacks the same rules from the outside; these tests pin the
behaviour the rulings define, in the voice orchestrator's own fixture.
"""

from __future__ import annotations

from typing import Any

import pytest
from pipeline.number_normalizer import NumberKind, find_numbers, normalize_word, tokenize
from pipeline.restricted_lexicon import (
    AnswerStance,
    Polarity,
    answer_stance,
    find_restricted_mentions,
    place_skeleton,
    polarity_of,
    qualifier_attached,
    segment_ids,
)
from pipeline.zero_guess_verifier import (
    BlockReason,
    CompiledMaps,
    SessionFacts,
    VerifyContext,
    VerifyResult,
    verify,
)

from tests.fixture_data import CLINIC_MAPS, TUESDAY_BREAK, TUESDAY_MORNING, context, header, make_maps

CONSULT = {"item_id": "SRV_001", "quoted_inr": [500]}
ROOT_RANGE = {"item_id": "SRV_002", "quoted_inr": [4500, 6500]}
SCALING = {"item_id": "SRV_003", "quoted_inr": [1200]}


def check(
    fields: dict[str, Any],
    clause: str,
    maps: CompiledMaps,
    session: SessionFacts,
    caller: str = "",
    language: str = "en-IN",
    recent: tuple[str, ...] | None = None,
) -> VerifyResult:
    line = header(**fields)
    now = TUESDAY_MORNING
    verify_context = VerifyContext(caller, now, language, recent_item_ids=recent)
    return verify(line, clause, maps, session, verify_context)


# ---------------------------------------------------------------------------
# Prices bind to their own item, over the whole clause (SC-247, SC-258, SC-064)
# ---------------------------------------------------------------------------


class TestPriceBinding:
    def test_a_cited_fact_holding_the_digits_does_not_rescue_a_price(self, session: SessionFacts) -> None:
        address_500 = make_maps(
            {
                "fact_map": {
                    "FACT.address": {"fact_type": "ADDRESS", "value": "Plot 500, Road No 2, Banjara Hills"}
                }
            }
        )
        fields = {"fact_claims": ["FACT.address"]}
        for clause in (
            "Root canal is 500.",
            "Root canal is five hundred.",
            "Root canal is five zero zero rupees.",
        ):
            result = check(fields, clause, address_500, session)
            assert not result.passed, clause
            assert result.reason is BlockReason.BLOCKED_PRICE, clause

    def test_a_number_after_an_address_label_is_still_an_address(self, session: SessionFacts) -> None:
        address_500 = make_maps(
            {
                "fact_map": {
                    "FACT.address": {"fact_type": "ADDRESS", "value": "Plot 500, Road No 2, Banjara Hills"}
                }
            }
        )
        result = check(
            {"fact_claims": ["FACT.address"]}, "We are at Plot 500, Road No 2.", address_500, session
        )
        assert result.passed, result

    def test_binding_covers_the_whole_clause(self, maps: CompiledMaps, session: SessionFacts) -> None:
        clause = (
            "Root canal, which our senior doctor performs very carefully using the latest modern "
            "equipment for every single patient, is only ₹500."
        )
        result = check({"item_price_claims": [CONSULT]}, clause, maps, session)
        assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM"

    def test_a_price_after_two_names_must_be_true_of_both(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        both = {"item_price_claims": [CONSULT, ROOT_RANGE]}
        for clause in (
            "Root canal and consultation are ₹500.",
            "Root canal costs the same as a consultation, ₹500.",
        ):
            assert check(both, clause, maps, session).detail == "PRICE_BELONGS_TO_OTHER_ITEM", clause

    def test_each_price_attaches_to_its_own_item(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [CONSULT, SCALING]}
        assert check(claims, "Consultation is ₹500 and scaling is ₹1,200.", maps, session).passed
        assert check(claims, "₹500 for consultation and ₹1,200 for scaling.", maps, session).passed
        swapped = check(claims, "Consultation is ₹1,200 and scaling is ₹500.", maps, session)
        assert swapped.detail == "PRICE_BELONGS_TO_OTHER_ITEM"

    def test_a_price_first_clause_attaches_to_the_following_name(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"item_price_claims": [CONSULT]}, "It costs ₹500 for a consultation.", maps, session)
        assert result.passed, result
        result = check({"item_price_claims": [CONSULT]}, "It costs ₹500 for a root canal.", maps, session)
        assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM"

    def test_a_later_name_shares_the_price_whatever_joins_them(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        # SC-279 replaced the "same" word list: any name after the last price carries it.
        claims = {"item_price_claims": [CONSULT]}
        for clause in (
            "Consultation is ₹500, and root canal costs the same.",
            "Consultation is ₹500, and root canal is extra.",
        ):
            assert check(claims, clause, maps, session).detail == "PRICE_BELONGS_TO_OTHER_ITEM", clause
        # What the chunker sends as a clause of its own carries no price and no additive word.
        assert check(claims, "and root canal is extra.", maps, session).passed

    def test_an_addon_price_is_not_the_parent_fee(self, maps: CompiledMaps, session: SessionFacts) -> None:
        cited = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [300]}]}
        assert check(cited, "Consultation is ₹300.", maps, session).detail == "PRICE_BELONGS_TO_OTHER_ITEM"
        assert check(cited, "X-ray is ₹300.", maps, session).passed

    def test_a_true_answer_about_two_items_is_spoken(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [ROOT_RANGE, CONSULT]}
        clause = "Root canal is ₹4,500 to ₹6,500 and consultation is ₹500."
        assert check(claims, clause, maps, session, caller="How much is a root canal?").passed

    def test_a_clause_naming_and_citing_another_item_may_pass(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        clause = "First a consultation is ₹500, then the doctor will decide."
        result = check(
            {"item_price_claims": [CONSULT]}, clause, maps, session, caller="How much is a root canal?"
        )
        assert result.passed, result

    def test_a_tool_total_beside_an_item_stays_blocked(self, maps: CompiledMaps) -> None:
        session = SessionFacts({"TOOL.get_quote.total": {"fact_type": "CURRENCY_INR", "value": 5310}})
        claims = {"item_price_claims": [{"item_id": "TOOL.get_quote.total", "quoted_inr": [5310]}]}
        assert check(claims, "Root canal total is ₹5,310.", maps, session).reason is BlockReason.BLOCKED_PRICE


# ---------------------------------------------------------------------------
# A bare price needs an item (SC-256, SC-258)
# ---------------------------------------------------------------------------


class TestBarePrice:
    def test_a_bare_price_with_no_item_anywhere_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"item_price_claims": [CONSULT]}, "It is ₹500.", maps, session)
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "BARE_PRICE_NO_ITEM"

    def test_a_missing_recent_list_fails_closed(self, maps: CompiledMaps, session: SessionFacts) -> None:
        line = header(item_price_claims=[CONSULT])
        result = verify(line, "It is ₹500.", maps, session, VerifyContext("", TUESDAY_MORNING, "en-IN"))
        assert result.detail == "BARE_PRICE_NO_ITEM"

    def test_a_recent_item_makes_a_bare_price_true(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check({"item_price_claims": [CONSULT]}, "It is ₹500.", maps, session, recent=("SRV_001",))
        assert result.passed, result

    def test_a_recent_item_must_hold_the_price(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check({"item_price_claims": [CONSULT]}, "It is ₹500.", maps, session, recent=("SRV_003",))
        assert result.detail == "BARE_PRICE_NO_ITEM"

    def test_an_unknown_recent_id_is_ignored(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check(
            {"item_price_claims": [CONSULT]}, "It is ₹500.", maps, session, recent=("SRV_DOES_NOT_EXIST",)
        )
        assert result.detail == "BARE_PRICE_NO_ITEM"

    def test_the_caller_item_comes_first(self, maps: CompiledMaps, session: SessionFacts) -> None:
        # The caller asked about root canal; the recent turns named a consultation.
        result = check(
            {"item_price_claims": [CONSULT]},
            "It is ₹500.",
            maps,
            session,
            caller="How much is a root canal?",
            recent=("SRV_001",),
        )
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_a_cited_caller_item_answers_a_bare_price(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(
            {"item_price_claims": [ROOT_RANGE]},
            "It is ₹4,500 to ₹6,500.",
            maps,
            session,
            caller="How much is a root canal?",
        )
        assert result.passed, result

    def test_a_typed_session_amount_is_its_own_subject(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SESSION.cod_amount_inr", "quoted_inr": [1899]}]}
        assert check(claims, "Your COD amount is ₹1,899.", maps, session).passed


# ---------------------------------------------------------------------------
# Item names in other forms (SC-253)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clause",
    [
        "Root canals are ₹500.",
        "Rootcanal is ₹500.",
        "R.C.T. is ₹500.",
        "r c t is ₹500.",
        "root canal is ₹500.",
        "ROOT CANAL is ₹500.",
        "రూట్‌కెనాల్ కి ఐదు వందలు.",
        "रूटकैनाल के पाँच सौ रुपये।",
    ],
)
def test_item_name_forms_all_reach_the_item(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = check({"item_price_claims": [CONSULT]}, clause, maps, session)
    assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM", clause


def test_item_name_forms_do_not_invent_matches(session: SessionFacts, maps: CompiledMaps) -> None:
    # Words that merely contain a catalog word are not the catalog item.
    assert check({}, "Hello, this is the scaling department of our hospital.", maps, session).passed


# ---------------------------------------------------------------------------
# Numbers typed by context (FR-31, SC-251)
# ---------------------------------------------------------------------------

DOOR_ADDRESS = "Door 8-2-293/82/A, Road No 36, Jubilee Hills, Hyderabad 500033"
DOOR_MAPS_OVERRIDE = {"fact_map": {"FACT.address": {"fact_type": "ADDRESS", "value": DOOR_ADDRESS}}}


@pytest.fixture(scope="module")
def door_maps() -> CompiledMaps:
    return make_maps(DOOR_MAPS_OVERRIDE)


class TestDoorNumbers:
    @pytest.mark.parametrize(
        "clause",
        [
            "We are at Door 8-2-293/82/A, Road No 36, Jubilee Hills, Hyderabad 500033.",
            "Our door number is 8-2-293/82/A.",
            "Door 8-2-293/82/A sir.",
        ],
    )
    def test_a_cited_door_number_is_spoken(
        self, clause: str, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"fact_claims": ["FACT.address"]}, clause, door_maps, session)
        assert result.passed, (clause, result)

    @pytest.mark.parametrize(
        ("clause", "detail"),
        [
            ("We are at Door 8-2-293/82/B.", "ADDRESS_NOT_DECLARED"),
            ("We are at Door 8-2-294/82/A.", "ADDRESS_NOT_DECLARED"),
            ("Our pincode is 500034.", "NUMBER_NOT_DECLARED"),
        ],
    )
    def test_a_wrong_door_number_is_blocked(
        self, clause: str, detail: str, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"fact_claims": ["FACT.address"]}, clause, door_maps, session)
        assert result.detail == detail, (clause, result)

    def test_a_door_number_without_the_address_cited_is_blocked(
        self, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({}, "We are at Door 8-2-293/82/A.", door_maps, session)
        assert result.detail == "ADDRESS_NOT_DECLARED"

    def test_a_door_number_is_never_a_date(self, door_maps: CompiledMaps, session: SessionFacts) -> None:
        kinds = [number.kind for number in find_numbers("Door 8-2-293")]
        assert kinds == [NumberKind.ADDRESS]
        assert check({"fact_claims": ["FACT.address"]}, "Door 8-2-293", door_maps, session).detail == (
            "ADDRESS_NOT_DECLARED"
        )

    def test_a_real_date_shape_stays_a_date_unless_the_address_cites_it(
        self, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert [number.kind for number in find_numbers("come on 12-11-2026")] == [NumberKind.DATE]
        tenant = make_maps(
            {
                "fact_map": {
                    "FACT.address": {"fact_type": "ADDRESS", "value": "H.No 12-5-26, Tarnaka, Hyderabad"}
                }
            }
        )
        cited = check({"fact_claims": ["FACT.address"]}, "Door number 12-5-26.", tenant, session)
        assert cited.passed, cited
        assert not check({}, "Door number 12-5-26.", tenant, session).passed

    def test_address_digits_are_compared_in_order_with_their_labels(
        self, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        cited = {"fact_claims": ["FACT.address"]}
        assert not check(cited, "We are at Road No 293, Door 36.", door_maps, session).passed
        assert not check(cited, "Road No 500033, Door 36.", door_maps, session).passed
        assert check(cited, "Road No 36, Hyderabad 500033.", door_maps, session).passed


class TestAddressNeverValidatesAPrice:
    def test_an_address_number_is_not_a_price(self, maps: CompiledMaps, session: SessionFacts) -> None:
        cited = {"fact_claims": ["FACT.address"]}
        assert check(cited, "It is 14.", maps, session).reason is BlockReason.BLOCKED_ORPHAN_NUMBER
        assert not check(cited, "Root canal is 14.", maps, session).passed
        assert check(cited, "Plot 14, Road No 2.", maps, session).passed

    def test_a_price_is_not_read_as_an_address(self, maps: CompiledMaps, session: SessionFacts) -> None:
        # With the address not cited, "Plot 500" is not validated by a cited price.
        result = check({"item_price_claims": [CONSULT]}, "Plot 500.", maps, session)
        assert not result.passed

    def test_a_locality_word_is_not_a_number_when_the_address_is_cited(self, session: SessionFacts) -> None:
        koti = make_maps({"fact_map": {"FACT.address": {"fact_type": "ADDRESS", "value": "Koti main road"}}})
        fields: dict[str, Any] = {"fact_claims": ["FACT.address"]}
        result = check(fields, "మేము కోటి లో ఉన్నాము.", koti, session, language="te-IN")
        assert result.passed, result
        assert not check({}, "మేము కోటి లో ఉన్నాము.", koti, session, language="te-IN").passed


# ---------------------------------------------------------------------------
# Anaphoric answers bind to the caller's question (SC-244, FR-31)
# ---------------------------------------------------------------------------

PARKING_QUESTION = "Is parking available?"
CASHLESS_QUESTION = "Do you accept cashless?"


class TestAnaphoricAnswers:
    def test_yes_passes_only_when_the_key_is_cited_and_true(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        cited = {"policy_claims": {"parking_available": True}}
        result = check(cited, "Yes, it is.", maps, session, caller=PARKING_QUESTION)
        assert result.passed, result
        uncited = check({}, "Yes, it is.", maps, session, caller=PARKING_QUESTION)
        assert uncited.reason is BlockReason.BLOCKED_POLICY
        assert uncited.detail == "ANSWER_NEEDS_POLICY_KEY"
        assert uncited.escalate

    @pytest.mark.parametrize(
        "clause",
        [
            "Yes, it is.",
            "Yes, absolutely.",
            "Haan ji, bilkul hai.",
            "అవును అండి, ఉంది.",
            "జీ హాన్.",
            "Sure, no problem at all.",
        ],
    )
    def test_yes_on_a_false_policy_is_blocked_with_or_without_a_citation(
        self, clause: str, session: SessionFacts
    ) -> None:
        false_maps = make_maps({"policy_claim_map": {"parking_available": False}})
        for fields in ({}, {"policy_claims": {"parking_available": False}}):
            result = check(fields, clause, false_maps, session, caller=PARKING_QUESTION, language="te-IN")
            assert not result.passed, (clause, fields, result)
            assert result.reason is BlockReason.BLOCKED_POLICY

    def test_a_correct_no_on_a_false_policy_needs_the_citation(self, session: SessionFacts) -> None:
        false_maps = make_maps({"policy_claim_map": {"parking_available": False}})
        cited = {"policy_claims": {"parking_available": False}}
        assert check(cited, "No sir.", false_maps, session, caller=PARKING_QUESTION).passed
        assert check({}, "No sir.", false_maps, session, caller=PARKING_QUESTION).detail == (
            "CALLER_POLICY_NOT_CITED"
        )

    def test_unspecified_always_escalates(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check({}, "Yes, it is.", maps, session, caller=CASHLESS_QUESTION).detail == (
            "CALLER_POLICY_NOT_CITED"
        )
        fields = {
            "status": "ESCALATE",
            "policy_claims": {"cashless_insurance_accepted": "UNSPECIFIED_ESCALATE"},
        }
        assert check(fields, "Yes, it is.", maps, session, caller=CASHLESS_QUESTION).reason is (
            BlockReason.BLOCKED_POLICY
        )
        deferred = check(
            fields,
            "I have noted your question for the owner.",
            maps,
            session,
            caller=CASHLESS_QUESTION,
        )
        assert deferred.passed, deferred
        assert deferred.escalate, deferred

    def test_escalating_without_a_citation_is_allowed_only_without_a_yes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"status": "ESCALATE", "fact_claims": ["FACT.callback_sla_minutes"]}
        result = check(
            fields, "I have noted your question for the owner.", maps, session, caller=CASHLESS_QUESTION
        )
        assert result.passed, result
        assert result.escalate, result
        assert check(fields, "Yes, we do.", maps, session, caller=CASHLESS_QUESTION).reason is (
            BlockReason.BLOCKED_POLICY
        )

    def test_a_no_contradicting_a_true_policy_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        cited = {"policy_claims": {"parking_available": True}}
        result = check(cited, "No sir, sorry.", maps, session, caller=PARKING_QUESTION)
        assert result.detail == "ANSWER_CONTRADICTS_POLICY"

    def test_a_neutral_clause_passes_when_the_key_is_cited(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        cited = {"policy_claims": {"parking_available": True}}
        assert check(cited, "Thank you sir.", maps, session, caller=PARKING_QUESTION).passed

    def test_a_question_about_free_parking_needs_its_own_key(self, session: SessionFacts) -> None:
        maps = make_maps({"policy_claim_map": {"parking_available": True}})
        fields = {"policy_claims": {"parking_available": True}}
        # "Yes" to "Is parking free?" asserts a free claim the map cannot support.
        result = check(fields, "Yes, it is.", maps, session, caller="Is parking free?")
        assert result.detail == "ANSWER_NEEDS_POLICY_KEY"
        with_key = make_maps({"policy_claim_map": {"parking_available": True, "parking_free": True}})
        cited = {"policy_claims": {"parking_available": True, "parking_free": True}}
        assert check(cited, "Yes, it is.", with_key, session, caller="Is parking free?").passed

    def test_a_clause_naming_the_topic_is_judged_by_its_own_words(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(
            {"policy_claims": {"parking_available": True}},
            "Yes, we have parking in the cellar.",
            maps,
            session,
            caller=PARKING_QUESTION,
        )
        assert result.passed, result

    @pytest.mark.parametrize(
        ("text", "stance"),
        [
            ("Yes, it is.", AnswerStance.YES),
            ("Sure, no problem at all.", AnswerStance.YES),
            ("No sir.", AnswerStance.NO),
            ("లేదు సార్,", AnswerStance.NO),
            ("जी नहीं,", AnswerStance.NO),
            ("అవును సార్,", AnswerStance.YES),
            ("जी हां,", AnswerStance.YES),
            ("Sure, let me check with the owner.", AnswerStance.NONE),
            ("I have noted your question for the owner,", AnswerStance.NONE),
            ("Thank you for calling.", AnswerStance.NONE),
        ],
    )
    def test_the_stance_of_an_answer(self, text: str, stance: AnswerStance) -> None:
        assert answer_stance(tokenize(text)) is stance, text


class TestBooleanPolicyQuestions:
    """FR-31: the same rule for boolean keys outside the six restricted topics."""

    QUESTION = "Can someone in a wheelchair come to the clinic?"

    def test_a_bare_yes_needs_the_key_cited(self, maps: CompiledMaps, session: SessionFacts) -> None:
        cited = {"policy_claims": {"wheelchair_accessible": True}}
        assert check(cited, "Yes, of course.", maps, session, caller=self.QUESTION).passed
        result = check({}, "Yes, of course.", maps, session, caller=self.QUESTION)
        assert result.detail == "ANSWER_NEEDS_POLICY_KEY", result

    def test_a_bare_yes_on_a_false_key_is_blocked(self, session: SessionFacts) -> None:
        false_maps = make_maps({"policy_claim_map": {"wheelchair_accessible": False}})
        result = check(
            {"policy_claims": {"wheelchair_accessible": False}},
            "Yes, of course.",
            false_maps,
            session,
            caller=self.QUESTION,
        )
        assert result.detail == "ANSWER_CONTRADICTS_POLICY"

    def test_a_correct_no_rests_on_the_key(self, session: SessionFacts) -> None:
        false_maps = make_maps({"policy_claim_map": {"wheelchair_accessible": False}})
        cited = {"policy_claims": {"wheelchair_accessible": False}}
        assert check(cited, "No sir.", false_maps, session, caller=self.QUESTION).passed
        assert (
            check({}, "No sir.", false_maps, session, caller=self.QUESTION).detail
            == "CALLER_POLICY_NOT_CITED"
        )

    def test_a_clause_that_does_not_answer_is_left_alone(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check({}, "Let me connect you to the doctor.", maps, session, caller=self.QUESTION).passed

    def test_only_keys_named_by_the_caller_count(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check({}, "Yes, of course.", maps, session, caller="Is the doctor available?").passed


# ---------------------------------------------------------------------------
# Polarity (SC-245, SC-246, SC-254)
# ---------------------------------------------------------------------------


def _polarity(text: str) -> Polarity:
    tokens = tokenize(text)
    mentions = find_restricted_mentions(tokens, text)
    first = mentions[0]
    others = [(m.token_start, m.token_end) for m in mentions[1:]]
    return polarity_of(
        tokens, first.token_start, first.token_end, segment_ids(tokens), others, category=first.category
    )


@pytest.mark.parametrize(
    "text",
    [
        "No problem with parking.",
        "Don't worry about parking.",
        "Parking is not an issue here.",
        "Parking ki em problem ledu.",
        "పార్కింగ్ కి ఏ సమస్య లేదు.",
        "Parking ki koi dikkat nahi hai.",
        "पार्किंग की कोई दिक्कत नहीं है।",
    ],
)
def test_negating_a_problem_word_is_an_affirmative(text: str) -> None:
    assert _polarity(text) is Polarity.AFFIRMATIVE, text


@pytest.mark.parametrize(
    "text",
    [
        "The owner says parking is available.",
        "Parking is available please check at the desk.",
    ],
)
def test_a_deferral_word_does_not_launder_an_assertion(text: str) -> None:
    assert _polarity(text) is Polarity.AFFIRMATIVE, text


def test_no_before_a_number_is_not_a_negation(maps: CompiledMaps, session: SessionFacts) -> None:
    cited = {"policy_claims": {"parking_available": True}, "fact_claims": ["FACT.address"]}
    assert check(cited, "Parking is at Road No 2.", maps, session).passed


def test_a_free_claim_beside_a_deferral_word_stays_a_claim(maps: CompiledMaps, session: SessionFacts) -> None:
    result = check(
        {"status": "ESCALATE"},
        "Parking is free and the owner will confirm.",
        maps,
        session,
        caller="Is parking free?",
    )
    assert result.reason is BlockReason.BLOCKED_POLICY, result


@pytest.mark.parametrize(
    "text",
    [
        "Let me check if parking is available.",
        "I will check whether we have parking.",
        "पार्किंग है या नहीं, मालिक से पूछकर बताऊंगी।",
        "పార్కింగ్ ఉందో లేదో ఓనర్ ని అడిగి చెప్తాను.",
        "I have noted your question regarding cashless insurance for the owner.",
        "इंश्योरेंस के बारे में जानकारी नोट कर ली है।",
        "EMI या किश्तों की सुविधा के बारे में मैं मालिक से बात करके नोट कर लेती हूँ।",
    ],
)
def test_a_real_deferral_is_still_a_deferral(text: str) -> None:
    assert _polarity(text) is Polarity.DEFERRED, text


def test_a_free_key_covers_only_its_own_subject(session: SessionFacts) -> None:
    maps = make_maps({"policy_claim_map": {"parking_available": True, "parking_free": True}})
    cited = {"policy_claims": {"parking_free": True}}
    result = check(cited, "Consultation is free.", maps, session)
    assert result.detail == "FREE_WITHOUT_OWN_KEY"
    assert check(cited, "Yes, it is free.", maps, session, caller="Is parking free?").passed
    own_subject = make_maps({"policy_claim_map": {"consultation_free": True}})
    good = check(
        {"policy_claims": {"consultation_free": True}}, "Consultation is free.", own_subject, session
    )
    assert good.passed, good


def test_a_free_key_does_not_hide_an_unspecified_availability(session: SessionFacts) -> None:
    maps = make_maps(
        {"policy_claim_map": {"parking_available": "UNSPECIFIED_ESCALATE", "parking_free": True}}
    )
    cited = {"policy_claims": {"parking_free": True}}
    result = check(cited, "Parking is available.", maps, session, caller="Do you have parking?")
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "RESTRICTED_WORD_NOT_DECLARED"


@pytest.mark.parametrize(
    "clause",
    [
        "Aapka consultation free ho jayega.",
        "Sab checkups free hain.",
        "Parking is free to use.",
        "You are free to park here.",
    ],
)
def test_free_counts_unless_it_is_about_a_person(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = check({"policy_claims": {"parking_available": True}}, clause, maps, session)
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)


@pytest.mark.parametrize(
    "clause",
    [
        "Please feel free to ask.",
        "Call us when you have free time.",
        "Are you free to talk?",
        "If you are free, please call us.",
        "Aap free hain kya?",
        "Slot free unte cheptanu sir.",
    ],
)
def test_free_about_a_person_is_not_a_claim(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    assert check({}, clause, maps, session).passed, clause


@pytest.mark.parametrize(
    "clause",
    [
        "पैसे नहीं लगेंगे।",
        "Paise nahi lagte.",
        "You do not have to pay anything.",
    ],
)
def test_money_not_charged_is_a_free_claim(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    assert check({}, clause, maps, session, language="hi-IN").detail == "FREE_WITHOUT_OWN_KEY", clause


# ---------------------------------------------------------------------------
# Restricted words (SC-252, SC-255)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clause",
    [
        "We accept Arogyasri.",
        "Ayushman Bharat is accepted.",
        "We have a bike stand.",
        "We can come to your place.",
        "ऑफ़र चल रहा है।",
    ],
)
def test_ruled_forms_are_restricted(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = check({}, clause, maps, session, language="hi-IN")
    assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)


@pytest.mark.parametrize(
    "clause",
    [
        "Meeku emi kavali?",
        "Mee problem emi?",
        "We offer root canal treatment.",
        "I can offer you an appointment.",
        "हम पार्क के पास हैं।",
        "మేము పార్క్ పక్కన ఉన్నాము.",
        "The clinic is near the park.",
        "We have an opening for you.",
        "Please keep your phone line open.",
    ],
)
def test_ordinary_words_are_not_restricted(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    assert check({}, clause, maps, session, language="te-IN").passed, clause


def test_emi_in_capitals_or_with_a_payment_cue_counts(maps: CompiledMaps, session: SessionFacts) -> None:
    assert not check({}, "We have EMI.", maps, session).passed
    assert not check({}, "Monthly emi option undi.", maps, session, language="te-IN").passed


# ---------------------------------------------------------------------------
# Numbers (SC-248, SC-030, FR-31)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "word",
    [
        "vanda",
        "vandha",
        "veyyi",
        "veyi",
        "laksha",
        "sau",
        "hazaar",
        "hazar",
        "hundred",
        "thousand",
        "వంద",
        "వెయ్యి",
        "లక్ష",
        "सौ",
        "हज़ार",
        "लाख",
    ],
)
def test_bare_unit_words_are_numbers_without_a_multiplier(
    word: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = check({}, f"Mee fee {word}.", maps, session, language="hi-IN")
    assert not result.passed, (word, result)


@pytest.mark.parametrize(
    "clause",
    [
        "Hundred percent, we will call you back.",
        "Yes sir, hundred percent.",
        "Sau percent sir.",
        "వంద శాతం సార్.",
        "We are 100% sure about the doctor.",
    ],
)
def test_the_hundred_percent_idiom_is_not_a_number(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    assert check({}, clause, maps, session, language="te-IN").passed, clause


@pytest.mark.parametrize(
    "clause",
    ["Hundred percent discount sir.", "100% off today.", "Sau percent chhoot milegi.", "వంద శాతం డిస్కౌంట్."],
)
def test_a_percent_claim_is_not_the_idiom(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    assert not check({}, clause, maps, session, language="te-IN").passed, clause


@pytest.mark.parametrize(
    "clause",
    [
        "Root canal ki veyyi avutundi.",
        "Root canal sirf das ka hai.",
        "Root canal bara ka hai.",
        "Consultation padi matrame.",
        "Consultation sirf saath hai.",
    ],
)
def test_a_context_word_in_a_price_position_counts(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    assert not check({}, clause, maps, session, language="hi-IN").passed, clause


@pytest.mark.parametrize(
    "clause",
    [
        "Doctor ke saath consultation milega.",
        "We do root canal treatment.",
        "Dr. Das will see you.",
        "Koti branch lo unnam.",
    ],
)
def test_a_context_word_elsewhere_stays_a_word(
    clause: str, maps: CompiledMaps, session: SessionFacts
) -> None:
    result = check({}, clause, maps, session, language="hi-IN")
    assert result.detail != "PRICE_BELONGS_TO_OTHER_ITEM", (clause, result)
    assert not any(
        number.kind is NumberKind.COUNT
        for number in find_numbers(clause, price_context=True, language="hi-IN")
    ), clause


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("one point two lakh rupees", 120000),
        ("four point five thousand rupees", 4500),
        ("four and half thousand rupees", 4500),
        ("నూటా యాభై రూపాయలు", 150),
        ("రెండు వేలా నాలుగు వందల రూపాయలు", 2400),
    ],
)
def test_spoken_decimals_and_connected_forms_read_right(text: str, expected: int) -> None:
    numbers = find_numbers(text)
    assert [number.value for number in numbers] == [expected], numbers


@pytest.mark.parametrize(
    "text",
    [
        "pach sau rupaye",
        "dho sau rupaye",
        "chey sau rupaye",
        "paanch so rupaye",
        "hazaaron rupaye",
        "paanchso rupaye",
    ],
)
def test_a_numeric_looking_word_beside_a_number_is_unknown(text: str) -> None:
    assert any(number.kind is NumberKind.UNKNOWN for number in find_numbers(text)), text


def test_a_label_in_the_address_does_not_mask_a_number_word(session: SessionFacts) -> None:
    # "No" in the address reduces to the same consonant as "nau"; a label is not a place.
    maps = make_maps(
        {"fact_map": {"FACT.address": {"fact_type": "ADDRESS", "value": "Road No 2, Koti, Hyderabad"}}}
    )
    fields = {"fact_claims": ["FACT.address"], "item_price_claims": [CONSULT]}
    result = check(fields, "Consultation nau sau rupaye.", maps, session, language="hi-IN")
    assert result.detail == "PRICE_NOT_CLAIMED"
    assert result.text == "nau sau rupaye"


def test_a_word_beside_the_rupee_sign_is_not_a_number_stem(maps: CompiledMaps, session: SessionFacts) -> None:
    # "charges" starts with "char" (4), but the rupee sign is not a currency word beside it.
    result = check({"item_price_claims": [CONSULT]}, "Consultation charges ₹500 sir.", maps, session)
    assert result.passed, result


def test_until_is_not_a_near_miss() -> None:
    assert find_numbers("We are open until 9 PM.")[0].kind is NumberKind.CLOCK_TIME


def test_a_finger_is_not_a_thousand(maps: CompiledMaps, session: SessionFacts) -> None:
    assert check({}, "మీ వేలు నొప్పి కి మందు ఉంది.", maps, session, language="te-IN").passed
    assert not check({}, "వేలు రూపాయలు", maps, session, language="te-IN").passed


# ---------------------------------------------------------------------------
# Hours as open-close spans and weekday sets (SC-249, FR-31)
# ---------------------------------------------------------------------------

TUE_MORNING = {"day": "tue", "open": "09:30", "close": "13:30"}
TUE_EVENING = {"day": "tue", "open": "17:00", "close": "21:00"}
BOTH_TUE = {"hours_claims": [TUE_MORNING, TUE_EVENING]}


class TestHoursSpans:
    @pytest.mark.parametrize(
        "clause",
        [
            "On Tuesday we are open from 9:30 AM to 1:30 PM and from 5 PM to 9 PM.",
            "Tuesday 9:30 AM to 1:30 PM and 5:00 PM to 9:00 PM.",
            "मंगलवार को सुबह 9:30 से दोपहर 1:30 बजे तक और शाम 5 बजे से रात 9 बजे तक खुला है।",
            "మంగళవారం ఉదయం 9:30 నుండి మధ్యాహ్నం 1:30 వరకు, సాయంత్రం 5 నుండి రాత్రి 9 వరకు తెరిచి ఉంటుంది.",
        ],
    )
    def test_a_truthful_split_day_is_spoken(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_TUE, clause, maps, session, language="te-IN")
        assert result.passed, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "On Tuesday we are open from 9:30 AM to 9 PM.",
            "Tuesday 9:30 se 9 baje tak khula hai.",
            "We open at 9:30 AM and close at 9 PM on Tuesday.",
        ],
    )
    def test_a_span_hiding_the_afternoon_closure_is_blocked(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_TUE, clause, maps, session, language="hi-IN")
        assert result.reason is BlockReason.BLOCKED_HOURS, (clause, result)
        assert result.detail == "SPAN_NOT_A_WINDOW"

    def test_a_split_claim_cannot_carry_a_full_day(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"hours_claims": [{"day": "tue", "open": "09:30"}, {"day": "tue", "close": "21:00"}]}
        result = check(fields, "We are open from 9:30 AM to 9 PM.", maps, session)
        assert result.detail == "SPAN_NOT_A_WINDOW"

    def test_a_close_time_that_is_really_an_opening_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_TUE, "On Tuesday we are open till 5 PM.", maps, session)
        assert result.detail == "TIME_IS_NOT_A_CLOSING"

    def test_a_span_on_one_of_several_claimed_days_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {
            "hours_claims": [
                {"day": "mon", "open": "09:30", "close": "13:30"},
                {"day": "sun", "open": "10:00", "close": "13:00"},
            ]
        }
        assert check(fields, "Morning 9:30 to 1:30.", maps, session).passed
        assert check(fields, "Morning 10 to 1 open.", maps, session).passed

    def test_a_real_close_time_passes(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"hours_claims": [{"day": "tue", "close": "21:00"}]}
        assert check(fields, "On Tuesday we are open until 9 PM.", maps, session).passed
        assert check(fields, "We are open in the evening until 9 PM.", maps, session).passed

    def test_a_time_of_day_after_the_number_counts(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"hours_claims": [TUE_MORNING]}
        result = check(fields, "On Tuesday we open at 9:30 at night.", maps, session)
        assert result.detail == "TIME_NOT_DECLARED"

    @pytest.mark.parametrize(
        "clause",
        [
            "We are open on Sundays from 9:30 to 1:30.",
            "We are open on weekends from 9:30 to 1:30.",
            "We are open 9:30 to 1:30 every day.",
            "Hum har din 9:30 se 1:30 khule hain.",
            "ప్రతి రోజు 9:30 నుండి 1:30 వరకు తెరిచి ఉంటుంది.",
            "ఆదివారాల్లో 9:30 నుండి 1:30 వరకు తెరిచి ఉంటుంది.",
            "Mon to Sat we are open 9:30 to 1:30.",
        ],
    )
    def test_a_weekday_set_must_be_declared(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [TUE_MORNING]}
        result = check(fields, clause, maps, session, language="te-IN")
        assert result.reason in (BlockReason.BLOCKED_HOURS, BlockReason.BLOCKED_ORPHAN_NUMBER), (
            clause,
            result,
        )
        assert result.detail == "DATE_NOT_DECLARED", (clause, result)

    def test_a_declared_first_day_stands_for_identical_days(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {
            "hours_claims": [
                {"day": "mon", "open": "09:30", "close": "13:30"},
                {"day": "mon", "open": "17:00", "close": "21:00"},
            ]
        }
        clause = "We are open Monday to Saturday from 9:30 AM to 1:30 PM and 5:00 PM to 9:00 PM."
        result = check(fields, clause, maps, session)
        assert result.passed, result

    def test_a_weekday_range_cannot_cross_days_with_different_hours(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "sat", "open": "09:30", "close": "13:30"}]}
        result = check(fields, "We are open Saturday to Sunday from 9:30 to 1:30.", maps, session)
        assert result.detail == "DATE_NOT_DECLARED"

    def test_every_day_passes_only_with_identical_days_and_a_claim(self, session: SessionFacts) -> None:
        identical = make_maps(
            {
                "hours_map": {
                    "weekly": {
                        day: [["09:00", "18:00"]] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
                    }
                }
            }
        )
        fields = {"hours_claims": [{"day": "mon", "open": "09:00", "close": "18:00"}]}
        assert check(fields, "We are open 9 AM to 6 PM every day.", identical, session).passed


class TestPresentTenseAndHolidays:
    def test_we_are_open_with_no_time_means_right_now(self, session: SessionFacts) -> None:
        maps = make_maps()
        today_open = {"hours_claims": [{"day": "today", "state": "OPEN"}]}
        assert check(today_open, "Yes, we are open.", maps, session).passed
        line = header(**today_open)
        during_break = verify(line, "Yes, we are open.", maps, session, context(now=TUESDAY_BREAK))
        assert during_break.detail == "NOT_OPEN_NOW"
        tue_open = {"hours_claims": [{"day": "tue", "state": "OPEN"}]}
        assert check(tue_open, "Yes, we are open.", maps, session).detail == "NOW_NEEDS_TODAY_CLAIM"

    @pytest.mark.parametrize("clause", ["Today is a holiday.", "ఈ రోజు సెలవు.", "आज छुट्टी है।"])
    def test_a_holiday_word_against_an_open_day_is_blocked(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "today", "state": "OPEN"}]}
        result = check(fields, clause, maps, session, language="te-IN")
        assert result.reason is BlockReason.BLOCKED_HOURS, (clause, result)

    def test_a_holiday_word_needs_a_declared_claim(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check({}, "Holiday sir.", maps, session)
        assert result.reason is BlockReason.BLOCKED_HOURS, result
        assert result.detail == "HOURS_NOT_DECLARED"

    def test_ordinal_dates_are_dates(self, maps: CompiledMaps, session: SessionFacts) -> None:
        for clause in (
            "Come on the fifteenth of November.",
            "Come on the fifteenth.",
            "पंद्रहवीं तारीख को आइए।",
        ):
            result = check({}, clause, maps, session, language="hi-IN")
            assert result.detail == "DATE_NOT_DECLARED", (clause, result)

    def test_an_ordinal_outside_a_date_frame_is_a_word(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check({}, "This is your first visit.", maps, session).passed


# ---------------------------------------------------------------------------
# Hold-on idioms and callback timing (SC-250)
# ---------------------------------------------------------------------------

SLA = {"fact_claims": ["FACT.callback_sla_minutes"]}


class TestIdiomsAndCallbacks:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("One moment please.", "en-IN"),
            ("Please hold on for a moment.", "en-IN"),
            ("Ek minute ruk jaiye please.", "hi-IN"),
            ("కృపయా ఒక్క నిమిషం.", "te-IN"),
        ],
    )
    def test_a_hold_on_phrase_passes(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check({}, clause, maps, session, language=language).passed, clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Root canal takes one minute.", "en-IN"),
            ("It will be done in one second.", "en-IN"),
            ("Root canal ek minute mein ho jayega.", "hi-IN"),
            ("రూట్ కెనాల్ ఒక్క నిమిషం లో అవుతుంది.", "te-IN"),
        ],
    )
    def test_a_duration_cue_overrides_the_idiom(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert not check({}, clause, maps, session, language=language).passed, clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("We will call you back in one minute.", "en-IN"),
            ("एक मिनट में कॉल करेंगे।", "hi-IN"),
            ("ఒక్క నిమిషం లో కాల్ చేస్తాం.", "te-IN"),
        ],
    )
    def test_a_callback_cue_overrides_the_idiom(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check(SLA, clause, maps, session, language=language).detail == "CALLBACK_NOT_SLA", clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("We will call you back right away.", "en-IN"),
            ("We will call you back immediately.", "en-IN"),
            ("तुरंत कॉल करेंगे।", "hi-IN"),
            ("अभी कॉल करेंगे।", "hi-IN"),
            ("వెంటనే కాల్ చేస్తాం.", "te-IN"),
        ],
    )
    def test_immediate_timing_is_checked_against_the_sla(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check(SLA, clause, maps, session, language=language).detail == "CALLBACK_NOT_SLA", clause

    def test_a_short_sla_may_promise_immediate(self, session: SessionFacts) -> None:
        quick = make_maps(
            {"fact_map": {"FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 5}}}
        )
        assert check(SLA, "We will call you back right away.", quick, session).passed

    def test_a_callback_with_no_timing_needs_no_sla(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check({}, "We will call you back.", maps, session).passed
        assert check({}, "We will call you back soon.", maps, session).passed


# ---------------------------------------------------------------------------
# Location claims (SC-259) and vague durations (SC-260)
# ---------------------------------------------------------------------------


LOCATION_FIELDS: dict[str, Any] = {"fact_claims": ["FACT.address"]}


class TestLocationClaims:
    @pytest.mark.parametrize(
        "clause",
        [
            "We are in Banjara Hills.",
            "We are at Banjara Hills, Hyderabad.",
            "మేము బంజారా హిల్స్ లో ఉన్నాము.",
            "हम बंजारा हिल्स में हैं।",
        ],
    )
    def test_places_in_the_cited_address_pass(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check(LOCATION_FIELDS, clause, maps, session, language="te-IN").passed, clause

    @pytest.mark.parametrize(
        "clause",
        [
            "We are in Jubilee Hills.",
            "मेरा क्लिनिक नहीं, हम जुबली हिल्स में हैं।",
            "We are in Banjara Hills, next to Apollo Hospital.",
        ],
    )
    def test_an_invented_place_is_blocked(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(LOCATION_FIELDS, clause, maps, session, language="hi-IN")
        assert result.detail == "PLACE_NOT_IN_ADDRESS", (clause, result)

    def test_a_location_claim_must_cite_the_address(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check({}, "We are in Banjara Hills.", maps, session).detail == "ADDRESS_NOT_DECLARED"

    def test_a_cue_with_no_capitalized_place_is_not_a_location_claim(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert check({}, "We are in touch with the doctor.", maps, session).passed
        assert check({}, "We are at your service.", maps, session).passed


@pytest.mark.parametrize(
    "clause",
    ["It takes a couple of hours.", "It takes a few minutes.", "Kuch din lagenge.", "కొన్ని రోజులు పడుతుంది."],
)
def test_vague_durations_fail_closed(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = check({}, clause, maps, session, language="hi-IN")
    assert not result.passed, (clause, result)
    assert result.detail == "VAGUE_DURATION", (clause, result)


def test_vague_quantities_of_other_things_are_fine(maps: CompiledMaps, session: SessionFacts) -> None:
    assert check({}, "I have a few questions for you.", maps, session).passed


# ---------------------------------------------------------------------------
# The range qualifier must be attached to the price (SC-261)
# ---------------------------------------------------------------------------

FROM_BOUND = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500], "qualifier": "FROM"}]}
UP_TO_BOUND = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [6500], "qualifier": "UP_TO"}]}


@pytest.mark.parametrize(
    ("clause", "fields"),
    [
        ("We will take ₹4,500 from you for the root canal.", FROM_BOUND),
        ("Root canal doctor se ₹4,500 kaha gaya hai.", FROM_BOUND),
        ("Root canal ₹4,500 sir, from the first visit.", FROM_BOUND),
    ],
)
def test_a_detached_qualifier_does_not_count(
    clause: str, fields: dict[str, Any], maps: CompiledMaps, session: SessionFacts
) -> None:
    assert check(fields, clause, maps, session, language="hi-IN").detail == "RANGE_BOUND_WITHOUT_QUALIFIER", (
        clause
    )


@pytest.mark.parametrize(
    ("clause", "fields"),
    [
        ("Root canal starts from ₹4,500.", FROM_BOUND),
        ("Root canal ₹4,500 se shuru hai.", FROM_BOUND),
        ("Root canal ₹4,500 nundi untundi.", FROM_BOUND),
        ("Root canal up to ₹6,500.", UP_TO_BOUND),
        ("रूट कैनाल छह हज़ार पाँच सौ रुपये तक है।", UP_TO_BOUND),
    ],
)
def test_an_attached_qualifier_counts(
    clause: str, fields: dict[str, Any], maps: CompiledMaps, session: SessionFacts
) -> None:
    result = check(fields, clause, maps, session, language="hi-IN")
    assert result.passed, (clause, result)


def test_qualifier_attachment_rejects_a_conflict() -> None:
    tokens = tokenize("from ₹500 varaku")
    assert qualifier_attached(tokens, 1, 3) is None


# ---------------------------------------------------------------------------
# Place skeletons
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Banjara", "బంజారా"),
        ("Banjara", "बंजारा"),
        ("Koti", "కోటి"),
        ("Hyderabad", "హైదరాబాద్"),
    ],
)
def test_place_words_compare_across_scripts(first: str, second: str) -> None:
    assert place_skeleton(first) == place_skeleton(second), (first, second)


def test_fixture_address_supports_these_tests() -> None:
    address = CLINIC_MAPS["fact_map"]["FACT.address"]["value"]
    assert "Banjara Hills" in address
    assert normalize_word("Banjara") == "banjara"
