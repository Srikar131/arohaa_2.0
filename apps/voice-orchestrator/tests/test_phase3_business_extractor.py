"""Phase 3 tests: Gemini Business Brain extractor & Gateway->Worker grounded offer flow."""

from __future__ import annotations

import json
import sys
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from pipeline.business_extractor import extract_business_brain_llm
from pipeline.grounded_guard import build_grounded_business_brief, check_grounded_clause
from tenant_facts import tenant_facts

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    DataResidency,
    LlmFinishReason,
    LlmStreamEvent,
    LlmStreamRequest,
    LlmTextDelta,
)


class _FakeGeminiExtractorLlm:
    adapter_name = "vertex_fake"
    residency = DataResidency.INDIA

    def __init__(self, response_text: str) -> None:
        self._text = response_text
        self.last_request: LlmStreamRequest | None = None

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        self.last_request = request
        yield LlmTextDelta(self._text)
        del request
        return
        yield  # pragma: no cover

    async def create_cached_content(self, request: Any) -> Any:
        raise NotImplementedError

    async def delete_cached_content(self, name: str) -> None:
        return None

    async def aclose(self) -> None:
        return None

    @classmethod
    def from_environ(cls, environ: Any) -> Any:
        del environ
        raise NotImplementedError


del LlmFinishReason  # referenced only if needed by type checkers


async def test_extract_business_brain_llm_parses_fenced_json_and_pins_india() -> None:
    payload = {
        "brand_name": "Kaveri Silks",
        "persona_name": "Kavya",
        "primary_language": "te-IN",
        "business_phone": "+919848011223",
        "address": {
            "line1": "12 MG Road",
            "city": "Vijayawada",
            "state": "Andhra Pradesh",
            "pincode": "520001",
        },
        "open_time": "10:00",
        "close_time": "21:00",
        "sunday_open": True,
        "items": [{"name": "Kanchipuram Pattu Saree", "price_inr": 12000, "synonyms": ["pattu saree"]}],
        "offers": [
            {
                "title": "Wedding Season 15% Off",
                "discount_pct": 15,
                "promo_code": "WED15",
                "details": "Valid on silk sarees this week",
                "is_active": True,
            }
        ],
        "policies": [
            {"key": "parking_available", "decision": "yes", "sentence_en": "Free valet parking available."}
        ],
        "about_lines": ["Authentic handloom Kanchipuram sarees direct from weavers."],
        "missing_questions": [],
    }
    llm = _FakeGeminiExtractorLlm(f"```json\n{json.dumps(payload)}\n```")
    draft = await extract_business_brain_llm(
        "Maadi Kaveri Silks Vijayawada 520001...", llm=llm, model="gemini-3.5-flash"
    )
    assert llm.last_request is not None
    assert llm.last_request.location == VERTEX_INDIA_LOCATION
    assert draft["brand_name"] == "Kaveri Silks"
    assert draft["items"][0]["price_inr"] == 12000
    assert draft["offers"][0]["promo_code"] == "WED15"
    assert draft["sunday_open"] is True


async def test_extract_business_brain_llm_rejects_non_json() -> None:
    llm = _FakeGeminiExtractorLlm("Sorry I could not parse that.")
    with pytest.raises(json.JSONDecodeError):
        await extract_business_brain_llm("random text", llm=llm, model="gemini-3.5-flash")


def test_gateway_offers_flow_into_grounded_brief_and_guard() -> None:
    gw_dir = str(Path(__file__).resolve().parents[3] / "apps" / "api-gateway")
    added = gw_dir not in sys.path
    if added:
        sys.path.append(gw_dir)
    try:
        from fact_builder import build_manual_fact_graph  # type: ignore[import-not-found]
    finally:
        if added and gw_dir in sys.path:
            sys.path.remove(gw_dir)

    bundle = build_manual_fact_graph(
        {
            "brand_name": "Kaveri Silks",
            "persona_name": "Kavya",
            "primary_language": "en-IN",
            "address": {
                "line1": "12 MG Road",
                "city": "Vijayawada",
                "state": "Andhra Pradesh",
                "pincode": "520001",
            },
            "items": [{"name": "Silk Saree", "price_inr": 12000}],
            "offers": [
                {
                    "title": "Wedding 15% Off",
                    "discount_pct": 15,
                    "promo_code": "WED15",
                    "details": "Valid on silk sarees",
                    "is_active": True,
                }
            ],
            "about_lines": ["Authentic handloom silk sarees."],
        }
    )
    parsed_offers = tuple(json.loads(bundle.fact_map["FACT.active_offers"]["value"]))
    facts = tenant_facts(
        "kaveri",
        uuid.uuid4(),
        {
            "fact_graph_id": str(uuid.uuid4()),
            "version_number": 1,
            "bargaining_policy": bundle.bargaining_policy,
            "entity_price_map": bundle.entity_price_map,
            "policy_claim_map": bundle.policy_claim_map,
            "hours_map": bundle.hours_map,
            "fact_map": bundle.fact_map,
            "item_lexicon": bundle.item_lexicon,
        },
        bundle.canonical_json,
        bundle.compiled_prompt_prefix,
        guardrail_mode="CONVERSATIONAL_GROUNDED",
        active_offers=parsed_offers,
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
    assert "Wedding 15% Off" in brief
    assert "WED15" in brief

    ok_verdict = check_grounded_clause(
        "Our Silk Saree is ₹12,000, and we currently have a Wedding 15% discount with code WED15.",
        facts.data,
        active_offers=facts.active_offers,
    )
    assert ok_verdict.passed is True

    bad_verdict = check_grounded_clause(
        "I can give you an unverified 45% discount today.",
        facts.data,
        active_offers=facts.active_offers,
    )
    assert bad_verdict.passed is False
