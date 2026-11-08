"""The generated Pydantic models agree with the authoritative JSON Schema validator.

Every case in this file is run through both. The JSON Schema files are the source of
truth, so a case on which the two validators disagree is a failure in the generator.
"""

from __future__ import annotations

import copy
import importlib
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from schema_tools.documents import JSON_SCHEMA_DIALECT, validator_for_schema

TENANT_ID = "11111111-1111-4111-8111-111111111111"
CALL_ID = "22222222-2222-4222-8222-222222222222"
OTHER_ID = "33333333-3333-4333-8333-333333333333"
MASKED_NUMBER = "+91 XXXXX XXX23"
OWNER_NUMBER = "+919000000001"
CALLER_NUMBER = "+919000000002"

HEADER: dict[str, Any] = {
    "status": "VERIFIED",
    "item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500, 300]}],
    "policy_claims": {"parking_available": True},
    "escalation": False,
}

RESERVE_RESULT: dict[str, Any] = {"code": "PULSE_RESERVED_OK", "balance_paise": 1200, "reserved_pulses": 1}

SETTLEMENT: dict[str, Any] = {
    "event_id": OTHER_ID,
    "tenant_id": TENANT_ID,
    "call_id": CALL_ID,
    "billing_mode": "PREPAID_WALLET",
    "pulse_cost_paise": 300,
    "reserved_pulses": 2,
    "billed_pulses": 2,
    "charged_paise": 600,
    "refund_paise": 0,
    "answered_seconds": 48,
    "ended_at": "2026-11-08T10:00:00+05:30",
    "settled_by": "WORKER",
}

SESSION: dict[str, Any] = {
    "call_id": CALL_ID,
    "tenant_id": TENANT_ID,
    "direction": "INBOUND",
    "trai_route": "INBOUND_DIVERSION",
    "from_e164": None,
    "to_e164": OWNER_NUMBER,
    "routing": {
        "source": "DIVERSION",
        "diverted_from_e164": OWNER_NUMBER,
        "diversion_reason": None,
        "trusted_source": True,
    },
    "trunk": {"provider": "PLIVO"},
    "fact_graph_id": OTHER_ID,
    "voice_model_id": "vm_test",
    "prosody": {
        "speed": 1.0,
        "warmth_pitch": 50,
        "code_switch_ratio": 40,
        "backchannel_enabled": True,
        "breathing_pauses": False,
    },
    "billing": {"mode": "PREPAID_WALLET", "pulse_cost_paise": 300, "credit_limit_paise": 0},
    "fallback_human_e164": OWNER_NUMBER,
}

TOOL: dict[str, Any] = {
    "tool_name": "check_slot",
    "description": "Checks a slot.",
    "transport": "HTTP",
    "endpoint_url": "https://tools.example.in/check",
    "parameters_schema": {"type": "object"},
    "response_mapping": {"slot_time": {"path": "$.slot", "fact_type": "CLOCK_TIME"}},
}

MAPS: dict[str, Any] = {
    "fact_graph_id": OTHER_ID,
    "version_number": 1,
    "bargaining_policy": "ZERO_DISCOUNT",
    "entity_price_map": {
        "SRV_001": {"price_type": "FIXED", "exact": 500, "extra": {"ADD_XRAY": 300}, "negotiable": False}
    },
    "policy_claim_map": {"parking_available": True},
    "hours_map": {
        "timezone": "Asia/Kolkata",
        "weekly": {day: [["09:30", "13:30"]] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")},
        "overrides": {"2026-11-08": []},
    },
    "fact_map": {"FACT.address": {"fact_type": "ADDRESS", "value": "Plot 12, Example Layout"}},
    "item_lexicon": {"SRV_001": ["consultation"]},
}

OWNER_CARD: dict[str, Any] = {
    "card_type": "NEEDS_YOU_OWNER",
    "tenant_id": TENANT_ID,
    "escalation_id": OTHER_ID,
    "call_id": CALL_ID,
    "to_e164": OWNER_NUMBER,
    "summary_line": "Caller asked about Sunday timings.",
    "caller_masked": MASKED_NUMBER,
    "caller_language": "te-IN",
    "quick_replies": [{"id": "approve", "title": "Approve"}],
    "detail_url": "https://app.arohha.ai/needs-you/1",
}

TURN: dict[str, Any] = {
    "call_id": CALL_ID,
    "tenant_id": TENANT_ID,
    "turn_index": 0,
    "latency": {
        "telco_in_ms": 12.5,
        "vad_ms": 0,
        "asr_final_ms": None,
        "llm_ttft_ms": None,
        "header_ms": None,
        "first_clause_ms": None,
        "verify_ms": 0.4,
        "normalize_ms": None,
        "tts_ttfb_ms": None,
        "telco_out_ms": None,
        "total_ms": None,
    },
    "verifier_outcome": "PASSED",
}

WEBHOOK_DATA: dict[str, Any] = {
    "call_id": "call_" + "a" * 32,
    "direction": "OUTBOUND",
    "to_number": CALLER_NUMBER,
    "from_number": OWNER_NUMBER,
    "status": "COMPLETED_RESOLVED",
    "duration_seconds": 48,
    "billed_pulses": 2,
    "charged_amount_paise": 600,
    "detected_languages": ["te-IN"],
    "latency_metrics_ms": {"p50_turn_latency": None, "p95_turn_latency": None},
    "zero_guess_audit": {"hallucination_intercepts": 0, "needs_you_triggered": False},
    "recording_url_signed": None,
    "transcript": [],
}


def mutated(document: dict[str, Any], **changes: Any) -> dict[str, Any]:
    copied = copy.deepcopy(document)
    for key, value in changes.items():
        copied[key] = value
    return copied


def without(document: dict[str, Any], key: str) -> dict[str, Any]:
    copied = copy.deepcopy(document)
    del copied[key]
    return copied


def schema_for(file_name: str, def_name: str | None) -> dict[str, Any]:
    fragment = f"#/$defs/{def_name}" if def_name else ""
    return {
        "$schema": JSON_SCHEMA_DIALECT,
        "$id": "https://arohha.ai/schemas/test-harness-wrapper.json",
        "$ref": f"{file_name}{fragment}",
    }


# (case id, contract file, $defs entry or None for the root, generated class, instance, valid?)
Case = tuple[str, str, str | None, str, dict[str, Any], bool]

CASES: list[Case] = [
    ("header valid", "control-header.v2.json", None, "control_header_v2.ControlHeaderV2", HEADER, True),
    (
        "header minimal",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        {"status": "ESCALATE"},
        True,
    ),
    (
        "header bool from string",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, escalation="no"),
        False,
    ),
    (
        "header status enum",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, status="MAYBE"),
        False,
    ),
    (
        "header unknown field",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, note="x"),
        False,
    ),
    (
        "header explicit null",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, escalation=None),
        False,
    ),
    (
        "header empty claims",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[]),
        False,
    ),
    (
        "header five quotes",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [1, 2, 3, 4, 5]}]),
        False,
    ),
    (
        "header float quote",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [500.5]}]),
        False,
    ),
    (
        "header string quote",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "SRV_001", "quoted_inr": ["500"]}]),
        False,
    ),
    (
        "header negative quote",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "SRV_001", "quoted_inr": [-1]}]),
        False,
    ),
    (
        "header fact key as item id",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "TOOL.check_slot.fee_inr", "quoted_inr": [100]}]),
        True,
    ),
    (
        "header bad item id",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, item_price_claims=[{"item_id": "srv", "quoted_inr": [100]}]),
        False,
    ),
    (
        "header policy string",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, policy_claims={"parking_available": "yes"}),
        False,
    ),
    (
        "header policy escalate",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, policy_claims={"parking_available": "UNSPECIFIED_ESCALATE"}),
        True,
    ),
    (
        "header bad policy key",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, policy_claims={"Parking": True}),
        False,
    ),
    (
        "header hours claim",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, hours_claims=[{"day": "mon", "open": "09:30", "close": "13:30"}]),
        True,
    ),
    (
        "header hours bad day",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, hours_claims=[{"day": "funday"}]),
        False,
    ),
    (
        "header hours bad time",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, hours_claims=[{"day": "mon", "open": "25:00"}]),
        False,
    ),
    (
        "header duplicate fact claim",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, fact_claims=["FACT.address", "FACT.address"]),
        False,
    ),
    (
        "header discount claim for an item",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"item_id": "SRV_001", "quoted_pct": 10}]),
        True,
    ),
    (
        "header discount claim without an item",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": 100}]),
        True,
    ),
    (
        "header discount zero percent",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": 0}]),
        False,
    ),
    (
        "header discount over one hundred percent",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": 101}]),
        False,
    ),
    (
        "header discount fractional percent",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": 10.5}]),
        False,
    ),
    (
        "header discount percent as text",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": "10"}]),
        False,
    ),
    (
        "header discount missing percent",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"item_id": "SRV_001"}]),
        False,
    ),
    (
        "header discount bad item id",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"item_id": "srv", "quoted_pct": 10}]),
        False,
    ),
    (
        "header discount null item id",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"item_id": None, "quoted_pct": 10}]),
        False,
    ),
    (
        "header discount unknown field",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[{"quoted_pct": 10, "reason": "loyal customer"}]),
        False,
    ),
    (
        "header discount empty list",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=[]),
        False,
    ),
    (
        "header discount explicit null",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        mutated(HEADER, discount_claims=None),
        False,
    ),
    (
        "header missing status",
        "control-header.v2.json",
        None,
        "control_header_v2.ControlHeaderV2",
        without(HEADER, "status"),
        False,
    ),
    ("reserve valid", "billing.v1.json", "ReserveResult", "billing_v1.ReserveResult", RESERVE_RESULT, True),
    (
        "reserve negative balance allowed",
        "billing.v1.json",
        "ReserveResult",
        "billing_v1.ReserveResult",
        mutated(RESERVE_RESULT, balance_paise=-300),
        True,
    ),
    (
        "reserve float paise",
        "billing.v1.json",
        "ReserveResult",
        "billing_v1.ReserveResult",
        mutated(RESERVE_RESULT, balance_paise=299.5),
        False,
    ),
    (
        "reserve string paise",
        "billing.v1.json",
        "ReserveResult",
        "billing_v1.ReserveResult",
        mutated(RESERVE_RESULT, balance_paise="300"),
        False,
    ),
    (
        "reserve bad code",
        "billing.v1.json",
        "ReserveResult",
        "billing_v1.ReserveResult",
        mutated(RESERVE_RESULT, code="OK"),
        False,
    ),
    (
        "reserve bool pulses",
        "billing.v1.json",
        "ReserveResult",
        "billing_v1.ReserveResult",
        mutated(RESERVE_RESULT, reserved_pulses=True),
        False,
    ),
    ("settlement valid", "billing.v1.json", "CallSettlement", "billing_v1.CallSettlement", SETTLEMENT, True),
    (
        "settlement bad uuid",
        "billing.v1.json",
        "CallSettlement",
        "billing_v1.CallSettlement",
        mutated(SETTLEMENT, call_id="not-a-uuid"),
        False,
    ),
    (
        "settlement negative paise",
        "billing.v1.json",
        "CallSettlement",
        "billing_v1.CallSettlement",
        mutated(SETTLEMENT, charged_paise=-1),
        False,
    ),
    (
        "settlement naive datetime",
        "billing.v1.json",
        "CallSettlement",
        "billing_v1.CallSettlement",
        mutated(SETTLEMENT, ended_at="2026-11-08T10:00:00"),
        False,
    ),
    (
        "settlement bad actor",
        "billing.v1.json",
        "CallSettlement",
        "billing_v1.CallSettlement",
        mutated(SETTLEMENT, settled_by="ME"),
        False,
    ),
    (
        "session valid",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        SESSION,
        True,
    ),
    (
        "session bad e164",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, to_e164="9000000001"),
        False,
    ),
    (
        "session speed too high",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, prosody={**SESSION["prosody"], "speed": 1.5}),
        False,
    ),
    (
        "session bad reason",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, routing={**SESSION["routing"], "diversion_reason": "because"}),
        False,
    ),
    (
        "session unknown field",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, extra=True),
        False,
    ),
    (
        "session codec enum",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, negotiated_codec="PCMA"),
        True,
    ),
    (
        "session bad codec",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, negotiated_codec="SPEEX"),
        False,
    ),
    (
        "session free-form facts",
        "sip-session-context.v1.json",
        None,
        "sip_session_context_v1.SipSessionContextV1",
        mutated(SESSION, dynamic_session_facts={"order_id": "A1", "n": 3}),
        True,
    ),
    ("tool valid", "tools.v1.json", "ToolRegistration", "tools_v1.ToolRegistration", TOOL, True),
    (
        "tool plain http refused",
        "tools.v1.json",
        "ToolRegistration",
        "tools_v1.ToolRegistration",
        mutated(TOOL, endpoint_url="http://tools.example.in/check"),
        False,
    ),
    (
        "tool timeout too high",
        "tools.v1.json",
        "ToolRegistration",
        "tools_v1.ToolRegistration",
        mutated(TOOL, timeout_ms=5000),
        False,
    ),
    (
        "tool timeout allowed",
        "tools.v1.json",
        "ToolRegistration",
        "tools_v1.ToolRegistration",
        mutated(TOOL, timeout_ms=800),
        True,
    ),
    (
        "tool empty mapping",
        "tools.v1.json",
        "ToolRegistration",
        "tools_v1.ToolRegistration",
        mutated(TOOL, response_mapping={}),
        False,
    ),
    (
        "tool bad transport",
        "tools.v1.json",
        "ToolRegistration",
        "tools_v1.ToolRegistration",
        mutated(TOOL, transport="SOAP"),
        False,
    ),
    ("maps valid", "compiled-maps.v2.json", None, "compiled_maps_v2.CompiledMapsV2", MAPS, True),
    (
        "maps allow up to a percent",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, bargaining_policy="ALLOW_UP_TO_X_PCT"),
        True,
    ),
    (
        "maps missing bargaining policy",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        without(MAPS, "bargaining_policy"),
        False,
    ),
    (
        "maps uncorrected bargaining policy",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, bargaining_policy="NEVER_DISCOUNT"),
        False,
    ),
    (
        "maps null bargaining policy",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, bargaining_policy=None),
        False,
    ),
    (
        "maps window not a pair",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, hours_map={**MAPS["hours_map"], "overrides": {"2026-11-08": [["09:00"]]}}),
        False,
    ),
    (
        "maps fact bad key",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, fact_map={"address": {"fact_type": "ADDRESS", "value": "x"}}),
        False,
    ),
    (
        "maps fact int value",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, fact_map={"FACT.count": {"fact_type": "COUNT", "value": 3}}),
        True,
    ),
    (
        "maps fact list value",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, fact_map={"FACT.slots": {"fact_type": "TEXT", "value": ["a", 1]}}),
        True,
    ),
    (
        "maps fact bool value",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, fact_map={"FACT.flag": {"fact_type": "TEXT", "value": True}}),
        False,
    ),
    (
        "maps empty lexicon entry",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, item_lexicon={"SRV_001": []}),
        False,
    ),
    (
        "maps version zero",
        "compiled-maps.v2.json",
        None,
        "compiled_maps_v2.CompiledMapsV2",
        mutated(MAPS, version_number=0),
        False,
    ),
    (
        "owner card valid",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        OWNER_CARD,
        True,
    ),
    (
        "owner card full number refused",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        mutated(OWNER_CARD, caller_masked=CALLER_NUMBER),
        False,
    ),
    (
        "owner card newline in summary",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        mutated(OWNER_CARD, summary_line="one\ntwo"),
        False,
    ),
    (
        "owner card too many replies",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        mutated(OWNER_CARD, quick_replies=[{"id": str(i), "title": "t"} for i in range(4)]),
        False,
    ),
    (
        "owner card wrong type tag",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        mutated(OWNER_CARD, card_type="POST_CALL_SUMMARY"),
        False,
    ),
    (
        "owner card bad url",
        "whatsapp-cards.v1.json",
        "NeedsYouOwnerCard",
        "whatsapp_cards_v1.NeedsYouOwnerCard",
        mutated(OWNER_CARD, detail_url="not a url"),
        False,
    ),
    ("turn valid", "call-events.v1.json", "TurnCompleted", "call_events_v1.TurnCompleted", TURN, True),
    (
        "turn negative latency",
        "call-events.v1.json",
        "TurnCompleted",
        "call_events_v1.TurnCompleted",
        mutated(TURN, latency={**TURN["latency"], "verify_ms": -1}),
        False,
    ),
    (
        "turn latency missing",
        "call-events.v1.json",
        "TurnCompleted",
        "call_events_v1.TurnCompleted",
        without(TURN, "latency"),
        False,
    ),
    (
        "turn bad outcome",
        "call-events.v1.json",
        "TurnCompleted",
        "call_events_v1.TurnCompleted",
        mutated(TURN, verifier_outcome="NOPE"),
        False,
    ),
    (
        "webhook data valid",
        "webhooks.v1.json",
        "CallCompletedData",
        "webhooks_v1.CallCompletedData",
        WEBHOOK_DATA,
        True,
    ),
    (
        "webhook bad call id",
        "webhooks.v1.json",
        "CallCompletedData",
        "webhooks_v1.CallCompletedData",
        mutated(WEBHOOK_DATA, call_id="call_123"),
        False,
    ),
    (
        "webhook float paise",
        "webhooks.v1.json",
        "CallCompletedData",
        "webhooks_v1.CallCompletedData",
        mutated(WEBHOOK_DATA, charged_amount_paise=599.5),
        False,
    ),
    (
        "webhook bad language",
        "webhooks.v1.json",
        "CallCompletedData",
        "webhooks_v1.CallCompletedData",
        mutated(WEBHOOK_DATA, detected_languages=["ta-IN"]),
        False,
    ),
]


def generated_class(dotted: str) -> type[BaseModel]:
    module_name, class_name = dotted.split(".")
    module = importlib.import_module(f"arohha_contracts.generated.{module_name}")
    model: type[BaseModel] = getattr(module, class_name)
    assert issubclass(model, BaseModel)
    return model


def json_schema_accepts(file_name: str, def_name: str | None, instance: Any) -> bool:
    return validator_for_schema(schema_for(file_name, def_name)).is_valid(instance)


def pydantic_accepts(dotted: str, instance: Any) -> bool:
    try:
        generated_class(dotted).model_validate(instance)
    except ValidationError:
        return False
    return True


@pytest.mark.parametrize("case", CASES, ids=[case[0] for case in CASES])
def test_both_validators_agree(case: Case) -> None:
    _, file_name, def_name, dotted, instance, expected = case
    assert json_schema_accepts(file_name, def_name, instance) is expected, "JSON Schema verdict"
    assert pydantic_accepts(dotted, instance) is expected, "generated model verdict"


@pytest.mark.parametrize("case", [c for c in CASES if c[5]], ids=[c[0] for c in CASES if c[5]])
def test_valid_documents_round_trip_unchanged(case: Case) -> None:
    _, _, _, dotted, instance, _ = case
    model = generated_class(dotted).model_validate(instance)
    assert model.model_dump(mode="json", by_alias=True, exclude_unset=True) == instance


def fact_graph_model() -> type[BaseModel]:
    return generated_class("fact_graph_v2.FactGraphV2")


def test_fact_graph_fixture_is_accepted_and_keeps_its_values(corrected_fact_graph: dict[str, Any]) -> None:
    model = fact_graph_model().model_validate(corrected_fact_graph)
    assert model.model_dump(mode="json", by_alias=True, exclude_unset=True) == corrected_fact_graph


CATALOG_INDEX = {"fixed": 0, "range": 1}


@pytest.mark.parametrize(
    ("name", "kind", "changes", "expected"),
    [
        ("fixed needs exact price", "fixed", {"exact_price_inr": None}, False),
        ("fixed forbids min price", "fixed", {"min_price_inr": 100}, False),
        ("fixed forbids max price", "fixed", {"max_price_inr": 100}, False),
        ("range needs min price", "range", {"min_price_inr": None}, False),
        ("range needs max price", "range", {"max_price_inr": None}, False),
        ("range forbids exact price", "range", {"exact_price_inr": 100}, False),
        ("fixed unchanged", "fixed", {}, True),
        ("range unchanged", "range", {}, True),
    ],
)
def test_catalog_price_shape_rules_agree(
    corrected_fact_graph: dict[str, Any], name: str, kind: str, changes: dict[str, Any], expected: bool
) -> None:
    item = corrected_fact_graph["catalog_and_pricing"][CATALOG_INDEX[kind]]
    for key, value in changes.items():
        if value is None:
            item.pop(key, None)
        else:
            item[key] = value
    assert json_schema_accepts("fact-graph.v2.json", None, corrected_fact_graph) is expected, name
    assert pydantic_accepts("fact_graph_v2.FactGraphV2", corrected_fact_graph) is expected, name


@pytest.mark.parametrize(
    ("name", "changes", "expected"),
    [
        ("details key may hold text", {"parking_details": "Two cars"}, True),
        ("details key must not hold a number", {"parking_details": 5}, False),
        ("policy key must not hold free text", {"parking_available": "yes"}, False),
        ("policy key may hold true", {"parking_available": True}, True),
        ("policy key may escalate", {"parking_available": "UNSPECIFIED_ESCALATE"}, True),
        ("discount limit must be an integer", {"max_discount_pct": "0"}, False),
        ("discount limit above 100", {"max_discount_pct": 101}, False),
    ],
)
def test_policy_claim_rules_agree(
    corrected_fact_graph: dict[str, Any], name: str, changes: dict[str, Any], expected: bool
) -> None:
    corrected_fact_graph["verified_policy_claims"].update(changes)
    assert json_schema_accepts("fact-graph.v2.json", None, corrected_fact_graph) is expected, name
    assert pydantic_accepts("fact_graph_v2.FactGraphV2", corrected_fact_graph) is expected, name


def test_quoted_prices_are_plain_integers() -> None:
    """The verifier compares quoted prices directly against the price map."""
    claim = generated_class("control_header_v2.ItemPriceClaim").model_validate(
        {"item_id": "SRV_001", "quoted_inr": [500, 300]}
    )
    quoted = claim.quoted_inr  # type: ignore[attr-defined]
    assert 500 in quoted
    assert all(type(price) is int for price in quoted)


def test_item_id_is_a_plain_string() -> None:
    claim = generated_class("control_header_v2.ItemPriceClaim").model_validate(
        {"item_id": "SRV_001", "quoted_inr": [500]}
    )
    assert type(claim.item_id) is str  # type: ignore[attr-defined]


def test_paise_are_plain_integers() -> None:
    result = generated_class("billing_v1.ReserveResult").model_validate(RESERVE_RESULT)
    assert type(result.balance_paise) is int  # type: ignore[attr-defined]


def test_type_aliases_are_usable_directly() -> None:
    from arohha_contracts.generated import common_v1

    adapter: TypeAdapter[Any] = TypeAdapter(common_v1.E164)
    assert adapter.validate_python(OWNER_NUMBER) == OWNER_NUMBER
    with pytest.raises(ValidationError):
        adapter.validate_python("12345")
