"""The synthetic maps satisfy the contract and work with the real verifier, and the language plan is
complete."""

from __future__ import annotations

import json
from typing import Any

import pytest
from conversations import LANGUAGE_MODES as S2_LANGUAGE_MODES
from fact_graph import item_id
from jsonschema import Draft202012Validator
from pipeline.zero_guess_verifier import BlockReason
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from s3_config import LANGUAGE_MODES, SCHEMA_DIR
from synthetic_call import (
    build_compiled_maps,
    build_session_facts,
    compile_maps_document,
    language_for,
    plan_turns,
    safe_escalation_text,
    verify_clause,
)


@pytest.fixture(scope="module")
def maps():
    return build_compiled_maps()


@pytest.fixture(scope="module")
def session():
    return build_session_facts()


def header(**fields: Any) -> str:
    fields.setdefault("status", "VERIFIED")
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=False)


def test_document_validates_against_the_compiled_maps_contract() -> None:
    schema = json.loads((SCHEMA_DIR / "compiled-maps.v2.json").read_text(encoding="utf-8"))
    common = json.loads((SCHEMA_DIR / "common.v1.json").read_text(encoding="utf-8"))
    registry: Registry = Registry().with_resources(
        (document["$id"], Resource.from_contents(document, default_specification=DRAFT202012))
        for document in (schema, common)
    )
    errors = sorted(
        Draft202012Validator(schema, registry=registry).iter_errors(compile_maps_document()), key=str
    )
    assert errors == []


def test_range_items_keep_both_bounds() -> None:
    document = compile_maps_document()
    root_canal = document["entity_price_map"][item_id("root_canal")]
    assert root_canal["price_type"] == "RANGE_REQUIRES_INSPECTION"
    assert (root_canal["min"], root_canal["max"]) == (4500, 6500)
    assert "exact" not in root_canal


def test_the_verifier_passes_a_declared_fixed_price(maps, session) -> None:
    result = verify_clause(
        header(item_price_claims=[{"item_id": item_id("consultation"), "quoted_inr": [500]}]),
        "సాధారణ దంత సంప్రదింపు ఫీజు ₹500 మాత్రమే సార్.",
        maps,
        session,
        caller_last_turn="కన్సల్టేషన్ ఫీజు ఎంత?",
        language=LANGUAGE_MODES["te-IN"],
    )
    assert result.passed, result.detail


def test_the_verifier_passes_a_full_range_kept_in_one_clause(maps, session) -> None:
    result = verify_clause(
        header(item_price_claims=[{"item_id": item_id("root_canal"), "quoted_inr": [4500, 6500]}]),
        "रूट कैनाल का खर्च दांत के अनुसार ₹4500 से ₹6500 तक होता है,",
        maps,
        session,
        caller_last_turn="रूट कैनाल का कितना खर्च आएगा?",
        language=LANGUAGE_MODES["hi-IN"],
    )
    assert result.passed, result.detail


def test_the_verifier_blocks_an_undeclared_price(maps, session) -> None:
    result = verify_clause(
        header(item_price_claims=[{"item_id": item_id("consultation"), "quoted_inr": [500]}]),
        "సాధారణ దంత సంప్రదింపు ఫీజు ₹900 మాత్రమే సార్.",
        maps,
        session,
        caller_last_turn="ఫీజు ఎంత?",
        language=LANGUAGE_MODES["te-IN"],
    )
    assert not result.passed
    assert result.reason is BlockReason.BLOCKED_PRICE


def test_the_verifier_blocks_a_missing_header(maps, session) -> None:
    result = verify_clause(
        "", "Hello sir.", maps, session, caller_last_turn="hello", language=LANGUAGE_MODES["en-IN"]
    )
    assert not result.passed
    assert result.reason is BlockReason.BLOCKED_HEADER_INVALID


def test_an_escalation_clause_passes_with_the_callback_fact(maps, session) -> None:
    result = verify_clause(
        header(status="ESCALATE", fact_claims=["FACT.callback_sla_minutes"], escalation=True),
        "ఈ విషయం owner కి note చేశాను sir, 30 minutes లో call back చేస్తారు.",
        maps,
        session,
        caller_last_turn="cashless insurance తీసుకుంటారా?",
        language=LANGUAGE_MODES["tenglish"],
    )
    assert result.passed, result.detail
    assert result.escalate


@pytest.mark.parametrize("mode", list(LANGUAGE_MODES))
def test_safe_script_exists_for_every_language_mode_and_is_verifiable(mode: str, maps, session) -> None:
    language = LANGUAGE_MODES[mode]
    script = safe_escalation_text(language)
    assert script
    result = verify_clause(
        header(status="ESCALATE", escalation=True),
        script,
        maps,
        session,
        caller_last_turn="?",
        language=language,
    )
    assert result.passed, result.detail


def test_the_harness_language_table_covers_the_s2_modes() -> None:
    assert set(LANGUAGE_MODES) == set(S2_LANGUAGE_MODES)


def test_voices_and_language_codes_are_consistent() -> None:
    assert LANGUAGE_MODES["tenglish"].language_code == "te-IN"
    assert LANGUAGE_MODES["hinglish"].language_code == "hi-IN"
    assert LANGUAGE_MODES["tenglish"].asr_mode == "codemix"
    for language in LANGUAGE_MODES.values():
        assert language.caller_voice != language.assistant_voice
        assert language.cartesia_language in ("te", "hi", "en")


def test_plan_turns_cover_every_mode_and_map_to_settings() -> None:
    turns = plan_turns(25)
    assert {language_for(turn).mode for turn in turns} == set(LANGUAGE_MODES)
