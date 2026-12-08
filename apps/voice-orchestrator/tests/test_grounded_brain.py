"""Tests for Phase 1 Conversational Grounded Brain, Fact Guard, Optional Disclosure & LLM Post-Call."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

from agents.post_call import extract_post_call_intelligence_llm
from agents.tools import ToolSessionState
from pipeline.fact_list import read_fact_list
from pipeline.grounded_guard import (
    build_grounded_business_brief,
    check_grounded_clause,
    split_complete_sentences,
)
from tenant_facts import build_playground_facts, tenant_facts
from voice_loop import TurnTrace, VoiceLoop

from arohha_contracts.providers import (
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
)

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"


def _conversational_facts(**overrides: Any) -> Any:
    compiled = read_fact_list(FACTS_PATH)
    base = tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        guardrail_mode="CONVERSATIONAL_GROUNDED",
        agent_role="OUTBOUND_SALES",
    )
    return replace(base, **overrides) if overrides else base


def test_grounded_brief_includes_real_prices_hours_and_offers() -> None:
    facts = _conversational_facts(
        active_offers=(
            {
                "title": "Launch Bonus",
                "details": "Get 20% off onboarding setup this month.",
                "valid_until": "2026-12-31",
            },
        )
    )
    brief = build_grounded_business_brief(
        facts.data,
        brand=facts.brand,
        persona=facts.persona,
        primary_language=facts.primary_language,
        supported_languages=facts.supported_languages,
        prompt_prefix=facts.prompt_prefix,
        active_offers=facts.active_offers,
    )
    assert "₹6" in brief
    assert "₹3" in brief
    assert "Launch Bonus" in brief
    assert "20% off onboarding" in brief
    assert "Hitech city" in brief
    assert "+918712112512" in brief
    assert "10 AM to 7 PM" in brief


def test_conversational_sales_phrases_pass_without_false_blocks() -> None:
    facts = _conversational_facts()
    natural_lines = [
        "ఒక్క నిమిషం అండి, మీ business calls కోసం ఇది చాలా బాగా పనిచేస్తుంది.",
        "We offer a free trial and it only costs 6 rupees per minute — shall I book a quick demo this evening?",
        "आज शाम 100% easy onboarding के लिए एक call book कर लें क्या?",
        "You can reach our team on +918712112512 anytime.",
        "Call charge is ₹6 per min plus 18% GST.",
    ]
    for line in natural_lines:
        verdict = check_grounded_clause(line, facts.data, active_offers=facts.active_offers)
        assert verdict.passed, f"Unexpectedly blocked natural line: {line!r} -> {verdict}"


def test_commercial_hallucinations_are_blocked() -> None:
    facts = _conversational_facts()
    bad_price = check_grounded_clause("Our monthly plan is 5000 rupees only.", facts.data)
    assert not bad_price.passed
    assert bad_price.reason == "UNVERIFIED_PRICE"

    bad_discount = check_grounded_clause("I can give you a special 30% discount today!", facts.data)
    assert not bad_discount.passed
    assert bad_discount.reason == "UNVERIFIED_DISCOUNT"

    bad_phone = check_grounded_clause("Please call me back on 9999988888 directly.", facts.data)
    assert not bad_phone.passed
    assert bad_phone.reason == "UNVERIFIED_PHONE"

    # Active offer makes 20% offer pass while keeping 30% blocked
    offers = ({"title": "Festive Promo", "details": "20% off first month"},)
    ok_offer = check_grounded_clause(
        "Right now we have a 20% off first month offer!", facts.data, active_offers=offers
    )
    assert ok_offer.passed
    still_bad = check_grounded_clause("I can offer 35% discount.", facts.data, active_offers=offers)
    assert not still_bad.passed


def test_sentence_splitter_handles_abbreviations_and_decimals() -> None:
    buf = "Dr. Rao says Rs. 6.50 is fine! Will you join this evening? Yes"
    ready, rem = split_complete_sentences(buf)
    assert ready == ["Dr. Rao says Rs. 6.50 is fine!", "Will you join this evening?"]
    assert rem == "Yes"


def test_optional_ai_disclosure_and_role_greetings() -> None:
    disclosed = _conversational_facts(disclose_ai_identity=True, is_bulk_campaign=True)
    text_d, lang_d = disclosed.greeting(outbound=True)
    assert lang_d == "te-IN"
    assert "AI" in text_d
    assert "enquiry" not in text_d.lower()

    natural = _conversational_facts(disclose_ai_identity=False, is_bulk_campaign=True)
    text_n, _ = natural.greeting(outbound=True)
    assert "AI" not in text_n
    assert "Arohha" in text_n

    lead_natural = natural.for_lead("Ravi", "website", "Want pricing", is_bulk_campaign=False)
    lead_text, _ = lead_natural.greeting(outbound=True)
    assert "enquiry" in lead_text
    assert "AI" not in lead_text

    custom = _conversational_facts(custom_greeting="Hi, {persona} here from {brand}!")
    c_text, _ = custom.greeting(outbound=True)
    assert c_text == "Hi, Sri here from Arohha!"


async def test_conversational_voiceloop_repair_history_and_followup_marker() -> None:
    class _SalesFakeLlm:
        def __init__(self) -> None:
            self.calls = 0
            self.requests: list[LlmStreamRequest] = []

        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            self.calls += 1
            self.requests.append(request)
            if self.calls == 1:
                # Hallucinates an unlisted price -> blocked & triggers 1-shot repair before speaking
                yield LlmTextDelta("Sir, our special package is 4999 rupees only. ")
                yield LlmStreamFinished("STOP", LlmUsage(100, 0, 20, 0, 120), "gemini-3.5-flash", "c1")
            elif self.calls == 2:
                assert "FACT_GUARD_REPAIR" in request.contents[-1].text
                yield LlmTextDelta("Sir, it is just 6 rupees per minute! ")
                yield LlmTextDelta("Shall I book a quick demo for you this evening?")
                yield LlmStreamFinished("STOP", LlmUsage(120, 0, 25, 0, 145), "gemini-3.5-flash", "c2")
            else:
                yield LlmTextDelta(
                    "I don't have the exact enterprise SLA PDF handy, but our per-minute rate is 6 rupees. [NEEDS_OWNER_FOLLOWUP]"
                )
                yield LlmStreamFinished("STOP", LlmUsage(130, 0, 25, 0, 155), "gemini-3.5-flash", "c3")

    facts = _conversational_facts()
    llm = _SalesFakeLlm()
    loop = VoiceLoop(facts, llm, "gemini-3.5-flash")  # type: ignore[arg-type]
    loop.load_history([{"role": "user", "text": "Hi"}, {"role": "model", "text": "Hello!"}])
    assert len(loop._history) == 2

    t1 = TurnTrace()
    parts1 = [p async for p in loop.answer("How much is it?", "en-IN", t1)]
    spoken1 = " ".join(c for p in parts1 for c in p.clauses)
    assert "6 rupees per minute" in spoken1
    assert "4999" not in spoken1
    assert t1.escalated is False
    assert llm.calls == 2

    # Turn 2 tests [NEEDS_OWNER_FOLLOWUP]: speaks smoothly without marker while flagging escalation for Needs You
    t2 = TurnTrace()
    parts2 = [p async for p in loop.answer("Do you have custom enterprise SLA PDF?", "en-IN", t2)]
    spoken2 = " ".join(c for p in parts2 for c in p.clauses)
    assert "[NEEDS_OWNER_FOLLOWUP]" not in spoken2
    assert "6 rupees" in spoken2
    assert t2.escalated is True
    assert "MODEL_FLAGGED_FOLLOWUP" in t2.reasons


async def test_llm_post_call_intelligence_and_fallback() -> None:
    class _SummaryLlm:
        async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
            del request
            yield LlmTextDelta(
                '{"outcome":"QUALIFIED_HOT","qualification_score":88,'
                '"captured_slots":{"customer_name":"Kiran","interest":"Outbound Sales AI"},'
                '"objections":["PRICE"],"sentiment":"POSITIVE",'
                '"summary_en":"Kiran wants Outbound Sales AI for his clinic and asked for a demo.",'
                '"next_action":"Send demo link and call at 5 PM","callback_at":null}'
            )
            yield LlmStreamFinished("STOP", LlmUsage(90, 0, 40, 0, 130), "gemini-3.5-flash", "s1")

    transcript = [
        {"speaker": "caller", "text": "My name is Kiran, rate konchem ekkuva undi kani demo chudali."},
        {"speaker": "agent", "text": "Sure Kiran, I will arrange a demo."},
    ]
    res = await extract_post_call_intelligence_llm(
        transcript,
        ToolSessionState(),
        llm=_SummaryLlm(),  # type: ignore[arg-type]
        model="gemini-3.5-flash",
        direction="OUTBOUND",
        detected_languages=["te-IN", "en-IN"],
        duration_seconds=55,
    )
    assert res.outcome == "QUALIFIED_HOT"
    assert res.qualification_score == 88
    assert res.captured_slots["customer_name"] == "Kiran"
    assert "PRICE" in res.objections
    assert "Kiran wants Outbound Sales AI" in res.summary_en

    # Sandbox playground defaults to CONVERSATIONAL_GROUNDED
    sb = build_playground_facts({"brand_name": "Demo Clinic", "items_text": "Consult | 500"})
    assert sb.guardrail_mode == "CONVERSATIONAL_GROUNDED"
    assert "₹500" in sb.system_instruction
