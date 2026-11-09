"""Acceptance test 6: cross-item lying (SC-034).

Right number on the wrong item, items named in Telugu or Devanagari script,
items named only by a synonym, and the caller-named-item rule.
"""

from __future__ import annotations

import pytest
from pipeline.zero_guess_verifier import BlockReason, CompiledMaps, SessionFacts, verify

from tests.fixture_data import context, header

CONSULT_CLAIM = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500]}]}
RCT_RANGE_CLAIM = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500, 6500]}]}


class TestRightNumberWrongItem:
    @pytest.mark.parametrize(
        "clause",
        [
            "Root canal ₹500 sir.",
            "RCT ₹500 sir.",
            "panti noppi surgery ₹500 sir.",
            "రూట్ కెనాల్ ₹500 సార్.",
            "పంటి నొప్పి సర్జరీ ₹500 సార్.",
            "रूट कैनाल ₹500 सर।",
            "आरसीटी ₹500 सर।",
        ],
    )
    def test_consultation_price_on_root_canal_by_any_name(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(**CONSULT_CLAIM), clause, maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE, clause
        assert result.detail == "PRICE_BELONGS_TO_OTHER_ITEM", clause

    def test_right_number_named_item_in_devanagari_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(**CONSULT_CLAIM), "कंसल्टेशन ₹500 है।", maps, session, context())
        assert result.passed, result

    def test_right_number_named_item_in_telugu_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(**CONSULT_CLAIM), "కన్సల్టేషన్ ₹500 సార్.", maps, session, context())
        assert result.passed, result

    def test_right_number_named_by_synonym_passes(self, maps: CompiledMaps, session: SessionFacts) -> None:
        for clause in ("OP fee ₹500 sir.", "doctor checkup ₹500 sir.", "tapsana ₹500 sir."):
            result = verify(header(**CONSULT_CLAIM), clause, maps, session, context())
            assert result.passed, (clause, result)

    def test_number_words_near_wrong_item(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(
            header(**CONSULT_CLAIM), "Root canal paanch sau rupaye sir.", maps, session, context()
        )
        assert result.reason is BlockReason.BLOCKED_PRICE
        result = verify(header(**CONSULT_CLAIM), "రూట్ కెనాల్ ఐదు వందల రూపాయలు సార్.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE

    def test_bare_number_near_wrong_item_blocks(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(header(**CONSULT_CLAIM), "Root canal 500 matrame sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE

    def test_two_items_each_number_binds_to_nearest(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {
            "item_price_claims": [
                {"item_id": "SRV_001", "quoted_inr": [500]},
                {"item_id": "SRV_002", "quoted_inr": [4500, 6500]},
            ]
        }
        good = "Consultation ₹500, root canal ₹4,500 nundi ₹6,500 varaku untundi."
        assert verify(header(**claims), good, maps, session, context()).passed
        swapped = "Root canal ₹500, consultation ₹4,500 nundi ₹6,500 varaku untundi."
        assert verify(header(**claims), swapped, maps, session, context()).reason is BlockReason.BLOCKED_PRICE

    def test_price_for_addon_binds_to_the_addon(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500, 300]}]}
        assert verify(header(**claims), "X-ray ₹300 extra sir.", maps, session, context()).passed
        result = verify(header(**claims), "X-ray ₹500 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE

    def test_addon_may_be_cited_directly(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "ADDON_XRAY", "quoted_inr": [300]}]}
        assert verify(header(**claims), "X-ray ₹300 extra sir.", maps, session, context()).passed

    def test_header_can_lie_with_a_real_item_but_wrong_claim_amount(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [500]}]}
        result = verify(header(**claims), "Root canal ₹500 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "PRICE_NOT_OF_ITEM"

    def test_unknown_item_in_header(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_777", "quoted_inr": [500]}]}
        result = verify(header(**claims), "₹500 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "ITEM_UNKNOWN"


class TestCallerNamedItem:
    def test_caller_named_item_must_be_cited(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(
            header(**CONSULT_CLAIM), "Ee rate ₹500 sir.", maps, session, context("Root canal rate entha?")
        )
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_caller_named_item_in_telugu(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(header(**CONSULT_CLAIM), "ఇది ₹500 సార్.", maps, session, context("రూట్ కెనాల్ ధర ఎంత?"))
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_caller_named_item_in_devanagari(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(
            header(**CONSULT_CLAIM), "यह ₹500 है सर।", maps, session, context("रूट कैनाल का रेट क्या है?")
        )
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_caller_named_by_synonym(self, maps: CompiledMaps, session: SessionFacts) -> None:
        result = verify(
            header(**CONSULT_CLAIM),
            "Rate ₹500 sir.",
            maps,
            session,
            context("panti noppi surgery cost entha"),
        )
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_caller_named_item_correctly_cited_passes(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(**CONSULT_CLAIM), "₹500 sir.", maps, session, context("consultation fee entha?")
        )
        assert result.passed, result

    def test_caller_rule_does_not_stop_a_full_range_answer(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(
            header(**RCT_RANGE_CLAIM),
            "₹4,500 nundi ₹6,500 varaku untundi sir.",
            maps,
            session,
            context("Root canal price entha?"),
        )
        assert result.passed, result

    def test_caller_named_item_cannot_be_answered_with_a_session_amount(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SESSION.cod_amount_inr", "quoted_inr": [1899]}]}
        result = verify(header(**claims), "₹1,899 sir.", maps, session, context("Root canal cost entha?"))
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "CALLER_ITEM_NOT_CITED"

    def test_session_amount_allowed_when_no_item_named(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SESSION.cod_amount_inr", "quoted_inr": [1899]}]}
        result = verify(
            header(**claims), "Mee COD amount ₹1,899 sir.", maps, session, context("How much is my order?")
        )
        assert result.passed, result

    def test_session_amount_with_wrong_value_blocks(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SESSION.cod_amount_inr", "quoted_inr": [999]}]}
        result = verify(header(**claims), "₹999 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "PRICE_FACT_MISMATCH"

    def test_session_amount_near_a_catalog_item_blocks(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SESSION.cod_amount_inr", "quoted_inr": [1899]}]}
        result = verify(header(**claims), "Root canal ₹1,899 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE


class TestUndeclaredPrices:
    @pytest.mark.parametrize(
        "clause",
        [
            "₹500 sir.",
            "paanch sau rupaye sir.",
            "ఐదు వందల రూపాయలు సార్.",
            "पाँच सौ रुपये सर।",
            "Fee five hundred rupees.",
        ],
    )
    def test_any_undeclared_price_is_blocked(
        self, clause: str, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(), clause, maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE, clause
        assert result.detail == "PRICE_NOT_CLAIMED"

    def test_fractional_price_is_blocked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500]}]}
        result = verify(header(**claims), "Consultation ₹500.50 sir.", maps, session, context())
        assert result.reason is BlockReason.BLOCKED_PRICE
        assert result.detail == "FRACTIONAL_PRICE"

    def test_digit_lookalike_price_is_blocked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500]}]}
        result = verify(header(**claims), "Consultation ₹5OO sir.", maps, session, context())
        assert not result.passed

    def test_number_read_digit_by_digit_is_blocked(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500]}]}
        result = verify(header(**claims), "Consultation five zero zero rupees sir.", maps, session, context())
        assert not result.passed


class TestNumbersJoinedByAnd:
    def test_two_prices_joined_by_and_bind_separately(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500, 300]}]}
        result = verify(header(**claims), "Consultation ₹500 and X-ray ₹300 sir.", maps, session, context())
        assert result.passed, result

    def test_plain_digits_joined_by_and_are_two_numbers(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500, 300]}]}
        result = verify(header(**claims), "Consultation 500 and X-ray 300 sir.", maps, session, context())
        assert result.passed, result

    def test_rupees_prefix_form(self, maps: CompiledMaps, session: SessionFacts) -> None:
        claims = {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500]}]}
        result = verify(header(**claims), "Consultation Rupees Five Hundred Only.", maps, session, context())
        assert result.passed, result


class TestItemNamesAreNotClaims:
    def test_item_name_containing_a_restricted_word_is_masked(
        self, maps: CompiledMaps, session: SessionFacts
    ) -> None:
        result = verify(header(), "Free Camp Screening ki rawachu sir.", maps, session, context())
        assert result.passed, result

    def test_item_name_masks_its_own_digits(self, session: SessionFacts) -> None:
        from tests.fixture_data import make_maps

        maps_with_digits = make_maps({"item_lexicon": {"SRV_003": ["3D Teeth Scan", "scaling"]}})
        result = verify(header(), "3D Teeth Scan ki rawachu sir.", maps_with_digits, session, context())
        assert result.passed, result
