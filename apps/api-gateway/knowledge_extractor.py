"""Deterministic fallback & draft sanitizer for Voice-First Business Brain Intake.

Parses free-form spoken business descriptions (Telugu, Hindi, Tenglish, Hinglish, English)
into structured services/prices, offers, timings, address/pincode, policies, and overview
lines when offline or when Vertex Gemini extraction is unavailable, and normalizes drafts from
both Gemini and heuristic extractors into one consistent portal schema.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_LANGUAGES = ("te-IN", "hi-IN", "en-IN")
_PINCODE_RE = re.compile(r"\b([1-9]\d{5})\b")
_PHONE_RE = re.compile(r"(?:\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5})")
_TIME_RANGE_RE = re.compile(
    r"(?<!\d)(\d{1,2})(?::(\d{2}))?\s*(am|pm)\s*(?:to|-|\u2013|నుంచి|से)\s*"
    r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b",
    re.IGNORECASE,
)
_ITEM_RANGE_RE = re.compile(
    r"([A-Za-z][A-Za-z /&()'-]{1,45}?)\s*(?:is|costs?|for|at|-|:|—)?\s*"
    r"(?:₹|rs\.?|inr)?\s*(\d{2,6})\s*(?:to|-|\u2013)\s*(\d{2,6})\b",
    re.IGNORECASE,
)
_ITEM_SINGLE_RE = re.compile(
    r"([A-Za-z][A-Za-z /&()'-]{1,45}?)\s*(?:is|costs?|price|fee|charge|for|at|-|:)?\s*"
    r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]{1,6})\b",
    re.IGNORECASE,
)
_PCT_OFFER_RE = re.compile(
    r"(\d{1,2})\s*%\s*(?:off|discount|cashback|rebate|తగ్గింపు|छूट)[^.\n]{0,80}",
    re.IGNORECASE,
)
_PROMO_CODE_RE = re.compile(r"\b(?:code|coupon|promo)\s*[:#-]?\s*([A-Z0-9]{4,16})\b", re.IGNORECASE)
_FLAT_OFFER_RE = re.compile(
    r"\b(?:flat|get|save)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})\s*(?:off|discount)[^.\n]{0,70}",
    re.IGNORECASE,
)

_CITY_STATE_MAP: dict[str, str] = {
    "hyderabad": "Telangana",
    "secunderabad": "Telangana",
    "warangal": "Telangana",
    "karimnagar": "Telangana",
    "nizamabad": "Telangana",
    "vijayawada": "Andhra Pradesh",
    "visakhapatnam": "Andhra Pradesh",
    "vizag": "Andhra Pradesh",
    "guntur": "Andhra Pradesh",
    "tirupati": "Andhra Pradesh",
    "bengaluru": "Karnataka",
    "bangalore": "Karnataka",
    "mysuru": "Karnataka",
    "chennai": "Tamil Nadu",
    "coimbatore": "Tamil Nadu",
    "mumbai": "Maharashtra",
    "pune": "Maharashtra",
    "nagpur": "Maharashtra",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "noida": "Uttar Pradesh",
    "gurugram": "Haryana",
    "gurgaon": "Haryana",
    "kolkata": "West Bengal",
    "ahmedabad": "Gujarat",
    "surat": "Gujarat",
    "jaipur": "Rajasthan",
    "kochi": "Kerala",
}

_POLICY_KEYWORDS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("parking_available", ("parking", "car park", "valet"), "Parking is available for visitors."),
    ("upi_accepted", ("upi", "gpay", "phonepe", "paytm"), "UPI and digital payments are accepted."),
    (
        "home_visit",
        ("home visit", "home service", "doorstep", "home delivery"),
        "Doorstep or home service is available.",
    ),
    ("emi_available", ("emi", "installment", "monthly plan"), "EMI payment options are available."),
    (
        "appointment_required",
        ("appointment", "prior booking", "slot"),
        "Prior appointment booking is recommended.",
    ),
    ("warranty_included", ("warranty", "guarantee"), "Warranty coverage is provided as per terms."),
)


def _to_24h(hour_str: str, min_str: str | None, ampm: str | None, *, default_pm: bool = False) -> str:
    h = int(hour_str)
    m = int(min_str) if min_str else 0
    if m > 59:
        m = 0
    tag = (ampm or "").lower()
    if tag == "pm" and h < 12:
        h += 12
    elif tag == "am" and h == 12:
        h = 0
    elif not tag and default_pm and 1 <= h <= 11:
        h += 12
    h = max(0, min(23, h))
    return f"{h:02d}:{m:02d}"


def _clean_clock(raw: Any) -> str:
    txt = str(raw or "").strip()
    return txt if re.match(r"^([01]\d|2[0-3]):[0-5]\d$", txt) else ""


def sanitize_extracted_draft(
    raw: Mapping[str, Any],
    *,
    fallback_brand: str = "",
    fallback_language: str = "te-IN",
) -> dict[str, Any]:
    """Normalize extracted draft from Gemini or heuristic fallback into one UI-ready schema."""
    lang = str(raw.get("primary_language") or fallback_language).strip()
    if lang not in _LANGUAGES:
        lang = fallback_language if fallback_language in _LANGUAGES else "en-IN"

    raw_addr = raw.get("address")
    addr = raw_addr if isinstance(raw_addr, Mapping) else {}
    pincode = re.sub(r"[^0-9]", "", str(addr.get("pincode") or ""))[:6]
    if len(pincode) != 6 or pincode.startswith("0"):
        pincode = ""

    items: list[dict[str, Any]] = []
    seen_items: set[str] = set()
    for entry in raw.get("items") or []:
        if not isinstance(entry, Mapping):
            continue
        name = " ".join(str(entry.get("name") or "").split())[:120]
        if not name or name.lower() in seen_items:
            continue
        seen_items.add(name.lower())
        price_val = entry.get("price_inr")
        min_val = entry.get("min_price_inr")
        max_val = entry.get("max_price_inr")
        dur_val = entry.get("duration_mins")
        syns = [
            " ".join(str(s).split())[:60]
            for s in (entry.get("synonyms") or [])
            if isinstance(s, str) and s.strip()
        ][:8]
        dur_clean = (
            max(5, min(1440, int(float(dur_val))))
            if isinstance(dur_val, (int, float))
            else None
        )
        items.append(
            {
                "name": name,
                "price_inr": max(0, int(float(price_val))) if isinstance(price_val, (int, float)) else 0,
                "min_price_inr": max(0, int(float(min_val))) if isinstance(min_val, (int, float)) else None,
                "max_price_inr": max(0, int(float(max_val))) if isinstance(max_val, (int, float)) else None,
                "duration_mins": dur_clean,
                "synonyms": syns or [name.lower()],
            }
        )

    offers: list[dict[str, Any]] = []
    seen_offers: set[str] = set()
    for entry in raw.get("offers") or []:
        if not isinstance(entry, Mapping):
            continue
        title = " ".join(str(entry.get("title") or "").split())[:120]
        details = " ".join(str(entry.get("details") or "").split())[:300]
        if not title and not details:
            continue
        norm = (title or details).lower()
        if norm in seen_offers:
            continue
        seen_offers.add(norm)
        pct = entry.get("discount_pct")
        offers.append(
            {
                "title": title or details[:80],
                "discount_pct": max(0, min(90, int(float(pct)))) if isinstance(pct, (int, float)) else None,
                "promo_code": " ".join(str(entry.get("promo_code") or "").split()).upper()[:40],
                "details": details,
                "valid_until": " ".join(str(entry.get("valid_until") or "").split())[:40],
                "is_active": entry.get("is_active", True) is not False,
            }
        )

    policies: list[dict[str, Any]] = []
    for entry in raw.get("policies") or []:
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

    about_lines = [
        " ".join(str(line).split())[:260]
        for line in (raw.get("about_lines") or [])
        if isinstance(line, str) and line.strip()
    ][:8]

    missing_questions = [
        " ".join(str(q).split())[:200]
        for q in (raw.get("missing_questions") or [])
        if isinstance(q, str) and q.strip()
    ][:6]

    bargaining = str(raw.get("bargaining_policy") or "ZERO_DISCOUNT").strip().upper()
    if bargaining not in {"ZERO_DISCOUNT", "ALLOW_UP_TO_X_PCT"}:
        bargaining = "ZERO_DISCOUNT"
    max_pct = 0
    if bargaining == "ALLOW_UP_TO_X_PCT" and isinstance(raw.get("max_discount_pct"), (int, float)):
        max_pct = max(0, min(50, int(float(raw["max_discount_pct"]))))

    return {
        "brand_name": " ".join(str(raw.get("brand_name") or fallback_brand).split())[:120],
        "persona_name": " ".join(str(raw.get("persona_name") or "").split())[:40],
        "primary_language": lang,
        "business_phone": " ".join(str(raw.get("business_phone") or "").split())[:24],
        "address": {
            "line1": " ".join(str(addr.get("line1") or "").split())[:200],
            "city": " ".join(str(addr.get("city") or "").split())[:80],
            "state": " ".join(str(addr.get("state") or "").split())[:80],
            "pincode": pincode,
        },
        "open_time": _clean_clock(raw.get("open_time")),
        "close_time": _clean_clock(raw.get("close_time")),
        "sunday_open": bool(raw.get("sunday_open", False)),
        "items": items,
        "offers": offers,
        "policies": policies,
        "bargaining_policy": bargaining,
        "max_discount_pct": max_pct,
        "about_lines": about_lines,
        "missing_questions": missing_questions,
    }


def _clean_item_name(raw_name: str) -> str:
    cleaned = " ".join(raw_name.split()).strip(" ,.-:")
    cleaned = re.sub(r"^(?:and|or|with|also|our|for|we have|then)\s+", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip(" ,.-:")


def extract_business_brain_heuristic(
    raw_text: str,
    *,
    brand_name: str = "",
    primary_language: str = "te-IN",
) -> dict[str, Any]:
    """Deterministic fallback extractor for spoken/pasted business descriptions."""
    text = " ".join(raw_text.split())
    lower = text.lower()

    detected_lang = primary_language if primary_language in _LANGUAGES else "en-IN"
    if any("\u0c00" <= ch <= "\u0c7f" for ch in text):
        detected_lang = "te-IN"
    elif any("\u0900" <= ch <= "\u097f" for ch in text):
        detected_lang = "hi-IN"

    phone_match = _PHONE_RE.search(text)
    phone = f"+91{re.sub(r'[^0-9]', '', phone_match.group(1))}" if phone_match else ""

    pin_match = _PINCODE_RE.search(text)
    pincode = pin_match.group(1) if pin_match else ""

    city = ""
    state = ""
    for cand_city, cand_state in _CITY_STATE_MAP.items():
        if re.search(rf"\b{re.escape(cand_city)}\b", lower):
            city = cand_city.title()
            state = cand_state
            break

    open_time = ""
    close_time = ""
    t_match = _TIME_RANGE_RE.search(text)
    if t_match:
        open_time = _to_24h(t_match.group(1), t_match.group(2), t_match.group(3), default_pm=False)
        close_time = _to_24h(t_match.group(4), t_match.group(5), t_match.group(6), default_pm=True)

    sunday_open = bool(
        re.search(r"sunday\s+open|open\s+on\s+sunday|all\s+7\s+days|365\s+days", lower)
        and not re.search(r"sunday\s+closed|closed\s+on\s+sunday", lower)
    )

    items: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    clauses = re.split(r"[.,;\n]+|\band\b", raw_text, flags=re.IGNORECASE)
    for clause in clauses:
        for match in _ITEM_RANGE_RE.finditer(clause):
            name = _clean_item_name(match.group(1))
            p1, p2 = int(match.group(2)), int(match.group(3))
            if len(name) >= 3 and p2 > p1 and name.lower() not in seen_names:
                seen_names.add(name.lower())
                items.append(
                    {
                        "name": name,
                        "price_inr": p1,
                        "min_price_inr": p1,
                        "max_price_inr": p2,
                        "synonyms": [name.lower()],
                    }
                )
        for match in _ITEM_SINGLE_RE.finditer(clause):
            name = _clean_item_name(match.group(1))
            price = int(match.group(2).replace(",", ""))
            if len(name) >= 3 and price > 0 and name.lower() not in seen_names:
                seen_names.add(name.lower())
                items.append({"name": name, "price_inr": price, "synonyms": [name.lower()]})

    promo_match = _PROMO_CODE_RE.search(text)
    promo_code = promo_match.group(1).upper() if promo_match else ""

    offers: list[dict[str, Any]] = []
    for m in _PCT_OFFER_RE.finditer(text):
        pct = int(m.group(1))
        snippet = m.group(0).strip(" .,")
        offers.append(
            {
                "title": f"{pct}% Off Offer",
                "discount_pct": pct,
                "promo_code": promo_code,
                "details": snippet,
                "valid_until": "",
                "is_active": True,
            }
        )
    for m in _FLAT_OFFER_RE.finditer(text):
        snippet = m.group(0).strip(" .,")
        offers.append(
            {
                "title": snippet[:80],
                "discount_pct": None,
                "promo_code": promo_code,
                "details": snippet,
                "valid_until": "",
                "is_active": True,
            }
        )
    if "free consultation" in lower or "free demo" in lower or "free trial" in lower:
        offers.append(
            {
                "title": "Free Initial Consultation / Demo",
                "discount_pct": None,
                "promo_code": promo_code,
                "details": "Complimentary first consultation or demo mentioned by business.",
                "valid_until": "",
                "is_active": True,
            }
        )

    policies: list[dict[str, Any]] = []
    for pkey, cues, default_sentence in _POLICY_KEYWORDS:
        if any(cue in lower for cue in cues):
            neg = any(
                re.search(rf"\bno\s+{re.escape(cue)}\b|\bnot\s+{re.escape(cue)}\b", lower) for cue in cues
            )
            sentence_text = (
                f"No, {pkey.replace('_', ' ')} is not available." if neg else default_sentence
            )
            policies.append(
                {
                    "key": pkey,
                    "decision": "no" if neg else "yes",
                    "sentence_en": sentence_text,
                }
            )

    sentences = [
        re.sub(r"\d+", "", s).strip(" ,.-")
        for s in re.split(r"[.!?\n]+", raw_text)
        if len(re.sub(r"\d+", "", s).strip()) >= 12
    ]
    about_lines = [" ".join(s.split())[:240] for s in sentences[:4]]

    missing: list[str] = []
    if not items:
        missing.append("Add at least 1 service or product with exact INR price.")
    if not pincode or not city:
        missing.append("Confirm your street address, city, and 6-digit pincode.")
    if not open_time or not close_time:
        missing.append("Confirm daily opening and closing hours (e.g. 09:30 to 20:00).")
    if not offers:
        missing.append("Optionally add any current active offers or discounts to pitch on sales calls.")

    return sanitize_extracted_draft(
        {
            "brand_name": brand_name,
            "primary_language": detected_lang,
            "business_phone": phone,
            "address": {"line1": city or "", "city": city, "state": state, "pincode": pincode},
            "open_time": open_time,
            "close_time": close_time,
            "sunday_open": sunday_open,
            "items": items,
            "offers": offers,
            "policies": policies,
            "about_lines": about_lines,
            "missing_questions": missing,
        },
        fallback_brand=brand_name,
        fallback_language=detected_lang,
    )
