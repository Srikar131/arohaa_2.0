"""Doc 03's examples against the corrected contracts (SC-060 to SC-068, SC-029 to SC-036)."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from schema_tools.documents import validation_errors
from tests.doc03_examples import doc_03_fact_graph_example, load_fixture

FACT_GRAPH = "fact-graph.v2.json"
CONTROL_HEADER = "control-header.v2.json"


def test_corrected_fact_graph_matches_the_committed_fixture(corrected_fact_graph: dict[str, Any]) -> None:
    assert corrected_fact_graph == load_fixture("doc03_fact_graph_corrected.json")


def test_corrected_doc_03_example_validates(corrected_fact_graph: dict[str, Any]) -> None:
    assert validation_errors(FACT_GRAPH, corrected_fact_graph) == []


def test_uncorrected_doc_03_example_is_rejected() -> None:
    errors = validation_errors(FACT_GRAPH, doc_03_fact_graph_example())
    assert errors, "the uncorrected Doc 03 example must not validate"


def _mutated(document: dict[str, Any], path: list[str | int], value: Any) -> dict[str, Any]:
    copied = copy.deepcopy(document)
    node: Any = copied
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value
    return copied


@pytest.mark.parametrize(
    ("ruling", "path", "bad_value"),
    [
        (
            "SC-061 UNSPECIFIED is not a value",
            ["verified_policy_claims", "cashless_insurance_accepted"],
            "UNSPECIFIED",
        ),
        (
            "SC-062 NEVER_DISCOUNT is not a value",
            ["commercial_guardrails", "bargaining_policy"],
            "NEVER_DISCOUNT",
        ),
        ("SC-063 RANGE is not a value", ["catalog_and_pricing", 1, "price_type"], "RANGE"),
        ("SC-064 add-ons are objects", ["catalog_and_pricing", 0, "addons"], [300]),
        ("SC-066 overrides are objects", ["operating_hours", "holiday_overrides"], ["2026-11-08"]),
        ("SC-066 weekday keys only", ["operating_hours", "schedule"], {"mon_to_sat": []}),
        ("SC-067 prices are integer rupees", ["catalog_and_pricing", 0, "exact_price_inr"], 499.5),
        ("SC-067 prices are not strings", ["catalog_and_pricing", 0, "exact_price_inr"], "500"),
        (
            "SC-068 the script is per language",
            ["commercial_guardrails", "bargaining_refusal_script"],
            "Sir, ma clinic",
        ),
    ],
)
def test_corrected_shape_rejects_the_old_shape(
    corrected_fact_graph: dict[str, Any], ruling: str, path: list[str | int], bad_value: Any
) -> None:
    assert validation_errors(FACT_GRAPH, _mutated(corrected_fact_graph, path, bad_value)), ruling


def test_address_is_required_sc_065(corrected_fact_graph: dict[str, Any]) -> None:
    del corrected_fact_graph["business_identity"]["address"]
    assert validation_errors(FACT_GRAPH, corrected_fact_graph)


def test_doc_03_control_header_validates(doc03_control_header: dict[str, Any]) -> None:
    assert validation_errors(CONTROL_HEADER, doc03_control_header) == []


@pytest.mark.parametrize(
    ("name", "bad_header"),
    [
        ("status wrong type", {"status": 1}),
        ("status not an allowed value", {"status": "MAYBE"}),
        ("escalation wrong type", {"escalation": "no"}),
        ("quoted_inr wrong type", {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": "500"}]}),
        ("quoted_inr holds floats", {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500.5]}]}),
        ("policy value wrong type", {"policy_claims": {"parking_available": "yes"}}),
        ("hours day malformed", {"hours_claims": [{"day": "someday"}]}),
        ("fact claim malformed", {"fact_claims": ["address"]}),
        ("empty claim list", {"item_price_claims": []}),
    ],
)
def test_header_with_a_wrong_type_fails(
    doc03_control_header: dict[str, Any], name: str, bad_header: dict[str, Any]
) -> None:
    header = {**doc03_control_header, **bad_header}
    assert validation_errors(CONTROL_HEADER, header), name


def test_header_with_an_unknown_field_fails(doc03_control_header: dict[str, Any]) -> None:
    assert validation_errors(CONTROL_HEADER, {**doc03_control_header, "confidence": 0.9})


def test_item_claim_with_an_unknown_field_fails(doc03_control_header: dict[str, Any]) -> None:
    doc03_control_header["item_price_claims"][0]["currency"] = "INR"
    assert validation_errors(CONTROL_HEADER, doc03_control_header)
