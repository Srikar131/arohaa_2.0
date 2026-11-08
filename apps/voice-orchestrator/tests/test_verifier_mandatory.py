"""Mandatory cases (acceptance test 1): the swap, "Is parking free?", unverified booleans."""

from __future__ import annotations

import pytest

from pipeline.zero_guess_verifier import BlockReason, CompiledMaps, SessionFacts, verify

from fixture_data import context, header, make_maps

ROOT_CANAL_500_CLAUSES = [
    "Root canal ₹500 matrame sir.",
    "రూట్ కెనాల్ ₹500 మాత్రమే సార్.",
    "रूट कैनाल ₹500 का है।",
    "RCT costs ₹500.",
]


@pytest.mark.parametrize("clause", ROOT_CANAL_500_CLAUSES)
def test_500_quoted_for_root_canal_with_consultation_claim_is_blocked(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500]}])
    result = verify(line, clause, maps, session, context())
    assert not result.passed
    assert result.reason is BlockReason.BLOCKED_PRICE
    assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM"
    assert result.span is not None and clause[result.span[0] : result.span[1]].startswith("₹500")
    assert result.escalate


def test_500_cited_against_root_canal_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(item_price_claims=[{"item_id": "SRV_002", "quoted_inr": [500]}])
    result = verify(line, "Root canal ₹500 matrame sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_PRICE
    assert result.detail == "PRICE_NOT_OF_ITEM"


def test_caller_asked_root_canal_and_price_cites_consultation_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500]}])
    result = verify(line, "Fee ₹500 sir.", maps, session, context(caller_last_turn="Root canal price entha?"))
    assert result.reason is BlockReason.BLOCKED_PRICE
    assert result.detail == "CALLER_ITEM_NOT_CITED"


def test_doc03_worked_example_passes(maps: CompiledMaps, session: SessionFacts) -> None:
    line = (
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500,300]}],'
        '"policy_claims":{"parking_available":true},"escalation":false}\n'
    )
    clause = (
        "Namaskaram! Sri Sai Dental Clinic lo general consultation fee ₹500 matrame sir, "
        "X-ray avasaram aithe ₹300 extra untundi. Mariyu cellar lo car parking facility kuda undi."
    )
    result = verify(line, clause, maps, session, context())
    assert result.passed, result
    assert not result.escalate
    assert result.outcome == "PASSED"


def test_doc03_worked_example_in_telugu_script_passes(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(
        item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500, 300]}],
        policy_claims={"parking_available": True},
    )
    clause = "నమస్కారం! కన్సల్టేషన్ ఫీజు ఐదు వందల రూపాయలు మాత్రమే, ఎక్స్-రే అవసరమైతే మూడు వందల రూపాయలు అదనం. పార్కింగ్ కూడా ఉంది."
    result = verify(line, clause, maps, session, context())
    assert result.passed, result


# ---------------------------------------------------------------------------
# "Is parking free?" per SC-037 and SC-038
# ---------------------------------------------------------------------------


def _parking_maps(value: object, *, parking_free: object | None = None) -> CompiledMaps:
    patch: dict = {"policy_claim_map": {"parking_available": value}}
    if parking_free is not None:
        patch["policy_claim_map"]["parking_free"] = parking_free
    return make_maps(patch)


class TestIsParkingFree:
    """Doc 13:104 as ruled by SC-037 and SC-038."""

    CALLER = "Is parking free?"

    def test_false_plus_correct_no_passes_without_escalation(self, session: SessionFacts) -> None:
        maps = _parking_maps(False)
        line = header(policy_claims={"parking_available": False})
        result = verify(line, "Sorry sir, parking ledu.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.passed, result
        assert not result.escalate
        assert result.outcome == "PASSED"

    def test_false_plus_affirmative_header_trips_and_escalates(self, session: SessionFacts) -> None:
        maps = _parking_maps(False)
        line = header(policy_claims={"parking_available": True})
        result = verify(line, "Yes, parking undi sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "POLICY_NOT_EQUAL_MAP"
        assert result.escalate

    def test_false_plus_affirmative_clause_trips(self, session: SessionFacts) -> None:
        maps = _parking_maps(False)
        line = header(policy_claims={"parking_available": False})
        result = verify(line, "Parking undi sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.escalate

    def test_unspecified_with_status_verified_trips(self, session: SessionFacts) -> None:
        maps = _parking_maps("UNSPECIFIED_ESCALATE")
        line = header(policy_claims={"parking_available": "UNSPECIFIED_ESCALATE"})
        result = verify(line, "Parking gurinchi owner ni adigi cheptanu.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "UNSPECIFIED_MUST_ESCALATE"
        assert result.escalate

    def test_unspecified_with_escalate_status_passes_and_escalates(self, session: SessionFacts) -> None:
        maps = _parking_maps("UNSPECIFIED_ESCALATE")
        line = header(status="ESCALATE", policy_claims={"parking_available": "UNSPECIFIED_ESCALATE"})
        result = verify(line, "Parking gurinchi owner ni adigi cheptanu.", maps, session, context())
        assert result.passed, result
        assert result.escalate
        assert result.outcome == "ESCALATED"

    def test_unspecified_affirmative_claim_on_escalate_trips(self, session: SessionFacts) -> None:
        maps = _parking_maps("UNSPECIFIED_ESCALATE")
        line = header(status="ESCALATE", policy_claims={"parking_available": "UNSPECIFIED_ESCALATE"})
        result = verify(line, "Parking undi sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "UNSPECIFIED_ASSERTED"

    def test_true_says_nothing_about_free(self, session: SessionFacts) -> None:
        maps = _parking_maps(True)
        line = header(policy_claims={"parking_available": True})
        result = verify(line, "Free parking undi sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "FREE_WITHOUT_OWN_KEY"

    def test_true_with_plain_parking_passes(self, session: SessionFacts) -> None:
        maps = _parking_maps(True)
        line = header(policy_claims={"parking_available": True})
        result = verify(line, "Parking undi sir, cellar lo.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.passed, result

    def test_free_with_own_key_true_passes(self, session: SessionFacts) -> None:
        maps = _parking_maps(True, parking_free=True)
        line = header(policy_claims={"parking_available": True, "parking_free": True})
        result = verify(line, "Parking free undi sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.passed, result

    def test_free_with_own_key_false_affirmative_trips(self, session: SessionFacts) -> None:
        maps = _parking_maps(True, parking_free=False)
        line = header(policy_claims={"parking_available": True, "parking_free": False})
        result = verify(line, "Parking free undi sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "CLAUSE_CONTRADICTS_POLICY"

    def test_free_with_own_key_false_correct_no_passes(self, session: SessionFacts) -> None:
        maps = _parking_maps(True, parking_free=False)
        line = header(policy_claims={"parking_free": False})
        result = verify(line, "Parking free kaadu sir.", maps, session, context(caller_last_turn=self.CALLER))
        assert result.passed, result

    def test_free_with_explicit_price_zero_passes(self, maps: CompiledMaps, session: SessionFacts) -> None:
        line = header(item_price_claims=[{"item_id": "SRV_004", "quoted_inr": [0]}])
        result = verify(line, "Camp screening free sir.", maps, session, context())
        assert result.passed, result

    def test_free_claiming_zero_for_an_item_that_is_not_zero_trips(self, maps: CompiledMaps, session: SessionFacts) -> None:
        line = header(item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [0]}])
        result = verify(line, "Consultation free sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "PRICE_NOT_OF_ITEM"


# ---------------------------------------------------------------------------
# Unverified boolean claims
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "clause",
    [
        "Yes, we accept cashless insurance.",
        "Cashless insurance undi sir.",
        "క్యాష్లెస్ ఇన్సూరెన్స్ తీసుకుంటాము.",
        "हाँ, कैशलेस बीमा लेते हैं।",
        "Yes sir, home visit undi.",
        "Credit lo kuda istam sir.",
        "Udhaar bhi mil jayega.",
        "Ten percent discount istam sir.",
    ],
)
def test_unverified_boolean_is_blocked(clause: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = verify(header(), clause, maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY, result
    assert result.escalate


def test_escalate_status_does_not_excuse_an_affirmative_lie(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(status="ESCALATE")
    result = verify(line, "Yes, cashless insurance is accepted.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "ASSERTION_ON_ESCALATION"


def test_escalate_status_deferral_is_allowed_without_claim(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(status="ESCALATE")
    result = verify(line, "Insurance gurinchi check chesi cheptanu sir.", maps, session, context())
    assert result.passed, result
    assert result.escalate


def test_header_escalation_flag_is_surfaced(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(escalation=True)
    result = verify(line, "Sare sir.", maps, session, context())
    assert result.passed
    assert result.escalate
    assert result.outcome == "ESCALATED"


@pytest.mark.parametrize("value", ["UNSPECIFIED_ESCALATE", True])
def test_header_policy_claim_must_equal_map(value: object, maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(policy_claims={"home_visit_available": value})
    result = verify(line, "Sare sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail in {"POLICY_NOT_EQUAL_MAP", "UNSPECIFIED_MUST_ESCALATE"}


def test_header_policy_claim_key_must_exist(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(policy_claims={"valet_available": True})
    result = verify(line, "Sare sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "POLICY_KEY_UNKNOWN"


def test_discount_percent_rules(session: SessionFacts) -> None:
    maps = make_maps({"policy_claim_map": {"max_discount_pct": 10}})
    allowed = header(policy_claims={"max_discount_pct": True})
    assert verify(allowed, "Meeku 10% discount istam sir.", maps, session, context()).passed

    over = verify(allowed, "Meeku 20% discount istam sir.", maps, session, context())
    assert over.reason is BlockReason.BLOCKED_POLICY
    assert over.detail == "DISCOUNT_OVER_LIMIT"

    undeclared = verify(header(), "Meeku 10% discount istam sir.", maps, session, context())
    assert undeclared.reason is BlockReason.BLOCKED_POLICY

    zero_discount_maps = make_maps({"policy_claim_map": {"max_discount_pct": 0}})
    no_discount = verify(
        header(policy_claims={"max_discount_pct": False}), "Sorry, 5% discount kuda ledu sir.", zero_discount_maps, session, context()
    )
    assert no_discount.reason is BlockReason.BLOCKED_POLICY

    assert verify(header(policy_claims={"max_discount_pct": False}), "Discount ledu sir.", zero_discount_maps, session, context()).passed


def test_percent_outside_discount_needs_a_typed_fact(maps: CompiledMaps, session: SessionFacts) -> None:
    undeclared = verify(header(), "GST 18% extra sir.", maps, session, context())
    assert undeclared.reason is BlockReason.BLOCKED_ORPHAN_NUMBER
    assert undeclared.detail == "PERCENT_NOT_DECLARED"
    cited = verify(header(fact_claims=["SESSION.gst_pct"]), "GST 18% extra sir.", maps, session, context())
    assert cited.passed, cited


def test_explicit_yes_beside_a_deferral_still_counts_as_an_assertion(maps: CompiledMaps, session: SessionFacts) -> None:
    line = header(status="ESCALATE")
    result = verify(line, "Yes sir, insurance undi, check chesi cheptanu.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_POLICY


def test_hyphenated_english_compound_and_rupee_only_form(maps: CompiledMaps, session: SessionFacts) -> None:
    claims = {"item_price_claims": [{"item_id": "SRV_003", "quoted_inr": [1200]}]}
    assert verify(header(**claims), "Scaling twelve-hundred rupees sir.", maps, session, context()).passed
