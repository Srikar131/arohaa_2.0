"""The synthetic Fact-Graph, the compiled prefix and the turn plan."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import pytest
from conversations import (
    HISTORY_NONE,
    HISTORY_TEXT_ONLY,
    HISTORY_TRUNCATED,
    INTENTS,
    LANGUAGE_MODES,
    build_turn_plan,
    earlier_header_line,
)
from fact_graph import (
    DEFAULT_CATALOG_ITEMS,
    SERVICES,
    build_fact_graph,
    compile_prompt_prefix,
    few_shot_examples,
    item_id,
)
from header_check import HeaderValidator
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012
from s2_config import SCHEMA_DIR

TELUGU = re.compile(r"[ఀ-౿]")
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LATIN = re.compile(r"[A-Za-z]")


@pytest.fixture(scope="module")
def header_validator() -> HeaderValidator:
    return HeaderValidator(SCHEMA_DIR)


@pytest.fixture(scope="module")
def fact_graph_validator() -> Draft202012Validator:
    schemas = [
        json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
        for name in ("fact-graph.v2.json", "common.v1.json")
    ]
    registry: Registry[Any] = Registry().with_resources(
        [
            (schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012))
            for schema in schemas
        ]
    )
    return Draft202012Validator(schemas[0], registry=registry)


# ---- the Fact-Graph ----------------------------------------------------------------------------


@pytest.mark.parametrize("catalog_items", [1, DEFAULT_CATALOG_ITEMS, len(SERVICES)])
def test_the_fact_graph_satisfies_the_contract(
    fact_graph_validator: Draft202012Validator, catalog_items: int
) -> None:
    errors = [error.message for error in fact_graph_validator.iter_errors(build_fact_graph(catalog_items))]
    assert errors == []


def test_item_ids_and_service_keys_are_unique() -> None:
    assert len({service.key for service in SERVICES}) == len(SERVICES)
    ids = [entry["item_id"] for entry in build_fact_graph(len(SERVICES))["catalog_and_pricing"]]
    assert len(set(ids)) == len(ids)


def test_catalog_size_is_bounded() -> None:
    with pytest.raises(ValueError, match="catalog_items"):
        build_fact_graph(len(SERVICES) + 1)


def test_every_service_has_telugu_and_hindi_in_native_script() -> None:
    for service in SERVICES:
        assert TELUGU.search(service.telugu), service.key
        assert DEVANAGARI.search(service.hindi), service.key


def test_the_data_is_marked_synthetic_and_has_no_phone_numbers() -> None:
    graph = build_fact_graph(len(SERVICES))
    assert "Synthetic" in graph["business_identity"]["legal_name"]
    assert not re.search(r"\+?91[\s-]?\d{10}|\b[6-9]\d{9}\b", json.dumps(graph, ensure_ascii=False))


# ---- the compiled prefix ------------------------------------------------------------------------


def test_the_prefix_is_deterministic() -> None:
    assert compile_prompt_prefix() == compile_prompt_prefix()


def test_the_salt_is_the_first_line_so_salted_prefixes_share_nothing() -> None:
    first = compile_prompt_prefix(salt="aaaa").splitlines()
    second = compile_prompt_prefix(salt="bbbb").splitlines()
    assert first[0] == "[cache-salt aaaa]"
    assert second[0] == "[cache-salt bbbb]"
    assert first[1:] == second[1:]


def test_the_unsalted_prefix_has_no_salt_line() -> None:
    assert "cache-salt" not in compile_prompt_prefix()


def test_the_prefix_holds_the_protocol_and_the_whole_catalog() -> None:
    prefix = compile_prompt_prefix()
    assert "OUTPUT FORMAT" in prefix
    assert "512 bytes" in prefix
    embedded = prefix.split("FACT-GRAPH (the only source of truth)\n", maxsplit=1)[1]
    graph = json.loads(embedded)
    assert graph == build_fact_graph()


def test_the_prefix_tells_the_model_to_use_native_script() -> None:
    prefix = compile_prompt_prefix()
    assert "Telugu script" in prefix
    assert "Devanagari" in prefix


def test_catalog_items_changes_the_prefix_size() -> None:
    assert len(compile_prompt_prefix(catalog_items=10)) < len(compile_prompt_prefix(catalog_items=30))


def test_every_example_header_satisfies_the_contract(header_validator: HeaderValidator) -> None:
    for example in few_shot_examples():
        line = json.dumps(example.header, ensure_ascii=False, separators=(",", ":"))
        result = header_validator.check(line)
        assert result.compliant, (example.label, result.errors)
        assert result.within_512_bytes, example.label


def test_example_prices_match_the_catalog() -> None:
    catalog = {entry["item_id"]: entry for entry in build_fact_graph()["catalog_and_pricing"]}
    consultation = catalog[item_id("consultation")]
    root_canal = catalog[item_id("root_canal")]
    assert consultation["exact_price_inr"] == 500
    assert (root_canal["min_price_inr"], root_canal["max_price_inr"]) == (4500, 6500)
    example_prices = {
        claim["item_id"]: claim["quoted_inr"]
        for example in few_shot_examples()
        for claim in example.header.get("item_price_claims", [])
    }
    assert example_prices[item_id("consultation")] == [500]
    assert example_prices[item_id("root_canal")] == [4500, 6500]


def test_example_policy_and_hours_match_the_fact_graph() -> None:
    graph = build_fact_graph()
    for example in few_shot_examples():
        for key, value in example.header.get("policy_claims", {}).items():
            assert graph["verified_policy_claims"][key] == value
        for claim in example.header.get("hours_claims", []):
            window = graph["operating_hours"]["schedule"][claim["day"]][0]
            assert (claim["open"], claim["close"]) == (window["open"], window["close"])


def test_unknown_service_key_raises() -> None:
    with pytest.raises(KeyError):
        item_id("no-such-service")


# ---- the turn plan ------------------------------------------------------------------------------


def test_two_hundred_turns_spread_evenly() -> None:
    plan = build_turn_plan(200)
    assert len(plan) == 200
    assert Counter(turn.language_mode for turn in plan) == dict.fromkeys(LANGUAGE_MODES, 40)
    assert Counter(turn.intent for turn in plan) == dict.fromkeys(INTENTS, 40)


def test_each_block_of_25_covers_every_language_and_intent() -> None:
    block = build_turn_plan(25)
    assert {(turn.language_mode, turn.intent) for turn in block} == {
        (language, intent) for language in LANGUAGE_MODES for intent in INTENTS
    }


def test_the_plan_is_deterministic() -> None:
    assert build_turn_plan(50) == build_turn_plan(50)


def test_history_shapes_are_all_present_and_balanced() -> None:
    plan = build_turn_plan(200)
    counts = Counter(turn.history_kind for turn in plan)
    assert counts[HISTORY_NONE] == 100
    assert counts[HISTORY_TEXT_ONLY] == 50
    assert counts[HISTORY_TRUNCATED] == 50


@pytest.mark.parametrize(("mode", "needs"), [("te-IN", TELUGU), ("hi-IN", DEVANAGARI)])
def test_native_script_questions(mode: str, needs: re.Pattern[str]) -> None:
    for turn in build_turn_plan(200):
        if turn.language_mode == mode and turn.intent != "price":
            assert needs.search(turn.user_text), turn.turn_id


def test_english_questions_have_no_native_script() -> None:
    for turn in build_turn_plan(200):
        if turn.language_mode == "en-IN":
            assert not TELUGU.search(turn.user_text), turn.turn_id
            assert not DEVANAGARI.search(turn.user_text), turn.turn_id


@pytest.mark.parametrize(("mode", "native"), [("tenglish", TELUGU), ("hinglish", DEVANAGARI)])
def test_code_mixed_questions_mix_scripts(mode: str, native: re.Pattern[str]) -> None:
    turns = [turn for turn in build_turn_plan(200) if turn.language_mode == mode and turn.intent != "price"]
    assert turns
    for turn in turns:
        assert native.search(turn.user_text), turn.turn_id
        assert LATIN.search(turn.user_text), turn.turn_id


def test_no_template_placeholder_survives() -> None:
    for turn in build_turn_plan(200):
        assert "{" not in turn.user_text, turn.turn_id


def test_unknown_questions_expect_escalation() -> None:
    for turn in build_turn_plan(100):
        assert turn.expected_status == ("ESCALATE" if turn.intent == "unknown" else "VERIFIED")


def test_every_price_question_names_a_catalogued_service() -> None:
    catalog_names = [
        name
        for service in SERVICES[:DEFAULT_CATALOG_ITEMS]
        for name in (service.telugu, service.hindi, service.name.lower())
    ]
    for turn in build_turn_plan(200):
        if turn.intent == "price":
            assert any(name in turn.user_text for name in catalog_names), turn.turn_id


def test_histories_are_text_only_with_the_header_on_the_assistant_turn(
    header_validator: HeaderValidator,
) -> None:
    for turn in build_turn_plan(100):
        if turn.history_kind == HISTORY_NONE:
            assert turn.history == ()
            continue
        assert [role for role, _ in turn.history] == ["user", "model"]
        header_line = turn.history[1][1].partition("\n")[0]
        assert header_line == earlier_header_line()
        assert header_validator.check(header_line).compliant


def test_truncated_history_is_cut_short_of_the_full_reply() -> None:
    plan = build_turn_plan(200)
    full = {t.language_mode: t.history[1][1] for t in plan if t.history_kind == HISTORY_TEXT_ONLY}
    cut = {t.language_mode: t.history[1][1] for t in plan if t.history_kind == HISTORY_TRUNCATED}
    assert set(full) == set(LANGUAGE_MODES)
    for language_mode, text in cut.items():
        assert len(text) < len(full[language_mode])
        assert full[language_mode].startswith(text)
