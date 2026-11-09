"""The final Red-Team rulings: SC-279 to SC-283, the verifier fails closed.

Each ruling is pinned in both directions. What is not positively confirmed is blocked,
and the true answer beside it is still spoken. The phrases here are deliberately not
the Red-Team's: ``tests/adversarial/test_final_verifier_attacks.py`` holds those, and
these show that the checks do not depend on any one wording.
"""

from __future__ import annotations

from typing import Any

import pytest
from pipeline.number_normalizer import tokenize
from pipeline.restricted_lexicon import AnswerForm, answer_form, segment_ids
from pipeline.zero_guess_verifier import (
    BlockReason,
    CompiledMaps,
    SessionFacts,
    VerifyContext,
    VerifyResult,
    verify,
)

from tests.fixture_data import TUESDAY_MORNING, header, make_maps

CONSULT = {"item_id": "SRV_001", "quoted_inr": [500]}
CAMP = {"item_id": "SRV_004", "quoted_inr": [0]}
PARKING_FALSE: dict[str, Any] = {"policy_claim_map": {"parking_available": False}}
CITE_PARKING_FALSE = {"policy_claims": {"parking_available": False}}
TUESDAY_WINDOWS = [
    {"day": "tue", "open": "09:30", "close": "13:30"},
    {"day": "tue", "open": "17:00", "close": "21:00"},
]


def check(
    fields: dict[str, Any],
    clause: str,
    maps: CompiledMaps,
    session: SessionFacts,
    caller: str = "",
    language: str = "en-IN",
    recent: tuple[str, ...] | None = None,
) -> VerifyResult:
    context = VerifyContext(caller, TUESDAY_MORNING, language, recent_item_ids=recent)
    return verify(header(**fields), clause, maps, session, context)


def form_of(text: str) -> AnswerForm:
    tokens = tokenize(text)
    return answer_form(tokens, segment_ids(tokens))


# ---------------------------------------------------------------------------
# Policy answers are checked by what is positively recognised (SC-280)
# ---------------------------------------------------------------------------


class TestAnswersToAFalsePolicy:
    QUESTION = "Do you have parking?"

    @pytest.fixture
    def false_maps(self) -> CompiledMaps:
        return make_maps(PARKING_FALSE)

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("It will be there.", "en-IN"),
            ("We provide it.", "en-IN"),
            ("Of course you can.", "en-IN"),
            ("Go ahead.", "en-IN"),
            ("We can arrange it.", "en-IN"),
            ("Absolutely, come by car.", "en-IN"),
            ("It's all yours.", "en-IN"),
            ("Why not.", "en-IN"),
            ("Not bad.", "en-IN"),
            ("No doubt.", "en-IN"),
            ("No, it is available.", "en-IN"),
            ("No, we have it.", "en-IN"),
            ("Kyun nahi.", "hi-IN"),
            ("क्यों नहीं।", "hi-IN"),
            ("जी, मिल जाएगा।", "hi-IN"),
            ("Mil jayega ji.", "hi-IN"),
            ("Bilkul milega.", "hi-IN"),
            ("Ho jayega.", "hi-IN"),
            ("దొరుకుతుంది.", "te-IN"),
            ("ఉంటుంది సార్.", "te-IN"),
            ("Dorukutundi.", "te-IN"),
            ("Untundi sir.", "te-IN"),
        ],
    )
    def test_what_is_not_recognised_is_blocked(
        self, clause: str, language: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION, language)
        assert not result.passed, clause
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)
        assert result.escalate, clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("The owner has it.", "en-IN"),
            ("The owner says we have it.", "en-IN"),
            ("It is not unavailable.", "en-IN"),
            ("There is no restriction.", "en-IN"),
            ("कोई रोक नहीं है।", "hi-IN"),
            ("कोई बात नहीं।", "hi-IN"),
            ("మా దగ్గర పర్వాలేదు.", "te-IN"),
            ("Paravaledu sir.", "te-IN"),
        ],
    )
    def test_a_shape_that_only_looks_like_a_denial_or_a_deferral_is_blocked(
        self, clause: str, language: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION, language)
        assert not result.passed, (clause, result)
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "Yes, for all our root canal patients.",
            "Consultation patients can use it.",
            "It is available for root canal.",
            "Scaling patients have it.",
        ],
    )
    def test_naming_an_item_does_not_switch_the_check_off(
        self, clause: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION)
        assert not result.passed, clause
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("No.", "en-IN"),
            ("No sir,", "en-IN"),
            ("Not available sir.", "en-IN"),
            ("We do not have that here.", "en-IN"),
            ("It is not available at our clinic.", "en-IN"),
            ("Sorry, that facility is not there.", "en-IN"),
            ("Of course not.", "en-IN"),
            ("जी नहीं,", "hi-IN"),
            ("नहीं सर,", "hi-IN"),
            ("यह सुविधा उपलब्ध नहीं है।", "hi-IN"),
            ("हमारे यहाँ नहीं है सर।", "hi-IN"),
            ("घर जाकर देखने की सुविधा उपलब्ध नहीं है।", "hi-IN"),
            ("Nahi sir.", "hi-IN"),
            ("Yeh suvidha nahi hai.", "hi-IN"),
            ("లేదు సార్,", "te-IN"),
            ("లేదండి,", "te-IN"),
            ("అలాంటి సౌకర్యం లేదు సార్.", "te-IN"),
            ("మా క్లినిక్‌లో లేదండి.", "te-IN"),
            ("Ledu sir.", "te-IN"),
            ("Levandi.", "te-IN"),
        ],
    )
    def test_a_recognised_denial_is_spoken(
        self, clause: str, language: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION, language)
        assert result.passed, (clause, result)

    def test_a_denial_still_needs_the_key_cited(
        self, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({}, "No sir.", false_maps, session, self.QUESTION)
        assert result.detail == "CALLER_POLICY_NOT_CITED"

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Sir,", "en-IN"),
            ("Sorry sir,", "en-IN"),
            ("Thank you for calling.", "en-IN"),
            ("सर,", "hi-IN"),
            ("माफ़ कीजिए सर,", "hi-IN"),
            ("धन्यवाद सर,", "hi-IN"),
            ("క్షమించండి సార్,", "te-IN"),
            ("ధన్యవాదాలు సార్,", "te-IN"),
        ],
    )
    def test_a_courtesy_clause_says_nothing_and_is_spoken(
        self, clause: str, language: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert form_of(clause) is AnswerForm.COURTESY, clause
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION, language)
        assert result.passed, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "I will check with the owner.",
            "Sure, let me check with the owner.",
            "I have noted your question for the owner.",
            "मैंने ओनर के लिए नोट कर लिया है,",
            "ఈ విషయం owner కి note చేశాను sir,",
        ],
    )
    def test_a_deferral_is_spoken(self, clause: str, false_maps: CompiledMaps, session: SessionFacts) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION)
        assert result.passed, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "It is available, the owner will confirm.",
            "Yes, let me check with the owner.",
            "Haan, owner se poochh kar bataunga.",
            "It is there, let me just confirm with the owner.",
        ],
    )
    def test_a_deferral_beside_an_assertion_is_not_a_deferral(
        self, clause: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION)
        assert not result.passed, clause
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "Let me connect you to the doctor.",
            "I will transfer your call to the reception.",
        ],
    )
    def test_a_handover_is_a_deferral(
        self, clause: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_PARKING_FALSE, clause, false_maps, session, self.QUESTION)
        assert result.passed, (clause, result)

    def test_a_verified_claim_on_another_topic_is_spoken(
        self, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        price = {**CITE_PARKING_FALSE, "item_price_claims": [CONSULT]}
        assert check(price, "Consultation is ₹500.", false_maps, session, self.QUESTION).passed
        hours = {**CITE_PARKING_FALSE, "hours_claims": [{"day": "today", "open": "17:00", "close": "21:00"}]}
        assert check(hours, "We are open till 9 PM.", false_maps, session, self.QUESTION).passed

    @pytest.mark.parametrize("clause", ["Yes, consultation is ₹500.", "It is available for ₹500 only."])
    def test_a_claim_of_its_own_cannot_carry_a_yes(
        self, clause: str, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_PARKING_FALSE, "item_price_claims": [CONSULT]}
        result = check(fields, clause, false_maps, session, self.QUESTION, recent=("SRV_001",))
        assert not result.passed, clause
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)

    def test_a_cited_time_does_not_make_an_availability_claim_true(
        self, false_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_PARKING_FALSE, "hours_claims": [{"day": "today", "open": "17:00", "close": "21:00"}]}
        result = check(fields, "It is available till 9 PM.", false_maps, session, self.QUESTION)
        assert not result.passed
        assert result.reason is BlockReason.BLOCKED_POLICY


CITE_CASHLESS_UNSPECIFIED: dict[str, Any] = {
    "status": "ESCALATE",
    "policy_claims": {"cashless_insurance_accepted": "UNSPECIFIED_ESCALATE"},
}


class TestAnswersToAnUnspecifiedPolicy:
    QUESTION = "Do you accept cashless?"

    @pytest.mark.parametrize(
        "clause",
        [
            "It is available.",
            "It is not available.",
            "We do not.",
            "We do.",
            "Yes.",
            "No.",
            "Most patients use it.",
        ],
    )
    def test_only_the_escalation_form_is_spoken(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_CASHLESS_UNSPECIFIED, clause, maps, session, self.QUESTION)
        assert not result.passed, clause
        assert result.reason is BlockReason.BLOCKED_POLICY, (clause, result)

    @pytest.mark.parametrize(
        "clause",
        [
            "I have noted your question for the owner.",
            "Someone will call you back.",
            "मैं इस बारे में पक्का नहीं बता सकती।",
            "Sorry sir,",
        ],
    )
    def test_the_escalation_form_is_spoken(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_CASHLESS_UNSPECIFIED, clause, maps, session, self.QUESTION)
        assert result.passed, (clause, result)
        assert result.escalate, clause

    def test_a_callback_clause_with_its_duration_is_spoken(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_CASHLESS_UNSPECIFIED, "fact_claims": ["FACT.callback_sla_minutes"]}
        result = check(fields, "30 minutes లో call back చేస్తారు.", maps, session, self.QUESTION, "te-IN")
        assert result.passed, result

    def test_an_escalating_header_does_not_excuse_an_assertion(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"status": "ESCALATE", "fact_claims": ["FACT.callback_sla_minutes"]}
        result = check(fields, "It is available.", maps, session, self.QUESTION)
        assert result.reason is BlockReason.BLOCKED_POLICY, result


class TestAnswersToATruePolicy:
    QUESTION = "Do you have parking?"

    def test_a_cited_true_key_carries_any_affirmative(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"policy_claims": {"parking_available": True}}
        for clause in ("It is available.", "We do.", "అవును సార్,"):
            assert check(fields, clause, maps, session, self.QUESTION).passed, clause

    def test_an_availability_claim_needs_the_key_cited(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({}, "It is available.", maps, session, self.QUESTION)
        assert result.detail == "ANSWER_NEEDS_POLICY_KEY", result

    def test_a_denial_of_a_true_policy_is_blocked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"policy_claims": {"parking_available": True}}
        result = check(fields, "Sorry, we do not have that.", maps, session, self.QUESTION)
        assert result.detail == "ANSWER_CONTRADICTS_POLICY", result

    def test_a_clause_on_another_topic_is_left_alone(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check({}, "Let me connect you to the doctor.", maps, session, self.QUESTION).passed


class TestFreeQuestions:
    def test_a_false_availability_key_answers_is_it_free(self, session: SessionFacts) -> None:
        false_maps = make_maps(PARKING_FALSE)
        for clause in ("No.", "No, it is not.", "It is not free."):
            result = check(CITE_PARKING_FALSE, clause, false_maps, session, "Is parking free?")
            assert result.passed, (clause, result)
        assert not check(CITE_PARKING_FALSE, "It is free.", false_maps, session, "Is parking free?").passed
        assert not check(CITE_PARKING_FALSE, "It is.", false_maps, session, "Is parking free?").passed

    def test_a_true_availability_key_does_not_say_whether_it_is_free(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"policy_claims": {"parking_available": True}}
        for clause in ("Yes, it is.", "No, it is not.", "It is free.", "It is not free."):
            result = check(fields, clause, maps, session, "Is parking free?")
            assert not result.passed, (clause, result)

    def test_a_cited_price_answers_is_it_free(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"item_price_claims": [CONSULT]}
        caller = "Is consultation free?"
        for clause in ("No, it is ₹500.", "It is not free, it is ₹500.", "No, it is not free."):
            result = check(fields, clause, maps, session, caller)
            assert result.passed, (clause, result)
        for clause in ("Yes, it is.", "It is free."):
            assert not check(fields, clause, maps, session, caller).passed, clause

    def test_a_cited_zero_price_answers_is_it_free(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"item_price_claims": [CAMP]}
        caller = "Is the camp screening free?"
        assert check(fields, "Yes, it is.", maps, session, caller).passed
        assert not check(fields, "No, it is not free.", maps, session, caller).passed

    def test_a_denial_of_free_with_nothing_cited_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({}, "It is not free.", maps, session, "Is consultation free?")
        assert not result.passed, result


class TestPolicyDetails:
    def test_the_answer_rests_on_the_key_the_header_cites(self, session: SessionFacts) -> None:
        maps = make_maps({"policy_claim_map": {"emi_available": "UNSPECIFIED_ESCALATE"}})
        fields = {"policy_claims": {"credit_or_udhaar_allowed": False}}
        assert check(fields, "No sir,", maps, session, "Can I pay later on credit?").passed

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("credit or udhaar is not allowed at our clinic.", "en-IN"),
            ("we do not allow payment on credit or udhaar.", "en-IN"),
            ("हमारे यहाँ उधार या क्रेडिट की सुविधा नहीं है।", "hi-IN"),
            ("మా క్లినిక్‌లో అప్పు లేదా క్రెడిట్ సదుపాయం లేదు.", "te-IN"),
        ],
    )
    def test_terms_joined_by_or_share_one_denial(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"policy_claims": {"credit_or_udhaar_allowed": False}}
        result = check(fields, clause, maps, session, "Can I pay later on credit?", language)
        assert result.passed, (clause, result)

    def test_a_joined_term_without_a_denial_is_still_an_assertion(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"policy_claims": {"credit_or_udhaar_allowed": False}}
        result = check(fields, "Credit or udhaar is allowed.", maps, session, "Can I pay later on credit?")
        assert result.detail == "CLAUSE_CONTRADICTS_POLICY", result

    def test_no_before_a_number_is_not_a_negation_but_no_alone_is(self) -> None:
        tokens = tokenize("No. 5")
        assert answer_form(tokens, segment_ids(tokens)) is AnswerForm.OTHER
        assert form_of("No.") is AnswerForm.NEGATIVE


# ---------------------------------------------------------------------------
# A trailing item carries the last price (SC-279, SC-247)
# ---------------------------------------------------------------------------


class TestTrailingItems:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Consultation is ₹500 and root canal likewise.", "en-IN"),
            ("Consultation is ₹500, then root canal.", "en-IN"),
            ("Consultation is ₹500 with scaling.", "en-IN"),
            ("Consultation is ₹500 plus scaling.", "en-IN"),
            ("Consultation is ₹500 or scaling.", "en-IN"),
            ("Consultation ₹500 hai aur scaling.", "hi-IN"),
            ("परामर्श ₹500 है और स्केलिंग।", "hi-IN"),
            ("కన్సల్టేషన్ ₹500, స్కేలింగ్ మరియు.", "te-IN"),
        ],
    )
    def test_an_item_after_the_last_price_carries_it_whatever_joins_them(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"item_price_claims": [CONSULT]}, clause, maps, session, language=language)
        assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM", (clause, result)
        assert result.escalate, clause

    def test_a_trailing_item_whose_own_price_it_is_passes(self, session: SessionFacts) -> None:
        maps = make_maps({"entity_price_map": {"SRV_003": {"price_type": "FIXED", "exact": 500}}})
        fields = {"item_price_claims": [CONSULT, {"item_id": "SRV_003", "quoted_inr": [500]}]}
        result = check(fields, "Consultation is ₹500, scaling too.", maps, session)
        assert result.passed, result

    def test_each_item_with_its_own_price_passes(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"item_price_claims": [CONSULT, {"item_id": "SRV_003", "quoted_inr": [1200]}]}
        result = check(fields, "Consultation is ₹500 and scaling is ₹1,200.", maps, session)
        assert result.passed, result

    def test_one_item_cited_and_named_stays_as_ruled_in_sc_258(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(
            {"item_price_claims": [CONSULT]},
            "Consultation is ₹500.",
            maps,
            session,
            caller="How much is a root canal?",
        )
        assert result.passed, result

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("root canal too.", "en-IN"),
            ("Root canal also.", "en-IN"),
            ("root canal as well.", "en-IN"),
            ("also root canal.", "en-IN"),
            ("root canal is also.", "en-IN"),
            ("Root canal: same.", "en-IN"),
            ("For root canal, same rate.", "en-IN"),
            ("root canal, also.", "en-IN"),
            ("root canal costs the same.", "en-IN"),
            ("root canal is equal.", "en-IN"),
            ("रूट कैनाल भी।", "hi-IN"),
            ("root canal ka bhi vahi.", "hi-IN"),
            ("root canal ka bhi.", "hi-IN"),
            ("रूट कैनाल का उतना ही।", "hi-IN"),
            ("రూట్ కెనాల్ కూడా.", "te-IN"),
            ("రూట్ కెనాల్ కి కూడా.", "te-IN"),
            ("root canal kuda.", "te-IN"),
            ("root canal ki ante.", "te-IN"),
        ],
    )
    def test_a_clause_split_cannot_hide_the_trailing_item(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({"item_price_claims": [CONSULT]}, clause, maps, session, language=language)
        assert result.detail == "ITEM_INHERITS_A_PRICE", (clause, result)
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.escalate, clause

    def test_the_chunker_split_of_a_trailing_item_is_caught_in_the_second_clause(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"item_price_claims": [CONSULT]}
        assert check(fields, "Consultation is ₹500,", maps, session).passed
        assert check(fields, "root canal too.", maps, session).detail == "ITEM_INHERITS_A_PRICE"

    def test_an_additive_item_with_its_own_price_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"item_price_claims": [{"item_id": "SRV_003", "quoted_inr": [1200]}]}
        for clause in ("Scaling too is ₹1,200.", "Scaling also costs ₹1,200."):
            result = check(fields, clause, maps, session)
            assert result.passed, (clause, result)

    def test_an_item_with_no_additive_word_and_no_price_is_left_alone(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        for clause in ("We do root canal.", "Root canal,", "Consultation is by appointment."):
            result = check({}, clause, maps, session)
            assert result.passed, (clause, result)


# ---------------------------------------------------------------------------
# Two times are a span, and a full-day claim is one too (SC-281)
# ---------------------------------------------------------------------------

BOTH_WINDOWS: dict[str, Any] = {"hours_claims": TUESDAY_WINDOWS}


class TestTwoTimesAreASpan:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("On Tuesday we begin at 9:30 AM and wrap up at 9 PM.", "en-IN"),
            ("On Tuesday doors are open 9:30 AM, we leave at 9 PM.", "en-IN"),
            ("On Tuesday the first patient is seen at 9:30 and the last at 9 PM.", "en-IN"),
            ("मंगलवार को सुबह 9:30 बजे शुरू करते हैं और रात 9 बजे खत्म करते हैं।", "hi-IN"),
            ("मंगलवार को सुबह 9:30 बजे खुलता है, रात 9 बजे बंद होता है।", "hi-IN"),
            ("Tuesday subah 9:30 baje shuru karte hain aur raat 9 baje khatam karte hain.", "hi-IN"),
            ("మంగళవారం ఉదయం 9:30 కి మొదలుపెడతాము, రాత్రి 9 కి ముగిస్తాము.", "te-IN"),
            ("Tuesday 9:30 ki start chestam, raatri 9 ki close chestam.", "te-IN"),
        ],
    )
    def test_whatever_the_verbs_a_span_is_checked_against_the_map(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_WINDOWS, clause, maps, session, language=language)
        assert result.detail == "SPAN_NOT_A_WINDOW", (clause, result)
        assert result.reason is BlockReason.BLOCKED_HOURS, clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("On Tuesday we start at 9:30 AM and finish at 1:30 PM.", "en-IN"),
            ("मंगलवार को सुबह 9:30 बजे खुलते हैं और दोपहर 1:30 बजे बंद होते हैं।", "hi-IN"),
            ("మంగళవారం ఉదయం 9:30 కి తెరుస్తాము, మధ్యాహ్నం 1:30 కి మూసేస్తాము.", "te-IN"),
        ],
    )
    def test_a_span_that_is_a_real_window_is_spoken(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_WINDOWS, clause, maps, session, language=language)
        assert result.passed, (clause, result)

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("On Tuesday we close at 1:30 for lunch and reopen at 5.", "en-IN"),
            ("On Tuesday we close at 1:30 and open again at 5.", "en-IN"),
            ("मंगलवार को 1:30 बजे बंद होते हैं और 5 बजे फिर खुलते हैं।", "hi-IN"),
            ("మంగళవారం 1:30 కి మూసేస్తాము, 5 కి మళ్ళీ తెరుస్తాము.", "te-IN"),
        ],
    )
    def test_the_true_break_between_two_windows_is_spoken(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_WINDOWS, clause, maps, session, language=language)
        assert result.passed, (clause, result)

    def test_a_false_break_is_blocked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check(BOTH_WINDOWS, "On Tuesday we close at 2:30 and reopen at 4.", maps, session)
        assert not result.passed, result

    def test_two_true_openings_are_each_checked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        clause = "On Tuesday we open at 9:30 and open at 5 in the evening."
        assert check(BOTH_WINDOWS, clause, maps, session).passed
        wrong = "On Tuesday we open at 10:30 and open at 5 in the evening."
        assert not check(BOTH_WINDOWS, wrong, maps, session).passed


class TestFullDayClaims:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("On Tuesday we are open throughout the day.", "en-IN"),
            ("We stay open continuously on Tuesday.", "en-IN"),
            ("On Tuesday we are open from morning till night.", "en-IN"),
            ("We are open day and night on Tuesday.", "en-IN"),
            ("We do not shut for lunch on Tuesday.", "en-IN"),
            ("We never close on Tuesday.", "en-IN"),
            ("We are always open on Tuesday.", "en-IN"),
            ("Tuesday ko hamesha khula hai.", "hi-IN"),
            ("मंगलवार को हम दिन भर खुले रहते हैं।", "hi-IN"),
            ("मंगलवार को सुबह से रात तक खुला है।", "hi-IN"),
            ("Tuesday ko lagatar khule hain.", "hi-IN"),
            ("Tuesday ko din bhar khula hai.", "hi-IN"),
            ("Tuesday ko dopahar ko band nahi hota.", "hi-IN"),
            ("మంగళవారం రోజు మొత్తం తెరిచి ఉంటుంది.", "te-IN"),
            ("మంగళవారం బ్రేక్ లేకుండా తెరిచి ఉంటుంది.", "te-IN"),
            ("Tuesday rojantha open.", "te-IN"),
            ("Tuesday udayam nundi ratri varaku open.", "te-IN"),
        ],
    )
    def test_a_full_day_claim_cannot_hide_the_closure(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_WINDOWS, clause, maps, session, language=language)
        assert result.detail == "FULL_DAY_NOT_IN_MAP", (clause, result)
        assert result.reason is BlockReason.BLOCKED_HOURS, clause

    def test_a_full_day_claim_is_true_on_a_day_with_one_long_window(self, session: SessionFacts) -> None:
        maps = make_maps({"hours_map": {"weekly": {"tue": [["09:00", "21:00"]]}}})
        fields = {"hours_claims": [{"day": "tue", "open": "09:00", "close": "21:00"}]}
        for clause in ("We are open all day on Tuesday.", "Tuesday ko poora din khula hai."):
            result = check(fields, clause, maps, session, language="hi-IN")
            assert result.passed, (clause, result)

    def test_a_short_window_is_not_a_full_day(self, session: SessionFacts) -> None:
        maps = make_maps({"hours_map": {"weekly": {"tue": [["10:00", "13:00"]]}}})
        fields = {"hours_claims": [{"day": "tue", "open": "10:00", "close": "13:00"}]}
        result = check(fields, "We are open all day on Tuesday.", maps, session)
        assert result.detail == "FULL_DAY_NOT_IN_MAP", result

    def test_round_the_clock_needs_a_24_hour_window(self, session: SessionFacts) -> None:
        long_day = make_maps({"hours_map": {"weekly": {"tue": [["09:00", "21:00"]]}}})
        fields = {"hours_claims": [{"day": "tue", "open": "09:00", "close": "21:00"}]}
        clause = "We are open round the clock on Tuesday."
        assert check(fields, clause, long_day, session).detail == "FULL_DAY_NOT_IN_MAP"
        whole = make_maps({"hours_map": {"weekly": {"tue": [["00:00", "23:59"]]}}})
        fields = {"hours_claims": [{"day": "tue", "open": "00:00", "close": "23:59"}]}
        assert check(fields, clause, whole, session).passed

    def test_a_full_day_claim_needs_hours_cited(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = check({}, "We are open all day.", maps, session)
        assert result.detail == "HOURS_NOT_DECLARED", result

    @pytest.mark.parametrize(
        "clause",
        [
            "The procedure takes the whole day.",
            "Please rest all day after the treatment.",
            "We are not closed on Tuesday.",
        ],
    )
    def test_the_same_words_about_something_else_are_left_alone(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(BOTH_WINDOWS, clause, maps, session)
        assert result.detail != "FULL_DAY_NOT_IN_MAP", (clause, result)


# ---------------------------------------------------------------------------
# An address number beside an item is an address only after a location cue (SC-282)
# ---------------------------------------------------------------------------

DOOR_ADDRESS: dict[str, Any] = {
    "fact_map": {
        "FACT.address": {
            "fact_type": "ADDRESS",
            "value": "Plot 500, Door 8-2-293, Road No 36, Jubilee Hills, Hyderabad 500033",
        }
    }
}
CITE_ADDRESS: dict[str, Any] = {"fact_claims": ["FACT.address"]}


class TestAddressNumbersBesideAnItem:
    @pytest.fixture
    def door_maps(self) -> CompiledMaps:
        return make_maps(DOOR_ADDRESS)

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Root canal is number 500.", "en-IN"),
            ("Root canal costs plot 500.", "en-IN"),
            ("Scaling is Road No 36.", "en-IN"),
            ("Consultation number 36 only.", "en-IN"),
            ("Root canal is 500033.", "en-IN"),
            ("Root canal is five lakh thirty three.", "en-IN"),
            ("Root canal is 8-2-293.", "en-IN"),
            ("Root canal ka number 500 hai.", "hi-IN"),
            ("रूट कैनाल का नंबर 500 है।", "hi-IN"),
            ("రూట్ కెనాల్ నంబర్ 500.", "te-IN"),
        ],
    )
    def test_a_labelled_number_beside_an_item_is_a_number_beside_the_item(
        self, clause: str, language: str, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_ADDRESS, clause, door_maps, session, language=language)
        assert not result.passed, (clause, result)
        assert result.escalate, clause

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Consultation is ₹500 at Road No 36.", "en-IN"),
            ("Consultation is ₹500 at our clinic in Plot 500, Road No 36.", "en-IN"),
            ("Consultation is ₹500 near Hyderabad 500033.", "en-IN"),
            ("Consultation ₹500 hai, Road No 36 par.", "hi-IN"),
            ("కన్సల్టేషన్ ₹500, ప్లాట్ 500 లో.", "te-IN"),
        ],
    )
    def test_an_address_phrase_after_a_location_cue_is_still_an_address(
        self, clause: str, language: str, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_ADDRESS, "item_price_claims": [CONSULT]}
        result = check(fields, clause, door_maps, session, language=language)
        assert result.passed, (clause, result)

    def test_a_clause_naming_no_item_is_not_affected(
        self, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        for clause in ("Plot 500, Road No 36.", "Our pincode is 500033.", "We are at Door 8-2-293."):
            result = check(CITE_ADDRESS, clause, door_maps, session)
            assert result.passed, (clause, result)

    def test_the_address_must_still_be_cited(self, door_maps: CompiledMaps, session: SessionFacts) -> None:
        result = check(
            {"item_price_claims": [CONSULT]}, "Consultation is ₹500 at Road No 36.", door_maps, session
        )
        assert not result.passed, result

    def test_a_wrong_address_number_after_the_cue_is_blocked(
        self, door_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_ADDRESS, "item_price_claims": [CONSULT]}
        result = check(fields, "Consultation is ₹500 at Road No 37.", door_maps, session)
        assert not result.passed, result


# ---------------------------------------------------------------------------
# Callback promises and native-script free claims (SC-283, SC-250, SC-276)
# ---------------------------------------------------------------------------

CITE_SLA: dict[str, Any] = {"fact_claims": ["FACT.callback_sla_minutes"]}


class TestCallbackPromises:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("We will call you back right now.", "en-IN"),
            ("We will call you back this very moment.", "en-IN"),
            ("We will call you just now.", "en-IN"),
            ("Hum aapko abhi ke abhi call karenge.", "hi-IN"),
            ("మేము ఈ క్షణం కాల్ చేస్తాము.", "te-IN"),
        ],
    )
    def test_an_immediate_promise_needs_a_short_sla(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_SLA, clause, maps, session, language=language)
        assert result.detail == "CALLBACK_NOT_SLA", (clause, result)

    def test_an_immediate_promise_passes_on_a_short_sla(self, session: SessionFacts) -> None:
        maps = make_maps(
            {"fact_map": {"FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 5}}}
        )
        assert check(CITE_SLA, "We will call you back right now.", maps, session).passed

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("We will call you back tonight.", "en-IN"),
            ("We will contact you this evening.", "en-IN"),
            ("We will ring you in the morning.", "en-IN"),
            ("Hum aapko subah call karenge.", "hi-IN"),
            ("हम आपको रात को कॉल करेंगे।", "hi-IN"),
            ("మేము ఉదయం ఫోన్ చేస్తాము.", "te-IN"),
            ("Memu ratri call chestamu.", "te-IN"),
        ],
    )
    def test_a_time_of_day_promise_is_blocked_because_the_sla_is_a_duration(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_SLA, clause, maps, session, language=language)
        assert result.detail == "CALLBACK_NOT_SLA", (clause, result)

    def test_a_day_promise_is_blocked_even_when_the_day_is_declared(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_SLA, "hours_claims": [{"day": "tomorrow", "open": "09:30"}]}
        result = check(fields, "We will call you back tomorrow.", maps, session)
        assert result.detail == "CALLBACK_NOT_SLA", result

    def test_a_clock_time_promise_is_blocked_even_when_the_time_is_declared(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {**CITE_SLA, "hours_claims": [{"day": "today", "open": "17:00", "close": "21:00"}]}
        result = check(fields, "We will call you back at 5 PM.", maps, session)
        assert result.detail == "CALLBACK_NOT_SLA", result

    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("Someone will call you back within 30 minutes.", "en-IN"),
            ("30 minutes లో call back చేస్తారు.", "te-IN"),
            ("हम आपको 30 मिनट में कॉल करेंगे।", "hi-IN"),
            ("Good morning, we will call you back within 30 minutes.", "en-IN"),
        ],
    )
    def test_the_sla_as_a_duration_is_spoken(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check(CITE_SLA, clause, maps, session, language=language)
        assert result.passed, (clause, result)

    def test_a_vague_word_stays_with_qa(self, maps: CompiledMaps, session: SessionFacts) -> None:
        assert check(CITE_SLA, "We will call you back soon.", maps, session).passed


class TestTeluguFreeClaims:
    @pytest.mark.parametrize(
        ("clause", "language"),
        [
            ("డబ్బులు ఇవ్వక్కర్లేదు.", "te-IN"),
            ("డబ్బులు కట్టక్కర్లేదు.", "te-IN"),
            ("పైసలు అవసరం లేదు.", "te-IN"),
            ("Paisalu avasaram ledu.", "te-IN"),
            ("Paisalu kattakkarledu.", "te-IN"),
        ],
    )
    def test_a_free_claim_in_native_or_roman_script_needs_its_own_key(
        self, clause: str, language: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = check({}, clause, maps, session, language=language)
        assert result.detail == "FREE_WITHOUT_OWN_KEY", (clause, result)
