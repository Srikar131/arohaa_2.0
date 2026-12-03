"""Vertex Gemini (asia-south1) voice-first Business Brain structured extractor.

Turns free-form spoken business descriptions (Telugu, Hindi, Tenglish, Hinglish, or English)
or pasted brochure/website text into verified structured fields without inventing unmentioned
numbers, prices, addresses, or offers.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from typing import Any, Final

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    LlmContent,
    LlmStreamingProvider,
    LlmStreamRequest,
    LlmTextDelta,
)

_LANGUAGES: Final = ("te-IN", "hi-IN", "en-IN")
_JSON_FENCE_RE: Final = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_EXTRACTOR_INSTRUCTION: Final = """\
You are a strict Business Knowledge Structurer for Arohha AI.
Your job is to read a business owner's spoken dictation or pasted notes (in Telugu, Hindi, \
Tenglish, Hinglish, or English) and extract ONLY facts explicitly stated in the text.

CRITICAL ZERO-HALLUCINATION RULES:
1. NEVER invent, guess, or estimate a price, discount %, phone number, pincode, address, or offer.
2. Leave unknown text fields as "" and unknown numbers as null.
3. Return ONLY valid JSON (no markdown, no explanation) with this exact schema:
{
  "brand_name": "string or empty",
  "persona_name": "assistant name if mentioned else empty",
  "primary_language": "te-IN | hi-IN | en-IN",
  "business_phone": "phone if explicitly mentioned else empty",
  "address": {"line1": "", "city": "", "state": "", "pincode": ""},
  "open_time": "HH:MM 24h or empty",
  "close_time": "HH:MM 24h or empty",
  "sunday_open": false,
  "items": [
    {
      "name": "service/product name",
      "price_inr": 0,
      "min_price_inr": null,
      "max_price_inr": null,
      "duration_mins": null,
      "synonyms": ["keyword1", "keyword2"]
    }
  ],
  "offers": [
    {
      "title": "short offer name",
      "discount_pct": null,
      "promo_code": "",
      "details": "exact offer terms stated",
      "valid_until": "",
      "is_active": true
    }
  ],
  "policies": [
    {
      "key": "snake_case_policy_key",
      "decision": "yes | no | escalate",
      "sentence_en": "crisp factual policy sentence without invented numbers"
    }
  ],
  "bargaining_policy": "ZERO_DISCOUNT | ALLOW_UP_TO_X_PCT",
  "max_discount_pct": 0,
  "about_lines": ["short pitch or overview sentence without invented numbers"],
  "missing_questions": ["concise friendly prompt naming important missing info"]
}

EXTRACTION RULES:
- Distinguish regular item prices (`items`) from promotional discounts/deals (`offers`).
- If the owner states a price range like "1500 to 2500", set min_price_inr=1500, max_price_inr=2500, \
and price_inr=1500.
- For hours like "morning 9 to evening 8", output "09:00" and "20:00".
- Put any benefits, years of experience description (without inventing numbers), specialties, or \
sales USPs into `about_lines` (1 to 4 concise lines).
- In `missing_questions`, politely list at most 4 important missing pieces (e.g., if address/pincode, \
timings, service prices, or active offers are absent).
"""


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    cleaned = _JSON_FENCE_RE.sub("", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _sanitize_llm_draft(
    data: Mapping[str, Any], *, fallback_brand: str, fallback_language: str
) -> dict[str, Any]:
    lang = str(data.get("primary_language") or fallback_language).strip()
    if lang not in _LANGUAGES:
        lang = fallback_language if fallback_language in _LANGUAGES else "en-IN"

    raw_addr = data.get("address")
    addr = raw_addr if isinstance(raw_addr, Mapping) else {}
    pincode = re.sub(r"[^0-9]", "", str(addr.get("pincode") or ""))[:6]
    if len(pincode) != 6 or pincode.startswith("0"):
        pincode = ""

    raw_items = data.get("items")
    items: list[dict[str, Any]] = []
    if isinstance(raw_items, list):
        for entry in raw_items[:40]:
            if not isinstance(entry, Mapping):
                continue
            name = " ".join(str(entry.get("name") or "").split())[:120]
            if not name:
                continue
            min_p = entry.get("min_price_inr")
            max_p = entry.get("max_price_inr")
            price_p = entry.get("price_inr")
            dur = entry.get("duration_mins")
            syns = [
                " ".join(str(s).split())[:60]
                for s in (entry.get("synonyms") or [])
                if isinstance(s, str) and s.strip()
            ][:8]
            dur_val = (
                max(5, min(1440, int(float(dur)))) if isinstance(dur, (int, float)) else None
            )
            items.append(
                {
                    "name": name,
                    "price_inr": max(0, int(float(price_p))) if isinstance(price_p, (int, float)) else 0,
                    "min_price_inr": max(0, int(float(min_p))) if isinstance(min_p, (int, float)) else None,
                    "max_price_inr": max(0, int(float(max_p))) if isinstance(max_p, (int, float)) else None,
                    "duration_mins": dur_val,
                    "synonyms": syns or [name.lower()],
                }
            )

    raw_offers = data.get("offers")
    offers: list[dict[str, Any]] = []
    if isinstance(raw_offers, list):
        for entry in raw_offers[:20]:
            if not isinstance(entry, Mapping):
                continue
            title = " ".join(str(entry.get("title") or "").split())[:120]
            details = " ".join(str(entry.get("details") or "").split())[:300]
            if not title and not details:
                continue
            pct = entry.get("discount_pct")
            pct_val = max(0, min(90, int(float(pct)))) if isinstance(pct, (int, float)) else None
            offers.append(
                {
                    "title": title or details[:80],
                    "discount_pct": pct_val,
                    "promo_code": " ".join(str(entry.get("promo_code") or "").split()).upper()[:40],
                    "details": details,
                    "valid_until": " ".join(str(entry.get("valid_until") or "").split())[:40],
                    "is_active": entry.get("is_active", True) is not False,
                }
            )

    raw_policies = data.get("policies")
    policies: list[dict[str, Any]] = []
    if isinstance(raw_policies, list):
        for entry in raw_policies[:25]:
            if not isinstance(entry, Mapping):
                continue
            key = re.sub(r"[^a-z0-9]+", "_", str(entry.get("key") or "").lower()).strip("_")[:50]
            if not key:
                continue
            dec = str(entry.get("decision") or "yes").lower().strip()
            if dec not in {"yes", "no", "escalate"}:
                dec = "yes"
            policies.append(
                {
                    "key": key,
                    "decision": dec,
                    "sentence_en": " ".join(str(entry.get("sentence_en") or "").split())[:240],
                }
            )

    raw_about = data.get("about_lines")
    about_lines = [
        " ".join(str(line).split())[:260]
        for line in (raw_about if isinstance(raw_about, list) else [])
        if isinstance(line, str) and line.strip()
    ][:8]

    raw_missing = data.get("missing_questions")
    missing_questions = [
        " ".join(str(q).split())[:200]
        for q in (raw_missing if isinstance(raw_missing, list) else [])
        if isinstance(q, str) and q.strip()
    ][:6]

    bargaining = str(data.get("bargaining_policy") or "ZERO_DISCOUNT").strip().upper()
    if bargaining not in {"ZERO_DISCOUNT", "ALLOW_UP_TO_X_PCT"}:
        bargaining = "ZERO_DISCOUNT"
    max_pct = 0
    if bargaining == "ALLOW_UP_TO_X_PCT" and isinstance(data.get("max_discount_pct"), (int, float)):
        max_pct = max(0, min(50, int(float(data["max_discount_pct"]))))

    return {
        "brand_name": " ".join(str(data.get("brand_name") or fallback_brand).split())[:120],
        "persona_name": " ".join(str(data.get("persona_name") or "").split())[:40],
        "primary_language": lang,
        "business_phone": " ".join(str(data.get("business_phone") or "").split())[:24],
        "address": {
            "line1": " ".join(str(addr.get("line1") or "").split())[:200],
            "city": " ".join(str(addr.get("city") or "").split())[:80],
            "state": " ".join(str(addr.get("state") or "").split())[:80],
            "pincode": pincode,
        },
        "open_time": str(data.get("open_time") or "").strip()[:5],
        "close_time": str(data.get("close_time") or "").strip()[:5],
        "sunday_open": bool(data.get("sunday_open", False)),
        "items": items,
        "offers": offers,
        "policies": policies,
        "bargaining_policy": bargaining,
        "max_discount_pct": max_pct,
        "about_lines": about_lines,
        "missing_questions": missing_questions,
    }


async def extract_business_brain_llm(
    raw_text: str,
    *,
    llm: LlmStreamingProvider,
    model: str,
    brand_name: str = "",
    primary_language: str = "te-IN",
) -> dict[str, Any]:
    """Extract structured Golden Data JSON from free-form speech/text using Vertex Gemini."""
    prompt = (
        f"Known Brand Name: {brand_name or 'Unknown'}\n"
        f"Preferred Primary Language: {primary_language}\n\n"
        "BUSINESS OWNER DESCRIPTION / BROCHURE:\n"
        f"{raw_text.strip()[:12000]}"
    )
    req = LlmStreamRequest(
        model=model,
        contents=[LlmContent("user", prompt)],
        thinking_level="MINIMAL",
        max_output_tokens=1400,
        location=VERTEX_INDIA_LOCATION,
        system_instruction=_EXTRACTOR_INSTRUCTION,
    )
    chunks: list[str] = []
    async with asyncio.timeout(12.0):
        async for event in llm.stream_generate_content(req):
            if isinstance(event, LlmTextDelta):
                chunks.append(event.text)
    raw_out = _strip_json_fences("".join(chunks))
    parsed = json.loads(raw_out)
    if not isinstance(parsed, Mapping):
        raise ValueError("LLM business extraction did not return a JSON object")
    return _sanitize_llm_draft(parsed, fallback_brand=brand_name, fallback_language=primary_language)
