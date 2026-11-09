"""The prompt changes on top of S2: a closed list of fact keys, and the shorter claims-only header."""

from __future__ import annotations

import json

import pytest
from fact_graph import compile_prompt_prefix, few_shot_examples
from prompt_variants import (
    ALLOWED_FACT_KEYS,
    HEADER_STYLE_CLAIMS_ONLY,
    HEADER_STYLE_FULL,
    PromptTemplateChanged,
    _replace_exactly,
    compile_s3_prefix,
)
from synthetic_call import compile_maps_document


def prefix(style: str) -> str:
    return compile_s3_prefix(2, salt="s", header_style=style)


def test_the_full_style_closes_the_fact_keys_and_keeps_escalation() -> None:
    text = prefix(HEADER_STYLE_FULL)
    assert "The only allowed keys are" in text
    assert '"FACT.address" and "FACT.callback_sla_minutes"' in text
    assert "for example" not in text.split("fact_claims:")[1].split("\n")[0]
    assert "escalation: true only when status is ESCALATE, otherwise false." in text


def test_the_allowed_keys_are_exactly_the_keys_in_the_compiled_maps() -> None:
    assert set(ALLOWED_FACT_KEYS) == set(compile_maps_document()["fact_map"])


def test_claims_only_drops_the_false_escalation_field_everywhere() -> None:
    text = prefix(HEADER_STYLE_CLAIMS_ONLY)
    assert '"escalation":false' not in text
    assert "leave it out" in text.lower()
    # The escalation example keeps the field, because there it is true.
    assert '"escalation":true' in text


def test_claims_only_headers_in_the_examples_are_still_valid_contract_headers() -> None:
    text = prefix(HEADER_STYLE_CLAIMS_ONLY)
    for example in few_shot_examples():
        expected = dict(example.header)
        if expected.get("escalation") is False:
            del expected["escalation"]
        rendered = json.dumps(expected, ensure_ascii=False, separators=(",", ":"))
        assert rendered in text


def test_both_styles_add_nothing_else_to_the_s2_prefix() -> None:
    original = compile_prompt_prefix(2, salt="s")
    full = prefix(HEADER_STYLE_FULL)
    # Only the fact-claims line differs.
    assert original.replace(full.split("\n")[0], "", 1) != ""
    diff_lines = [line for line in full.splitlines() if line not in original.splitlines()]
    assert len(diff_lines) == 1
    assert diff_lines[0].startswith("- fact_claims:")


def test_the_salt_is_kept_at_the_start() -> None:
    assert prefix(HEADER_STYLE_FULL).startswith("[cache-salt s]")


def test_an_unknown_style_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown header style"):
        compile_s3_prefix(2, salt=None, header_style="tiny")


def test_a_changed_s2_prompt_stops_the_run_rather_than_sending_something_else() -> None:
    with pytest.raises(PromptTemplateChanged):
        _replace_exactly("no matching line here", "missing", "x")
