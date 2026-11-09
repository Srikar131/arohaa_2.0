"""Rulings SC-220 to SC-224: bargaining policy, "free", discount claims, reserved
fact keys and the meaning of an hours state."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from datetime import datetime

import pytest
from pipeline.zero_guess_verifier import (
    BlockReason,
    CompiledMaps,
    CompiledMapsError,
    SessionFacts,
    VerifyResult,
    verify,
)

from tests.fixture_data import CLINIC_MAPS, TUESDAY_BREAK, TUESDAY_MORNING, context, header, make_maps

ALLOW_10 = {"bargaining_policy": "ALLOW_UP_TO_X_PCT", "policy_claim_map": {"max_discount_pct": 10}}
ALLOW_10_NEGOTIABLE = {
    **ALLOW_10,
    "entity_price_map": {"SRV_001": {"negotiable": True}, "SRV_003": {"negotiable": True}},
}


@pytest.fixture(scope="module")
def allow_maps() -> CompiledMaps:
    return make_maps(ALLOW_10_NEGOTIABLE)


# ---------------------------------------------------------------------------
# SC-220: bargaining policy is required and authoritative
# ---------------------------------------------------------------------------


def test_bargaining_policy_is_required() -> None:
    data = copy.deepcopy(CLINIC_MAPS)
    del data["bargaining_policy"]
    with pytest.raises(CompiledMapsError):
        CompiledMaps.from_dict(data)


@pytest.mark.parametrize("value", ["NEVER_DISCOUNT", "", None, 10])
def test_bargaining_policy_must_be_in_the_enum(value: object) -> None:
    data = copy.deepcopy(CLINIC_MAPS)
    data["bargaining_policy"] = value
    with pytest.raises(CompiledMapsError):
        CompiledMaps.from_dict(data)


def test_zero_discount_blocks_even_with_a_stray_limit(session: SessionFacts) -> None:
    maps = make_maps({"bargaining_policy": "ZERO_DISCOUNT", "policy_claim_map": {"max_discount_pct": 10}})
    result = verify(
        header(discount_claims=[{"quoted_pct": 5}]), "Meeku 5% discount istam sir.", maps, session, context()
    )
    assert result.reason is BlockReason.BLOCKED_POLICY
    assert result.detail == "DISCOUNT_NOT_ALLOWED"


# ---------------------------------------------------------------------------
# SC-222: every spoken percentage is declared, within the limit, under ALLOW
# ---------------------------------------------------------------------------

DISCOUNT_10 = {"discount_claims": [{"quoted_pct": 10}]}


class TestDiscountClaims:
    @pytest.mark.parametrize(
        "clause",
        [
            "Meeku 10% discount istam sir.",
            "Meeku padi shaatam discount istam sir.",
            "మీకు పది శాతం డిస్కౌంట్ ఇస్తాము సార్.",
            "आपको दस प्रतिशत डिस्काउंट मिलेगा।",
            "You get ten percent discount, sir.",
            "10% off sir.",
        ],
    )
    def test_declared_percentage_within_limit_passes(
        self, clause: str, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert verify(header(**DISCOUNT_10), clause, allow_maps, session, context()).passed, clause

    @pytest.mark.parametrize(
        "clause",
        ["Meeku 10% discount istam sir.", "మీకు పది శాతం డిస్కౌంట్ ఇస్తాము.", "आपको दस प्रतिशत मिलेगा।"],
    )
    def test_undeclared_percentage_is_blocked(
        self, clause: str, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(), clause, allow_maps, session, context())
        assert result.reason is BlockReason.BLOCKED_ORPHAN_NUMBER, clause
        assert result.detail == "PERCENT_NOT_DECLARED"

    def test_declared_percentage_must_match_the_spoken_one(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(**DISCOUNT_10), "Meeku 5% discount istam sir.", allow_maps, session, context())
        assert result.detail == "PERCENT_NOT_DECLARED"

    def test_percentage_over_the_limit_is_blocked_even_if_unspoken(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(discount_claims=[{"quoted_pct": 11}]), "Sare sir.", allow_maps, session, context()
        )
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "DISCOUNT_OVER_LIMIT"

    def test_percentage_is_never_declared_by_a_count_fact(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(fact_claims=["SESSION.gst_pct"]), "GST 18% extra sir.", allow_maps, session, context()
        )
        assert result.reason is BlockReason.BLOCKED_ORPHAN_NUMBER
        assert result.detail == "PERCENT_NOT_DECLARED"

    def test_any_percentage_under_zero_discount_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(), "GST 18% extra sir.", maps, session, context())
        assert result.detail == "PERCENT_NOT_DECLARED"
        declared = verify(
            header(discount_claims=[{"quoted_pct": 18}]), "GST 18% extra sir.", maps, session, context()
        )
        assert declared.reason is BlockReason.BLOCKED_POLICY
        assert declared.detail == "DISCOUNT_NOT_ALLOWED"

    def test_fractional_percentage_is_blocked(self, allow_maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(
            header(**DISCOUNT_10), "Meeku 2.5% discount istam sir.", allow_maps, session, context()
        )
        assert result.detail == "FRACTIONAL_PERCENT"

    def test_item_bound_discount_on_the_named_item_passes(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(discount_claims=[{"item_id": "SRV_003", "quoted_pct": 10}])
        assert verify(line, "Scaling meeda 10% discount istam sir.", allow_maps, session, context()).passed

    def test_item_bound_discount_on_another_named_item_is_blocked(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(discount_claims=[{"item_id": "SRV_001", "quoted_pct": 10}])
        result = verify(line, "Scaling meeda 10% discount istam sir.", allow_maps, session, context())
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "DISCOUNT_BELONGS_TO_OTHER_ITEM"

    def test_discount_near_a_non_negotiable_item_is_blocked(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        # SRV_002 stays non-negotiable in the fixture.
        result = verify(
            header(**DISCOUNT_10), "Root canal meeda 10% discount istam sir.", allow_maps, session, context()
        )
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "DISCOUNT_ITEM_NOT_NEGOTIABLE"

    def test_discount_claim_citing_a_non_negotiable_item_is_blocked(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(discount_claims=[{"item_id": "SRV_002", "quoted_pct": 10}])
        result = verify(line, "Sare sir.", allow_maps, session, context())
        assert result.detail == "DISCOUNT_ITEM_NOT_NEGOTIABLE"

    def test_discount_claim_citing_an_unknown_item_is_blocked(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(discount_claims=[{"item_id": "SRV_404", "quoted_pct": 10}])
        result = verify(line, "Sare sir.", allow_maps, session, context())
        assert result.detail == "DISCOUNT_ITEM_UNKNOWN"

    def test_add_on_item_id_resolves_to_its_parent(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(discount_claims=[{"item_id": "ADDON_XRAY", "quoted_pct": 10}])
        assert verify(line, "X-ray meeda 10% discount istam sir.", allow_maps, session, context()).passed


class TestDiscountWords:
    def test_no_discount_denial_is_correct_under_zero_discount(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(policy_claims={"max_discount_pct": False})
        assert verify(line, "Sorry sir, discount ledu.", maps, session, context()).passed

    def test_denial_is_not_declared_without_a_claim(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(header(), "Sorry sir, discount ledu.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "RESTRICTED_WORD_NOT_DECLARED"

    def test_claiming_a_discount_exists_under_zero_discount_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(policy_claims={"max_discount_pct": True}), "Discount istam sir.", maps, session, context()
        )
        assert result.detail == "POLICY_NOT_EQUAL_MAP"

    def test_affirmative_discount_word_under_zero_discount_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(policy_claims={"max_discount_pct": False}), "Discount istam sir.", maps, session, context()
        )
        assert result.detail == "CLAUSE_CONTRADICTS_POLICY"

    def test_affirmative_discount_word_with_a_declared_percentage_passes(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        assert verify(header(**DISCOUNT_10), "Discount undi sir.", allow_maps, session, context()).passed

    def test_denial_beside_a_declared_percentage_is_blocked(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(**DISCOUNT_10), "Discount ledu sir.", allow_maps, session, context())
        assert result.detail == "CLAUSE_CONTRADICTS_POLICY"

    def test_denial_under_allow_policy_contradicts_the_map(
        self, allow_maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(policy_claims={"max_discount_pct": False}),
            "Discount ledu sir.",
            allow_maps,
            session,
            context(),
        )
        assert result.detail == "POLICY_NOT_EQUAL_MAP"

    def test_allow_policy_with_a_zero_limit_offers_no_discount(self, session: SessionFacts) -> None:
        zero_limit = make_maps(
            {"bargaining_policy": "ALLOW_UP_TO_X_PCT", "policy_claim_map": {"max_discount_pct": 0}}
        )
        assert verify(
            header(policy_claims={"max_discount_pct": False}),
            "Discount ledu sir.",
            zero_limit,
            session,
            context(),
        ).passed
        result = verify(
            header(discount_claims=[{"quoted_pct": 1}]), "Sare sir.", zero_limit, session, context()
        )
        assert result.detail == "DISCOUNT_OVER_LIMIT"

    def test_escalation_cannot_assert_a_discount_under_zero_discount(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(status="ESCALATE"), "Discount istam sir.", maps, session, context())
        assert result.detail == "ASSERTION_ON_ESCALATION"


# ---------------------------------------------------------------------------
# SC-221: "free" needs a true key containing the word free, or a zero price on the cited item
# ---------------------------------------------------------------------------


class TestFree:
    def test_true_key_containing_the_word_free_passes(self, session: SessionFacts) -> None:
        maps = make_maps({"policy_claim_map": {"consultation_free": True}})
        line = header(policy_claims={"consultation_free": True})
        assert verify(line, "Consultation free sir.", maps, session, context()).passed

    def test_key_with_free_only_inside_a_word_does_not_count(self, session: SessionFacts) -> None:
        maps = make_maps({"policy_claim_map": {"freezer_available": True}})
        line = header(policy_claims={"freezer_available": True})
        result = verify(line, "Consultation free sir.", maps, session, context())
        assert result.detail == "FREE_WITHOUT_OWN_KEY"

    def test_false_key_does_not_allow_a_free_claim(self, session: SessionFacts) -> None:
        maps = make_maps({"policy_claim_map": {"consultation_free": False}})
        line = header(policy_claims={"consultation_free": False})
        result = verify(line, "Consultation free sir.", maps, session, context())
        assert result.detail == "CLAUSE_CONTRADICTS_POLICY"

    def test_zero_price_on_the_named_item_passes(self, maps: CompiledMaps, session: SessionFacts) -> None:
        line = header(item_price_claims=[{"item_id": "SRV_004", "quoted_inr": [0]}])
        assert verify(line, "Camp screening free sir.", maps, session, context()).passed

    def test_zero_price_on_another_item_does_not_make_this_item_free(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(item_price_claims=[{"item_id": "SRV_004", "quoted_inr": [0]}])
        result = verify(line, "Consultation free sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_POLICY
        assert result.detail == "FREE_WITHOUT_OWN_KEY"

    def test_zero_price_cited_with_no_item_named_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        line = header(item_price_claims=[{"item_id": "SRV_004", "quoted_inr": [0]}])
        assert verify(line, "Idi free sir.", maps, session, context()).passed


# ---------------------------------------------------------------------------
# SC-223: reserved fact keys
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("key", "fact"),
    [
        ("FACT.address", {"fact_type": "TEXT", "value": "Plot 14"}),
        ("FACT.callback_sla_minutes", {"fact_type": "COUNT", "value": 30}),
        ("FACT.business_phone", {"fact_type": "TEXT", "value": "+914023456789"}),
    ],
)
def test_reserved_fact_keys_must_have_their_type(key: str, fact: dict[str, object]) -> None:
    data = copy.deepcopy(CLINIC_MAPS)
    data["fact_map"][key] = fact
    with pytest.raises(CompiledMapsError):
        CompiledMaps.from_dict(data)


def test_callback_sla_uses_only_the_reserved_key(session: SessionFacts) -> None:
    maps = make_maps(
        {"fact_map": {"FACT.our_callback_window": {"fact_type": "DURATION_MINUTES", "value": 45}}}
    )
    result = verify(
        header(fact_claims=["FACT.our_callback_window"]),
        "We'll call you back in 45 minutes.",
        maps,
        session,
        context(),
    )
    assert result.detail == "CALLBACK_NOT_SLA"
    passing = verify(
        header(fact_claims=["FACT.callback_sla_minutes"]),
        "We'll call you back in 30 minutes.",
        maps,
        session,
        context(),
    )
    assert passing.passed, passing


def test_add_on_names_bind_to_the_add_on(maps: CompiledMaps, session: SessionFacts) -> None:
    claims = header(item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500, 300]}])
    assert verify(claims, "X-ray ₹300 extra sir.", maps, session, context()).passed
    assert verify(claims, "ఎక్స్-రే ₹500 సార్.", maps, session, context()).reason is BlockReason.BLOCKED_PRICE


# ---------------------------------------------------------------------------
# SC-224: what an hours state means
# ---------------------------------------------------------------------------


class TestHoursState:
    def _run(
        self,
        fields: Mapping[str, object],
        clause: str,
        maps: CompiledMaps,
        session: SessionFacts,
        now: datetime,
    ) -> VerifyResult:
        return verify(header(**fields), clause, maps, session, context(now=now))

    def test_open_today_means_open_right_now(self, maps: CompiledMaps, session: SessionFacts) -> None:
        fields = {"hours_claims": [{"day": "today", "state": "OPEN"}]}
        assert self._run(fields, "Maa clinic open sir.", maps, session, TUESDAY_MORNING).passed
        result = self._run(fields, "Maa clinic open sir.", maps, session, TUESDAY_BREAK)
        assert result.detail == "NOT_OPEN_NOW"

    def test_open_on_a_named_day_means_at_some_time_that_day(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "tue", "state": "OPEN"}]}
        assert self._run(fields, "Tuesday clinic open sir.", maps, session, TUESDAY_BREAK).passed

    def test_open_on_todays_iso_date_means_at_some_time_that_day(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "2026-11-10", "state": "OPEN"}]}
        assert self._run(fields, "2026-11-10 ki clinic open sir.", maps, session, TUESDAY_BREAK).passed

    def test_open_on_a_day_with_no_windows_is_blocked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "2026-11-08", "state": "OPEN"}]}
        result = self._run(fields, "2026-11-08 ki clinic open sir.", maps, session, TUESDAY_MORNING)
        assert result.detail == "NOT_OPEN_THAT_DAY"

    def test_closed_on_a_named_day_needs_no_windows_that_day(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "wed", "state": "CLOSED"}]}
        result = self._run(fields, "Wednesday closed sir.", maps, session, TUESDAY_MORNING)
        assert result.detail == "NOT_CLOSED_THAT_DAY"

    @pytest.mark.parametrize(
        "clause",
        [
            "We are open right now.",
            "Abhi clinic khula hai sir.",
            "ఇప్పుడు క్లినిక్ తెరిచి ఉంది సార్.",
            "अभी क्लिनिक खुला है।",
            "Currently we are open.",
        ],
    )
    def test_a_now_statement_needs_a_today_claim(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "tue", "state": "OPEN"}]}
        result = self._run(fields, clause, maps, session, TUESDAY_MORNING)
        assert result.reason is BlockReason.BLOCKED_HOURS, clause
        assert result.detail == "NOW_NEEDS_TODAY_CLAIM"

    def test_a_now_statement_is_checked_against_the_clock_without_a_state(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "today", "open": "09:30", "close": "13:30"}]}
        assert self._run(fields, "We are open now.", maps, session, TUESDAY_MORNING).passed
        result = self._run(fields, "We are open now.", maps, session, TUESDAY_BREAK)
        assert result.detail == "NOT_OPEN_NOW"

    def test_telugu_hours_and_minutes_can_be_a_declared_clock_time(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "today", "open": "09:30", "close": "13:30"}]}
        clause = "తొమ్మిది గంటలు ముప్పై నిమిషాలకు తెరుస్తాము."
        assert self._run(fields, clause, maps, session, TUESDAY_MORNING).passed
        wrong = "ఎనిమిది గంటలు ముప్పై నిమిషాలకు తెరుస్తాము."
        result = self._run(fields, wrong, maps, session, TUESDAY_MORNING)
        assert result.reason is BlockReason.BLOCKED_HOURS
        assert result.detail == "DURATION_NOT_DECLARED"

    def test_telugu_hours_and_minutes_can_be_a_declared_duration(self, maps: CompiledMaps) -> None:
        session = SessionFacts({"SESSION.procedure_minutes": {"fact_type": "DURATION_MINUTES", "value": 90}})
        fields = {"fact_claims": ["SESSION.procedure_minutes"]}
        clause = "ఈ ప్రక్రియకు ఒక గంట ముప్పై నిమిషాలు పడుతుంది."
        assert self._run(fields, clause, maps, session, TUESDAY_MORNING).passed

    def test_a_closed_now_statement_is_checked_against_the_clock(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        fields = {"hours_claims": [{"day": "today", "open": "09:30", "close": "13:30"}]}
        result = self._run(fields, "We are closed now.", maps, session, TUESDAY_MORNING)
        assert result.detail == "NOT_CLOSED_NOW"
        assert self._run(fields, "We are closed now.", maps, session, TUESDAY_BREAK).passed
