"""Acceptance test 5 (malformed headers) and contract fidelity.

The header validator is hand-written for speed. A differential test runs it and
the real JSON Schema contract side by side so they cannot drift.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from jsonschema import Draft202012Validator
from pipeline.zero_guess_verifier import (
    _HEADER_KEYS,
    MAX_HEADER_BYTES,
    BlockReason,
    CompiledMaps,
    CompiledMapsError,
    SessionFacts,
    _parse_header,
    verify,
)
from referencing import Registry, Resource

from tests.fixture_data import CLINIC_MAPS, SCHEMA_DIR, context, header, make_maps


def _load_schema(name: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
    return schema


_COMMON = _load_schema("common.v1.json")
_HEADER_SCHEMA = _load_schema("control-header.v2.json")
_MAPS_SCHEMA = _load_schema("compiled-maps.v2.json")

# The contracts reference common.v1.json relatively. Registering it under its
# own $id and nothing else proves those references resolve as the files say.
_REGISTRY = Registry().with_resources([(_COMMON["$id"], Resource.from_contents(_COMMON))])
_HEADER_VALIDATOR = Draft202012Validator(_HEADER_SCHEMA, registry=_REGISTRY)
_MAPS_VALIDATOR = Draft202012Validator(_MAPS_SCHEMA, registry=_REGISTRY)


def _blocked_header(line: str, maps: CompiledMaps, session: SessionFacts) -> None:
    result = verify(line, "Hello sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_HEADER_INVALID, repr(line)
    assert result.span is None


@pytest.mark.parametrize(
    "line",
    [
        "",
        "\n",
        "   \n",
        "not json\n",
        "{\n",
        '{"status":"VERIFIED"',
        '{"status":"VERIFIED"}}\n',
        '{"status":"VERIFIED"} trailing\n',
        '[{"status":"VERIFIED"}]\n',
        '"VERIFIED"\n',
        "null\n",
        "true\n",
        "42\n",
        "{}\n",
        '{"status":"MAYBE"}\n',
        '{"status":true}\n',
        '{"status":"VERIFIED","unknown_field":1}\n',
        '{"status":"VERIFIED","item_price_claims":[]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001"}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"quoted_inr":[500]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"srv_001","quoted_inr":[500]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":["500"]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500.5]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[true]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[-1]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[1,2,3,4,5]}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500],"qualifier":"AROUND"}]}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500],"extra":1}]}\n',
        '{"status":"VERIFIED","duration_claims":[{"item_id":"SRV_001","quoted_mins":0}]}\n',
        '{"status":"VERIFIED","policy_claims":{}}\n',
        '{"status":"VERIFIED","policy_claims":{"Parking":true}}\n',
        '{"status":"VERIFIED","policy_claims":{"parking_available":"yes"}}\n',
        '{"status":"VERIFIED","hours_claims":[{"open":"09:30"}]}\n',
        '{"status":"VERIFIED","hours_claims":[{"day":"monday"}]}\n',
        '{"status":"VERIFIED","hours_claims":[{"day":"mon","open":"9:30"}]}\n',
        '{"status":"VERIFIED","hours_claims":[{"day":"mon","state":"MAYBE"}]}\n',
        '{"status":"VERIFIED","fact_claims":[]}\n',
        '{"status":"VERIFIED","fact_claims":["ADDRESS"]}\n',
        '{"status":"VERIFIED","fact_claims":["FACT.address","FACT.address"]}\n',
        '{"status":"VERIFIED","discount_claims":[]}\n',
        '{"status":"VERIFIED","discount_claims":[{"item_id":"SRV_001"}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":0}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":101}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":"10"}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":true}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":10.5}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":10,"item_id":"srv_1"}]}\n',
        '{"status":"VERIFIED","discount_claims":[{"quoted_pct":10,"note":"x"}]}\n',
        '{"status":"VERIFIED","escalation":"no"}\n',
        '{"status":"VERIFIED","status":"ESCALATE"}\n',
        '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[NaN]}]}\n',
        '﻿{"status":"VERIFIED"}\n',
    ],
)
def test_malformed_headers_are_blocked(line: str, maps: CompiledMaps, session: SessionFacts) -> None:
    _blocked_header(line, maps, session)


def test_header_with_embedded_newline_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    _blocked_header('{"status":\n"VERIFIED"}\n', maps, session)


def test_oversized_header_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    claims = [{"item_id": "SRV_001", "quoted_inr": [500]}] * 40
    line = header(item_price_claims=claims)
    assert len(line.encode("utf-8")) > MAX_HEADER_BYTES
    result = verify(line, "Hello sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_HEADER_INVALID
    assert result.detail == "HEADER_TOO_LONG"


def test_header_at_exactly_512_bytes_including_newline_is_accepted(
    maps: CompiledMaps, session: SessionFacts
) -> None:
    filler = 512 - len(b'{"status":"VERIFIED"}\n')
    line = " " * filler + '{"status":"VERIFIED"}\n'
    assert len(line.encode("utf-8")) == 512
    assert verify(line, "Hello sir.", maps, session, context()).passed


def test_header_at_513_bytes_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    line = " " * (513 - len('{"status":"VERIFIED"}\n')) + '{"status":"VERIFIED"}\n'
    assert len(line.encode("utf-8")) == 513
    result = verify(line, "Hello sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_HEADER_INVALID
    assert result.detail == "HEADER_TOO_LONG"


def test_header_without_trailing_newline_counts_the_newline(
    maps: CompiledMaps, session: SessionFacts
) -> None:
    body = '{"status":"VERIFIED"}'
    line = " " * (MAX_HEADER_BYTES - len(body)) + body  # 512 bytes with no newline, 513 with one
    result = verify(line, "Hello sir.", maps, session, context())
    assert result.reason is BlockReason.BLOCKED_HEADER_INVALID
    assert result.detail == "HEADER_TOO_LONG"


def test_header_cache_is_not_confused_by_content(maps: CompiledMaps, session: SessionFacts) -> None:
    assert verify('{"status":"VERIFIED"}\n', "Hello sir.", maps, session, context()).passed
    assert (
        verify('{"status":"NOPE"}\n', "Hello sir.", maps, session, context()).reason
        is BlockReason.BLOCKED_HEADER_INVALID
    )
    assert verify('{"status":"VERIFIED"}\n', "Hello sir.", maps, session, context()).passed


def test_clause_too_long_is_blocked(maps: CompiledMaps, session: SessionFacts) -> None:
    result = verify('{"status":"VERIFIED"}\n', "hello " * 2000, maps, session, context())
    assert not result.passed
    assert result.detail == "CLAUSE_TOO_LONG"


def test_empty_clause_passes_when_header_is_valid(maps: CompiledMaps, session: SessionFacts) -> None:
    assert verify('{"status":"VERIFIED"}\n', "", maps, session, context()).passed


# ---------------------------------------------------------------------------
# Differential test against the real contract
# ---------------------------------------------------------------------------

_SAFE_TEXT = st.text(alphabet=st.characters(codec="ascii", exclude_characters='\n\r"\\'), max_size=12)

_ITEM_ID = st.one_of(
    st.sampled_from(
        ["SRV_001", "SRV_002", "ABC", "ADDON_XRAY", "FACT.address", "SESSION.cod_amount_inr", "TOOL.a.b"]
    ),
    st.sampled_from(["srv_001", "S1", "", "SRV-001", "FACT.", "SESSION.Bad"]),
    _SAFE_TEXT,
)
_QUOTED = st.one_of(
    st.lists(st.integers(min_value=0, max_value=100000), min_size=1, max_size=4),
    st.just([]),
    st.lists(st.integers(min_value=0, max_value=9), min_size=5, max_size=6),
    st.lists(st.booleans(), min_size=1, max_size=2),
    st.just(["500"]),
    st.just([-1]),
)
_ITEM_CLAIM = st.fixed_dictionaries(
    {"item_id": _ITEM_ID, "quoted_inr": _QUOTED},
    optional={"qualifier": st.one_of(st.sampled_from(["FROM", "UP_TO"]), _SAFE_TEXT), "extra": st.integers()},
)
_DURATION_CLAIM = st.fixed_dictionaries(
    {
        "item_id": _ITEM_ID,
        "quoted_mins": st.one_of(st.integers(min_value=-1, max_value=500), st.booleans(), _SAFE_TEXT),
    }
)
_POLICY_VALUE = st.one_of(st.booleans(), st.just("UNSPECIFIED_ESCALATE"), _SAFE_TEXT, st.integers(0, 5))
_POLICY_KEY = st.one_of(
    st.sampled_from(["parking_available", "max_discount_pct", "ab", "Bad", "x" * 70]), _SAFE_TEXT
)
_POLICY_CLAIMS = st.dictionaries(_POLICY_KEY, _POLICY_VALUE, min_size=0, max_size=3)
_CLOCK = st.one_of(st.sampled_from(["09:30", "23:59", "00:00", "9:30", "24:00", "12:60"]), _SAFE_TEXT)
_DAY = st.one_of(
    st.sampled_from(["mon", "sun", "today", "tomorrow", "2026-11-08", "2026-13-45", "monday", ""]),
    _SAFE_TEXT,
)
_HOURS_CLAIM = st.fixed_dictionaries(
    {"day": _DAY},
    optional={
        "open": _CLOCK,
        "close": _CLOCK,
        "state": st.one_of(st.sampled_from(["OPEN", "CLOSED"]), _SAFE_TEXT),
    },
)
_FACT_CLAIMS = st.lists(
    st.one_of(
        st.sampled_from(["FACT.address", "SESSION.order_id", "TOOL.check_slots.date", "BAD", "FACT."]),
        _SAFE_TEXT,
    ),
    min_size=0,
    max_size=3,
)
_STATUS = st.one_of(st.sampled_from(["VERIFIED", "ESCALATE"]), _SAFE_TEXT, st.booleans(), st.integers())
_DISCOUNT_CLAIM = st.fixed_dictionaries(
    {"quoted_pct": st.one_of(st.integers(min_value=-1, max_value=120), st.booleans(), _SAFE_TEXT)},
    optional={"item_id": _ITEM_ID, "extra": st.integers()},
)
_HEADER_OBJECTS = st.fixed_dictionaries(
    {"status": _STATUS},
    optional={
        "item_price_claims": st.one_of(st.lists(_ITEM_CLAIM, min_size=0, max_size=3), _SAFE_TEXT),
        "duration_claims": st.lists(_DURATION_CLAIM, min_size=0, max_size=2),
        "policy_claims": st.one_of(_POLICY_CLAIMS, st.just("x")),
        "hours_claims": st.lists(_HOURS_CLAIM, min_size=0, max_size=2),
        "fact_claims": _FACT_CLAIMS,
        "discount_claims": st.lists(_DISCOUNT_CLAIM, min_size=0, max_size=2),
        "escalation": st.one_of(st.booleans(), st.integers(0, 1)),
        "unknown": st.integers(),
    },
)


@settings(max_examples=2000, deadline=None)
@given(_HEADER_OBJECTS)
def test_hand_written_validator_matches_the_contract(obj: dict[str, Any]) -> None:
    line = json.dumps(obj, separators=(",", ":")) + "\n"
    assume(len(line.encode("utf-8")) <= MAX_HEADER_BYTES)
    contract_valid = _HEADER_VALIDATOR.is_valid(obj)
    parsed = _parse_header(line)
    validator_valid = not isinstance(parsed, str)
    assert validator_valid is contract_valid, (
        obj,
        parsed,
        sorted(_HEADER_VALIDATOR.iter_errors(obj), key=str)[:1],
    )


def test_header_field_set_matches_the_contract() -> None:
    assert frozenset(_HEADER_SCHEMA["properties"]) == _HEADER_KEYS
    assert _HEADER_SCHEMA["required"] == ["status"]


def test_doc03_example_header_is_valid_under_contract() -> None:
    example = '{"status":"VERIFIED","item_price_claims":[{"item_id":"SRV_001","quoted_inr":[500,300]}],"policy_claims":{"parking_available":true},"escalation":false}'
    assert _HEADER_VALIDATOR.is_valid(json.loads(example))
    assert not isinstance(_parse_header(example + "\n"), str)


# ---------------------------------------------------------------------------
# Compiled maps loader
# ---------------------------------------------------------------------------


def test_fixture_maps_are_valid_under_the_contract() -> None:
    errors = sorted(_MAPS_VALIDATOR.iter_errors(CLINIC_MAPS), key=str)
    assert not errors, errors


@pytest.mark.parametrize(
    "mutator",
    [
        lambda m: m.pop("item_lexicon"),
        lambda m: m.update(extra_field=1),
        lambda m: m.update(fact_graph_id="not-a-uuid"),
        lambda m: m.update(version_number=0),
        lambda m: m.pop("bargaining_policy"),
        lambda m: m.update(bargaining_policy="NEVER_DISCOUNT"),
        lambda m: m["entity_price_map"].update(
            bad_id={"price_type": "FIXED", "exact": 1, "negotiable": False}
        ),
        lambda m: m["entity_price_map"]["SRV_001"].update(price_type="MAYBE"),
        lambda m: m["entity_price_map"]["SRV_001"].update(exact=-1),
        lambda m: m["entity_price_map"]["SRV_001"].update(exact=500.5),
        lambda m: m["policy_claim_map"].update({"Bad Key": True}),
        lambda m: m["hours_map"].update(timezone="UTC"),
        lambda m: m["hours_map"]["weekly"].pop("sun"),
        lambda m: m["hours_map"]["weekly"].update(mon=[["09:30"]]),
        lambda m: m["hours_map"]["overrides"].update({"2026-13-99x": []}),
        lambda m: m["fact_map"].update({"BAD": {"fact_type": "TEXT", "value": "x"}}),
        lambda m: m["fact_map"].update({"FACT.x": {"fact_type": "NOPE", "value": "x"}}),
        lambda m: m["item_lexicon"].update(SRV_404=["ghost"]),
        lambda m: m["item_lexicon"].update(SRV_001=[]),
        lambda m: m["entity_price_map"]["SRV_001"].pop("exact"),
    ],
)
def test_invalid_maps_are_rejected_at_load(mutator: Any) -> None:
    data = copy.deepcopy(CLINIC_MAPS)
    mutator(data)
    with pytest.raises(CompiledMapsError):
        CompiledMaps.from_dict(data)


def test_maps_load_is_deterministic_and_independent() -> None:
    one = make_maps()
    two = make_maps({"entity_price_map": {"SRV_001": {"exact": 700}}})
    assert one.prices_of("SRV_001") == frozenset({500, 300})
    assert two.prices_of("SRV_001") == frozenset({700, 300})


def test_session_facts_accept_tool_results_mid_call() -> None:
    session = SessionFacts(caller_e164="+919848012345")
    session.add("TOOL.slots.next_slot", {"fact_type": "CLOCK_TIME", "value": "18:15"})
    with pytest.raises(CompiledMapsError):
        session.add("FACT.not_allowed_here", {"fact_type": "TEXT", "value": "x"})
    with pytest.raises(CompiledMapsError):
        session.add("TOOL.slots.bad_time", {"fact_type": "CLOCK_TIME", "value": "25:00"})


def test_verify_never_touches_the_network_or_disk(
    monkeypatch: pytest.MonkeyPatch, maps: CompiledMaps, session: SessionFacts
) -> None:
    """Rejection trigger: the verifier must not need a network call in the speech path."""
    import builtins
    import socket

    def guarded(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("no I/O is allowed during verify()")

    monkeypatch.setattr(socket, "socket", guarded)
    monkeypatch.setattr(socket, "create_connection", guarded)
    monkeypatch.setattr(builtins, "open", guarded)
    line = header(item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500]}])
    assert verify(line, "Consultation ₹500 sir.", maps, session, context()).passed
