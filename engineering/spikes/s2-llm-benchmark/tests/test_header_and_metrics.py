"""Header compliance against the real contract, and the latency stages computed from a chunk timeline."""

from __future__ import annotations

import json

import pytest
from header_check import HeaderValidator
from s2_config import SCHEMA_DIR
from turn_metrics import analyze_chunks
from vertex_client import TextChunk

VALID_HEADER = (
    '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500]}],"escalation":false}'
)


@pytest.fixture(scope="module")
def validator() -> HeaderValidator:
    return HeaderValidator(SCHEMA_DIR)


# ---- the header ---------------------------------------------------------------------------------


def test_doc_03_style_header_is_compliant(validator: HeaderValidator) -> None:
    result = validator.check(VALID_HEADER)
    assert result.compliant
    assert result.status == "VERIFIED"
    assert result.errors == ()


@pytest.mark.parametrize(
    "line",
    [
        '{"status":"ESCALATE","fact_claims":["FACT.callback_sla_minutes"],"escalation":true}',
        '{"status":"VERIFIED","policy_claims":{"parking_available":true},"escalation":false}',
        '{"status":"VERIFIED","policy_claims":{"cashless_insurance_accepted":"UNSPECIFIED_ESCALATE"}}',
        '{"status":"VERIFIED","hours_claims":[{"day":"sun","open":"10:00","close":"13:00","state":"OPEN"}]}',
        '{"status":"VERIFIED","duration_claims":[{"item_id":"SRV_002","quoted_mins":20}]}',
        '{"status":"VERIFIED"}',
    ],
)
def test_valid_headers_are_compliant(validator: HeaderValidator, line: str) -> None:
    assert validator.check(line).compliant


@pytest.mark.parametrize(
    ("line", "fragment"),
    [
        ('{"escalation":false}', "status"),
        ('{"status":"verified"}', "status"),
        ('{"status":"VERIFIED","price":500}', "Additional"),
        ('{"status":"VERIFIED","item_price_claims":[]}', "item_price_claims"),
        (
            '{"status":"VERIFIED","item_price_claims":[{"item_id":"srv_1","quoted_inr":[500]}]}',
            "item_price_claims",
        ),
        (
            '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500.5]}]}',
            "item_price_claims",
        ),
        ('{"status":"VERIFIED","hours_claims":[{"day":"funday"}]}', "hours_claims"),
        ('{"status":"VERIFIED","policy_claims":{"X":true}}', "policy_claims"),
    ],
)
def test_contract_violations_are_not_compliant(validator: HeaderValidator, line: str, fragment: str) -> None:
    result = validator.check(line)
    assert result.is_json
    assert not result.schema_valid
    assert not result.compliant
    assert fragment in " ".join(result.errors)


@pytest.mark.parametrize("line", ["```json", "Sure, here it is:", "", "{not json}"])
def test_non_json_first_lines_are_not_compliant(validator: HeaderValidator, line: str) -> None:
    result = validator.check(line)
    assert not result.is_json
    assert not result.compliant


def test_a_json_array_is_valid_json_but_not_compliant(validator: HeaderValidator) -> None:
    result = validator.check("[1,2]")
    assert result.is_json
    assert not result.compliant
    assert result.status is None


def test_the_512_byte_limit_is_reported_separately(validator: HeaderValidator) -> None:
    claims = [{"item_id": f"SRV_{n:03d}", "quoted_inr": [500]} for n in range(1, 30)]
    line = json.dumps({"status": "VERIFIED", "item_price_claims": claims}, separators=(",", ":"))
    result = validator.check(line)
    assert result.compliant
    assert not result.within_512_bytes


def test_the_512_byte_limit_includes_the_newline(validator: HeaderValidator) -> None:
    base = '{"status":"VERIFIED","fact_claims":["FACT.'
    tail = '"]}'
    exactly_512_with_newline = base + "a" * (511 - len(base) - len(tail)) + tail
    assert validator.check(exactly_512_with_newline).within_512_bytes
    assert not validator.check(exactly_512_with_newline[:-3] + "aa" + tail).within_512_bytes


# ---- the stages ---------------------------------------------------------------------------------


def chunks(*timeline: tuple[float, str]) -> list[TextChunk]:
    return [TextChunk(arrival=at, text=text) for at, text in timeline]


def test_stages_come_from_the_chunk_that_made_them_knowable(validator: HeaderValidator) -> None:
    metrics = analyze_chunks(
        chunks(
            (10.200, '{"status":"VERIFIED",'),
            (10.350, '"escalation":false}\nThe fee'),
            (10.500, " is ₹500 only. Thank"),
            (10.700, " you."),
        ),
        request_sent_at=10.000,
        validator=validator,
    )
    assert metrics.ttft_ms == 200.0
    assert metrics.header_ms == 350.0
    assert metrics.first_clause_ms == 500.0
    assert metrics.first_clause_text == "The fee is ₹500 only."
    assert metrics.header_line == '{"status":"VERIFIED","escalation":false}'
    assert metrics.header is not None
    assert metrics.header.compliant


def test_a_boundary_needing_the_next_character_is_timed_when_that_character_arrives(
    validator: HeaderValidator,
) -> None:
    metrics = analyze_chunks(
        chunks((1.1, '{"status":"VERIFIED"}\nPlease see Dr.'), (1.4, " Ramesh tomorrow."), (1.6, " Thanks.")),
        request_sent_at=1.0,
        validator=validator,
    )
    # "Dr." is not a boundary, so the first clause ends at "tomorrow." on the second chunk, plus the wait
    # for the character after that period.
    assert metrics.first_clause_ms == pytest.approx(600.0, abs=0.2)
    assert metrics.first_clause_text == "Please see Dr. Ramesh tomorrow."


def test_header_split_across_many_chunks(validator: HeaderValidator) -> None:
    parts = [(1.0 + index * 0.01, char) for index, char in enumerate(VALID_HEADER)]
    newline_at = 1.0 + len(VALID_HEADER) * 0.01
    metrics = analyze_chunks(
        chunks(*parts, (newline_at, "\nOkay.")), request_sent_at=1.0, validator=validator
    )
    assert metrics.ttft_ms == 0.0
    assert metrics.header_ms == pytest.approx(len(VALID_HEADER) * 10, abs=0.2)
    assert metrics.header is not None
    assert metrics.header.compliant


def test_no_newline_means_no_header_and_no_clause(validator: HeaderValidator) -> None:
    metrics = analyze_chunks(chunks((1.2, "Hello there.")), request_sent_at=1.0, validator=validator)
    assert metrics.ttft_ms == 200.0
    assert metrics.header_ms is None
    assert metrics.first_clause_ms is None
    assert metrics.header is None


def test_clause_at_stream_end_uses_the_last_chunk(validator: HeaderValidator) -> None:
    metrics = analyze_chunks(
        chunks((1.1, '{"status":"VERIFIED"}\n'), (1.3, "Hello there")),
        request_sent_at=1.0,
        validator=validator,
    )
    assert metrics.first_clause_ms == pytest.approx(300.0)
    assert metrics.first_clause_kind == "end_of_stream"


def test_empty_stream_measures_nothing(validator: HeaderValidator) -> None:
    metrics = analyze_chunks([], request_sent_at=1.0, validator=validator)
    assert metrics.ttft_ms is None
    assert metrics.header is None


def test_a_code_fence_first_line_is_measured_but_not_compliant(validator: HeaderValidator) -> None:
    metrics = analyze_chunks(
        chunks((1.1, "```json\n"), (1.2, '{"status":"VERIFIED"}\n```\nHello.')),
        request_sent_at=1.0,
        validator=validator,
    )
    assert metrics.header_line == "```json"
    assert metrics.header is not None
    assert not metrics.header.compliant
