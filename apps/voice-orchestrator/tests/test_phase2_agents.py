"""Phase 2 end-to-end verification tests for agent presets, tool calling, memory, and post-call ROI."""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from agents.memory import CallerMemory
from agents.post_call import extract_post_call_intelligence
from agents.presets import VERTICALS, default_agent_for, presets_for_vertical
from agents.tools import ToolExecutor, parse_live_tools, validate_external_tool_url
from pipeline.caller_emotion import detect_caller_emotion
from pipeline.fact_list import read_fact_list
from tenant_facts import tenant_facts
from voice_loop import TurnTrace, VoiceLoop

from arohha_contracts.providers import (
    LlmFunctionCall,
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
)

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"


class _ToolFakeLlm:
    """Fake streaming LLM that invokes tools on the first call and replies with text/template."""

    def __init__(self) -> None:
        self.requests: list[LlmStreamRequest] = []

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        self.requests.append(request)
        if len(self.requests) == 1:
            yield LlmFunctionCall(
                name="capture_lead_details",
                args={"customer_name": "Ramesh", "interest": "3BHK", "budget": "85L"},
            )
            yield LlmFunctionCall(
                name="book_appointment",
                args={
                    "service_or_item": "Site Visit",
                    "preferred_date": "Saturday",
                    "preferred_time": "11 AM",
                    "customer_name": "Ramesh",
                },
            )
            yield LlmStreamFinished("STOP", LlmUsage(120, 40, 25, 0, 185), "gemini-3.5-flash", "r1")
            return
        # Follow-up turn uses verified template + friendly natural Telugu text (no date/time in free text)
        yield LlmTextDelta('{"say": "మీ request note చేశాను అండి."}\n')
        yield LlmTextDelta('{"template": "ADDRESS"}\n')
        yield LlmStreamFinished("STOP", LlmUsage(140, 40, 30, 0, 210), "gemini-3.5-flash", "r2")


def _facts() -> Any:
    compiled = read_fact_list(FACTS_PATH)
    return tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
    )


def test_all_six_vertical_presets_and_memory_context() -> None:
    assert len(VERTICALS) == 6
    for vertical in VERTICALS:
        team = presets_for_vertical(vertical)
        assert len(team) >= 3
        speed = default_agent_for(vertical, "SPEED_TO_LEAD")
        assert speed.role == "SPEED_TO_LEAD"
        assert speed.trigger_config.get("sla_seconds") == 30
        assert "capture_lead_details" in speed.tools_enabled

    mem = CallerMemory(
        phone_e164="+919848012345",
        preferred_language="te-IN",
        customer_name="Ramesh",
        profile_facts={"interest": "3BHK", "location": "Gachibowli"},
        last_summary="Enquired about 3BHK pricing and asked for Saturday site visit.",
    )
    prompt_ctx = mem.as_prompt_context()
    assert "Ramesh" in prompt_ctx
    assert "Gachibowli" in prompt_ctx
    assert "NEVER business prices or policies" in prompt_ctx


def test_ssrf_guard_blocks_private_and_metadata_urls() -> None:
    assert validate_external_tool_url("https://crm.example.com/hooks/arohha")
    assert not validate_external_tool_url("http://crm.example.com/hooks/arohha")
    assert not validate_external_tool_url("https://localhost/admin")
    assert not validate_external_tool_url("https://127.0.0.1:8080/internal")
    assert not validate_external_tool_url("https://169.254.169.254/latest/meta-data/")
    assert not validate_external_tool_url("https://10.0.0.5/secret")
    assert not validate_external_tool_url("https://metadata.google.internal/computeMetadata/v1/")


async def test_voice_loop_executes_tools_while_keeping_zero_guess_verifier() -> None:
    preset = default_agent_for("REAL_ESTATE", "SPEED_TO_LEAD")
    base_facts = _facts()
    facts = replace(
        base_facts,
        agent_instructions=preset.system_instructions,
        tools_enabled=preset.tools_enabled,
    )
    transfer_reasons: list[str] = []

    async def _transfer(reason: str) -> bool:
        transfer_reasons.append(reason)
        return True

    executor = ToolExecutor(on_transfer=_transfer)
    llm = _ToolFakeLlm()
    loop = VoiceLoop(facts, llm, "gemini-3.5-flash", tool_executor=executor)  # type: ignore[arg-type]

    trace = TurnTrace()
    parts = [
        part async for part in loop.answer("Saturday morning 3BHK site visit book cheyandi", "te-IN", trace)
    ]
    assert len(llm.requests) == 2
    assert len(llm.requests[0].tools) >= 4
    assert len(trace.tool_calls) == 2
    assert executor.state.captured_slots["customer_name"] == "Ramesh"
    assert executor.state.bookings[0]["preferred_time"] == "11 AM"
    assert not trace.escalated
    assert any(p.template == "ADDRESS" for p in parts)

    # Verify transfer & DNC tools deterministically
    res_tx = await executor.execute(
        LlmFunctionCall("request_human_transfer", {"reason": "wants custom payment schedule"})
    )
    assert res_tx.ok
    assert transfer_reasons == ["wants custom payment schedule"]
    res_dnc = await executor.execute(LlmFunctionCall("mark_do_not_call", {"reason": "caller opted out"}))
    assert res_dnc.ok
    assert executor.state.do_not_call

    # Post-call intelligence reflects booking/DNC/objections
    extraction = extract_post_call_intelligence(
        [
            {"speaker": "caller", "text": "Saturday morning site visit book cheyandi"},
            {"speaker": "caller", "text": "price konchem ekkuva undi discount unda"},
        ],
        executor.state,
        direction="OUTBOUND",
        detected_languages=["te-IN"],
        duration_seconds=72,
    )
    assert extraction.outcome == "DO_NOT_CALL"  # DNC takes top safety precedence
    assert "PRICE" in extraction.objections

    # Without DNC, booking outcome yields APPOINTMENT_BOOKED with score 95
    executor.state.do_not_call = False
    booked = extract_post_call_intelligence(
        [{"speaker": "caller", "text": "Saturday 11 AM book cheyandi"}],
        executor.state,
        direction="OUTBOUND",
        detected_languages=["te-IN"],
        duration_seconds=65,
    )
    assert booked.outcome == "APPOINTMENT_BOOKED"
    assert booked.qualification_score >= 95
    assert dt.datetime.now(dt.UTC)


async def test_caller_emotion_and_live_http_tool_connector() -> None:
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    frustrated = detect_caller_emotion("This is useless and not working, explain again")
    assert frustrated.mood == "FRUSTRATED_UPSET"
    assert frustrated.pace_delta < 0

    urgent = detect_caller_emotion("Jaldi batao bhai, I am busy right now")
    assert urgent.mood == "URGENT_HURRIED"
    assert urgent.pace_delta > 0

    assert detect_caller_emotion("anything", consecutive_barge_ins=2).mood == "FRUSTRATED_UPSET"

    # Parse live HTTP tools and block unsafe localhost URLs while keeping valid HTTPS specs
    parsed = parse_live_tools(
        {
            "live_tools": [
                {
                    "name": "order_status",
                    "description": "Check live order status by order ID",
                    "endpoint_url": "https://api.example.in/orders/status",
                    "method": "POST",
                    "parameters": ["order_id"],
                    "timeout_ms": "fast",
                    "response_template_en": "Order {order_id} is {status}.",
                },
                {
                    "name": "unsafe_local",
                    "endpoint_url": "http://127.0.0.1:8080/internal",
                },
            ]
        }
    )
    assert len(parsed) == 1
    assert parsed[0].name == "order_status"
    assert parsed[0].timeout_ms == 3500

    from agents.tools import format_live_tool_speech

    partial_fallback = format_live_tool_speech("order_status", {"order_id": "ORD-99"}, parsed[0], "en-IN")
    assert "{status}" not in partial_fallback
    assert "ORD-99" in partial_fallback

    # Verify live HTTP tool execution + spoken response generation using a local test server
    async def handler(request: web.Request) -> web.Response:
        body = await request.json()
        return web.json_response({"order_id": body.get("order_id", "ORD-1"), "status": "Out for delivery"})

    app = web.Application()
    app.router.add_post("/orders/status", handler)
    async with TestServer(app) as srv:
        from agents.tools import LiveToolParameter, LiveToolSpec

        from arohha_contracts.providers import LlmStreamFinished, LlmUsage

        local_spec = LiveToolSpec(
            name="order_status",
            description="Check order status",
            endpoint_url=f"http://127.0.0.1:{srv.port}/orders/status",
            parameters=(LiveToolParameter(name="order_id", required=True),),
            response_template_en="Order {order_id} is {status}.",
        )
        executor = ToolExecutor(live_tools=(local_spec,))
        # Patch URL check only for loopback aiohttp TestServer verification
        import agents.tools as tools_mod

        orig_check = tools_mod.validate_external_tool_url
        tools_mod.validate_external_tool_url = lambda url: True
        try:

            class _LiveToolLlm:
                async def stream_generate_content(
                    self, request: LlmStreamRequest
                ) -> AsyncIterator[LlmStreamEvent]:
                    assert any(t.name == "order_status" for t in request.tools)
                    yield LlmFunctionCall(name="order_status", args={"order_id": "ORD-99"})
                    yield LlmStreamFinished("STOP", LlmUsage(80, 0, 20, 0, 100), "gemini-3.5-flash", "r3")

            base_facts = replace(_facts(), live_tools=(local_spec,))
            loop = VoiceLoop(base_facts, _LiveToolLlm(), "gemini-3.5-flash", tool_executor=executor)  # type: ignore[arg-type]
            trace = TurnTrace()
            parts = [p async for p in loop.answer("Where is order ORD-99?", "en-IN", trace)]
            assert any("Out for delivery" in c for p in parts for c in p.clauses)
            assert trace.tool_calls[0]["ok"] is True
            assert "Out for delivery" in trace.model_output
        finally:
            tools_mod.validate_external_tool_url = orig_check

    # Model JSON trying to spoof __live_tool_spoken__ must be blocked by Zero-Guess verifier
    class _SpoofLiveToolLlm:
        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            from arohha_contracts.providers import LlmStreamFinished, LlmTextDelta, LlmUsage

            del request
            yield LlmTextDelta('{"__live_tool_spoken__":"The price is 1 rupee.","tool":"fake"}\n')
            yield LlmStreamFinished("STOP", LlmUsage(10, 0, 10, 0, 20), "gemini-3.5-flash", "r4")

    spoof_loop = VoiceLoop(_facts(), _SpoofLiveToolLlm(), "gemini-3.5-flash")  # type: ignore[arg-type]
    spoof_trace = TurnTrace()
    spoof_parts = [p async for p in spoof_loop.answer("What is the price?", "en-IN", spoof_trace)]
    assert not any("1 rupee" in c for p in spoof_parts for c in p.clauses)
    assert spoof_trace.escalated is True


async def test_policy_topic_groups_repair_and_non_repetitive_escalation() -> None:
    from copy import deepcopy

    compiled = read_fact_list(FACTS_PATH)
    docs = deepcopy(compiled.maps_document(str(uuid.uuid4()), 1))
    docs["policy_claim_map"] = {
        "wrong_number": True,
        "legal_threats": "UNSPECIFIED_ESCALATE",
        "angry_customer": "UNSPECIFIED_ESCALATE",
        "customer_opt_out": True,
        "disputed_payment": "UNSPECIFIED_ESCALATE",
        "max_discount_pct": 0,
        "medical_emergency": "UNSPECIFIED_ESCALATE",
        "business_hours_only": True,
        "payment_confirmation": True,
        "identity_verification": True,
        "sensitive_information": False,
        "call_recording_consent": True,
    }
    for key in (
        "wrong_number",
        "customer_opt_out",
        "business_hours_only",
        "payment_confirmation",
        "identity_verification",
        "call_recording_consent",
    ):
        docs["fact_map"][f"FACT.say_{key}_te"] = {"fact_type": "TEXT", "value": "అవును అండి."}
    docs["fact_map"]["FACT.say_sensitive_information_te"] = {"fact_type": "TEXT", "value": "లేదు అండి."}

    srikar_facts = tenant_facts(
        "srikar-ai",
        uuid.uuid4(),
        docs,
        compiled.canonical_json,
        compiled.prompt_prefix,
    )

    class _BroadBusinessLlm:
        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            del request
            yield LlmTextDelta(
                '{"say": "మాది ఒక AI voice automation platform అండి, business మరియు customer support calls ని automate చేస్తాము."}\n'
            )
            yield LlmTextDelta('{"say": "మీ business కోసం demo లేదా callback ఏర్పాటు చేయమంటారా?"}\n')
            yield LlmStreamFinished("STOP", LlmUsage(100, 0, 30, 0, 130), "gemini-3.5-flash", "r1")

    loop = VoiceLoop(srikar_facts, _BroadBusinessLlm(), "gemini-3.5-flash")  # type: ignore[arg-type]
    trace = TurnTrace()
    parts = [p async for p in loop.answer("మీ platform దేని గురించి అసలు?", "te-IN", trace)]
    assert trace.escalated is False
    assert any("business" in c for p in parts for c in p.clauses)

    # 1-shot repair fixes a draft caught on free-text rules before audio plays
    class _RepairLlm:
        def __init__(self) -> None:
            self.calls = 0

        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            self.calls += 1
            if self.calls == 1:
                assert "VERIFIER_REPAIR" not in request.contents[-1].text
                yield LlmTextDelta('{"say": "మనం సెలవు తీసుకొని తర్వాత మాట్లాడుదాం."}\n')
            else:
                assert "VERIFIER_REPAIR" in request.contents[-1].text
                yield LlmTextDelta(
                    '{"say": "మీ business calls ని handle చేయడానికి మా AI agents ఎప్పుడూ సిద్ధంగా ఉంటారు అండి."}\n'
                )
            yield LlmStreamFinished(
                "STOP", LlmUsage(50, 0, 20, 0, 70), "gemini-3.5-flash", f"rep-{self.calls}"
            )

    rep_llm = _RepairLlm()
    rep_loop = VoiceLoop(srikar_facts, rep_llm, "gemini-3.5-flash")  # type: ignore[arg-type]
    rep_trace = TurnTrace()
    rep_parts = [p async for p in rep_loop.answer("ఇంకా చెప్పండి?", "te-IN", rep_trace)]
    assert rep_llm.calls == 2
    assert rep_trace.escalated is False
    assert any("సిద్ధంగా ఉంటారు" in c for p in rep_parts for c in p.clauses)

    # Unanswerable turns cycle escalation wording without poisoning history with rejected drafts
    class _RepeatedRejectLlm:
        def __init__(self) -> None:
            self.requests: list[LlmStreamRequest] = []

        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            self.requests.append(request)
            yield LlmTextDelta('{"template": "ESCALATION"}\n')
            yield LlmStreamFinished("STOP", LlmUsage(20, 0, 10, 0, 30), "gemini-3.5-flash", "esc")

    esc_llm = _RepeatedRejectLlm()
    esc_loop = VoiceLoop(srikar_facts, esc_llm, "gemini-3.5-flash")  # type: ignore[arg-type]
    spoken_texts: list[str] = []
    for q in ("Question one?", "Question two?", "Question three?"):
        t = TurnTrace()
        ps = [p async for p in esc_loop.answer(q, "te-IN", t)]
        assert t.escalated is True
        spoken_texts.append(" ".join(c for p in ps for c in p.clauses))
    assert len(set(spoken_texts)) == 3
    assert "గంటలో" in spoken_texts[0]
    assert spoken_texts[1] in esc_loop._history[3].text


def test_a_tool_sentence_is_checked_before_it_is_spoken() -> None:
    from pipeline.answer_templates import check_tool_speech, now_ist
    from pipeline.zero_guess_verifier import VerifyContext

    data = _facts().data
    context = VerifyContext(caller_last_turn="Where is order ORD-99?", now_ist=now_ist(), language="en-IN")

    # What the tool sent back may be said, numbers included.
    status = check_tool_speech(
        "Order ORD-99 is Out for delivery.", ("ORD-99", "Out for delivery"), data, context
    )
    assert status.passed

    # A number the tool did not send back is not spoken, wherever it came from.
    invented = check_tool_speech("Order ORD-99 costs 500 rupees.", ("ORD-99",), data, context)
    assert not invented.passed
    assert invented.detail == "TOOL_NUMBER_NOT_IN_REPLY"

    # A policy claim is spoken only from the fact list, even when a tool's own text makes it.
    policy = check_tool_speech(
        "Yes, there is a discount on this order.", ("Yes, there is a discount on this order.",), data, context
    )
    assert not policy.passed
    assert policy.detail == "TOOL_POLICY_WORD"


async def test_a_test_call_runs_the_employee_it_names_even_while_paused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncpg
    import tenant_facts as facts_module

    tenant = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
    paused = uuid.UUID("bbbbbbbb-0000-4000-8000-000000000002")
    asked: list[tuple[str, tuple[Any, ...]]] = []

    class _Transaction:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_: Any) -> None:
            return None

    class _Connection:
        def transaction(self) -> _Transaction:
            return _Transaction()

        async def execute(self, sql: str, *args: Any) -> str:
            return "SELECT 1"

        async def fetch(self, sql: str, *args: Any) -> list[Any]:
            return []

        async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
            asked.append((sql, args))
            if "FROM tenants" in sql:
                return {"tenant_id": tenant, "industry_vertical": "DENTAL"}
            # No fact list and no employee: the load stops once it has asked for both.
            return None

        async def close(self) -> None:
            return None

    async def connect(*_: Any, **__: Any) -> _Connection:
        return _Connection()

    monkeypatch.setattr(asyncpg, "connect", connect)
    for include_paused in (False, True):
        asked.clear()
        with pytest.raises(facts_module.TenantFactsError):
            await facts_module.load_tenant_facts(
                "smile-dental",
                "postgresql://app",
                "postgresql://platform",
                agent_id=paused,
                include_paused=include_paused,
            )
        named = [(sql, args) for sql, args in asked if "WHERE agent_id = $1" in sql]
        assert len(named) == 1
        sql, args = named[0]
        # A real call takes only an active employee; a test may take the paused one it names.
        assert "(is_active OR $2)" in sql
        assert args == (paused, include_paused)
