"""FactGraphV2 & compiled-maps.v2 compiler for Customer Portal manual & URL onboarding.

Every Fact-Graph stored in ``tenant_fact_graphs`` must match the exact shape read by
``apps/voice-orchestrator/tenant_facts.py`` and ``pipeline.answer_templates.TemplateData``:
validated against ``FactGraphV2`` and carrying ``entity_price_map``, ``policy_claim_map``,
``hours_map``, ``fact_map``, ``item_lexicon``, and ``compiled_prompt_prefix``.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from website_ingestor import ExtractedWebsiteDraft

from arohha_contracts.generated.fact_graph_v2 import FactGraphV2

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LANGUAGES = ("te-IN", "hi-IN", "en-IN")
_LANG_SUFFIX = {"te-IN": "te", "hi-IN": "hi", "en-IN": "en"}
_CLOCK_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_PINCODE_RE = re.compile(r"^[1-9]\d{5}$")
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_PRICE_DIGITS_RE = re.compile(r"([0-9][0-9,]*)")

_DEFAULT_REFUSAL = {
    "en-IN": "Our price is the same for everyone, so I cannot offer a discount.",
    "te-IN": "మా price అందరికీ same అండి, అందుకే discount ఇవ్వలేను.",
    "hi-IN": "हमारा price सबके लिए same है, इसलिए मैं discount नहीं दे सकती।",
}


class FactGraphBuildError(ValueError):
    """Raised when business facts cannot be compiled into a valid FactGraphV2."""


@dataclass(frozen=True, slots=True)
class CompiledFactBundle:
    canonical_json: dict[str, Any]
    entity_price_map: dict[str, Any]
    policy_claim_map: dict[str, Any]
    hours_map: dict[str, Any]
    fact_map: dict[str, Any]
    item_lexicon: dict[str, list[str]]
    bargaining_policy: str
    max_discount_pct: int
    compiled_prompt_prefix: str


def _strip_digits(text: str) -> str:
    cleaned = re.sub(r"\d+", "", text)
    return " ".join(cleaned.split()).strip()


def _make_item_id(name: str, index: int, used: set[str]) -> str:
    stem = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")
    if not stem or not stem[0].isalpha():
        stem = f"ITEM_{stem}" if stem else f"ITEM_{index}"
    candidate = stem[:36]
    if len(candidate) < 3:
        candidate = f"ITEM_{candidate}"
    base = candidate
    suffix = 2
    while candidate in used:
        tag = f"_{suffix}"
        candidate = f"{base[: 40 - len(tag)]}{tag}"
        suffix += 1
    used.add(candidate)
    return candidate


def _make_policy_key(raw: str, index: int, used: set[str]) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_")
    if not stem or not stem[0].isalpha():
        stem = f"policy_{stem}" if stem else f"policy_{index}"
    candidate = stem[:54]
    if len(candidate) < 3:
        candidate = f"policy_{candidate}"
    base = candidate
    suffix = 2
    while candidate in used or candidate == "max_discount_pct" or candidate.endswith("_details"):
        tag = f"_{suffix}"
        candidate = f"{base[: 54 - len(tag)]}{tag}"
        suffix += 1
    used.add(candidate)
    return candidate


def _ensure_sentence(text: str, *, language: str) -> str:
    cleaned = _strip_digits(" ".join(text.split()))
    if not cleaned:
        cleaned = "Confirmed by business." if language == "en-IN" else "వివరాలు అందుబాటులో ఉన్నాయి."
    if not cleaned.endswith((".", "!", "।")):
        cleaned += "।" if language == "hi-IN" else "."
    return cleaned[:300]


def _default_policy_sentences(policy_key: str, label: str, value: bool) -> dict[str, str]:
    topic = _strip_digits(label or policy_key.replace("_", " ")) or "this service"
    if value:
        return {
            "en-IN": _ensure_sentence(f"Yes, {topic} is available.", language="en-IN"),
            "te-IN": _ensure_sentence(f"అవును అండి, {topic} ఉంది.", language="te-IN"),
            "hi-IN": _ensure_sentence(f"जी हाँ, {topic} उपलब्ध है।", language="hi-IN"),
        }
    return {
        "en-IN": _ensure_sentence(f"No, {topic} is not available.", language="en-IN"),
        "te-IN": _ensure_sentence(f"లేదు అండి, {topic} లేదు.", language="te-IN"),
        "hi-IN": _ensure_sentence(f"जी नहीं, {topic} नहीं है।", language="hi-IN"),
    }


def _normalize_schedule(raw_schedule: Mapping[str, Any] | None) -> dict[str, list[dict[str, str]]]:
    schedule: dict[str, list[dict[str, str]]] = {}
    default_window = [{"open": "09:00", "close": "20:00"}]
    for day in _WEEKDAYS:
        entries = raw_schedule.get(day) if raw_schedule else None
        if entries is None:
            schedule[day] = [] if day == "sun" else list(default_window)
            continue
        cleaned_day: list[dict[str, str]] = []
        for win in entries:
            if not isinstance(win, Mapping):
                continue
            open_t = str(win.get("open", "")).strip()
            close_t = str(win.get("close", "")).strip()
            if not _CLOCK_RE.match(open_t) or not _CLOCK_RE.match(close_t):
                raise FactGraphBuildError(f"Operating hours for {day} must use HH:MM 24-hour format.")
            if open_t >= close_t:
                raise FactGraphBuildError(f"Operating hours for {day}: {open_t} must be before {close_t}.")
            cleaned_day.append({"open": open_t, "close": close_t})
        schedule[day] = cleaned_day
    return schedule


_POLICIES_HEADER = "POLICIES (template POLICY with the policy_key)"


def _policy_lines(policies: Mapping[str, Any]) -> list[str]:
    """The POLICIES lines of the prompt, one per yes/no policy, in key order."""
    lines: list[str] = []
    for key in sorted(policies):
        val = policies[key]
        if key == "max_discount_pct" or key.endswith("_details"):
            continue
        if val is True:
            lines.append(f"- {key}: yes")
        elif val is False:
            lines.append(f"- {key}: no")
        else:
            lines.append(f"- {key}: not known, use template ESCALATION")
    return lines


def _build_prompt_prefix(
    *,
    brand: str,
    persona: str,
    category: str,
    primary_language: str,
    about_lines: Sequence[str],
    catalog_items: Sequence[Mapping[str, Any]],
    policies: Mapping[str, Any],
    has_phone: bool,
) -> str:
    lines = [
        "BUSINESS",
        f"name: {brand}",
        f"assistant_name: {persona}",
        f"category: {category}",
        f"languages: {', '.join(_LANGUAGES)} (primary {primary_language})",
        "",
        "ABOUT (say these in your own words, without numbers)",
    ]
    lines.extend(f"- {line}" for line in about_lines)
    lines += ["", "ITEMS (template PRICE with the item_id, or DURATION where the item has one)"]
    for item in catalog_items:
        phrases = [str(item["name"]), *(str(s) for s in item.get("synonyms") or () if str(s).strip())]
        lines.append(f"- {item['item_id']}: {' | '.join(phrases[:8])}")
    lines += ["", _POLICIES_HEADER, *_policy_lines(policies)]
    lines += ["", "OTHER TEMPLATES"]
    lines.append("- HOURS_DAY with day (today, tomorrow, mon to sun, or a date) and OPEN_NOW: opening hours")
    lines.append("- ADDRESS: where the business is")
    if has_phone:
        lines.append("- PHONE: the number to reach a person")
    lines.append("- DISCOUNT_REFUSAL: when the caller asks for a lower price")
    lines.append("- ESCALATION: anything you cannot answer from this page")
    return "\n".join(lines) + "\n"


def _normalize_offers(raw_offers: Any) -> list[dict[str, Any]]:
    if isinstance(raw_offers, str) and raw_offers.strip().startswith("["):
        try:
            raw_offers = json.loads(raw_offers)
        except ValueError:
            return []
    if not isinstance(raw_offers, Sequence) or isinstance(raw_offers, (str, bytes)):
        return []
    cleaned: list[dict[str, Any]] = []
    for raw in raw_offers[:25]:
        if not isinstance(raw, Mapping):
            continue
        title = " ".join(str(raw.get("title") or "").split())[:120]
        details = " ".join(str(raw.get("details") or "").split())[:300]
        if not title and not details:
            continue
        if not title:
            title = details[:80]
        discount_pct: int | None = None
        raw_pct = raw.get("discount_pct")
        if raw_pct not in (None, "", False):
            try:
                discount_pct = max(0, min(90, int(float(raw_pct))))
            except (TypeError, ValueError):
                discount_pct = None
        promo_code = " ".join(str(raw.get("promo_code") or "").split()).upper()[:40]
        valid_until = " ".join(str(raw.get("valid_until") or "").split())[:40]
        is_active = raw.get("is_active", True) is not False
        cleaned.append(
            {
                "title": title,
                "discount_pct": discount_pct,
                "promo_code": promo_code,
                "details": details,
                "valid_until": valid_until,
                "is_active": is_active,
            }
        )
    return cleaned


def _as_dict(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            if isinstance(parsed, Mapping):
                return parsed
        except ValueError:
            return {}
    return {}


def manual_form_source(
    canonical_json: Any, compiled_prompt_prefix: Any, fact_map: Any = None
) -> dict[str, Any]:
    """What the portal's facts form needs to show a saved fact list back to its owner.

    The form saves a whole new version each time, so anything it cannot show again would be
    replaced by a blank or a default on the next save. The assistant's name, the language and
    the address come from the stored document, and the "about" lines from the prompt page, the
    only place they are kept.
    """
    document = _as_dict(canonical_json)
    identity = document.get("business_identity")
    identity = identity if isinstance(identity, Mapping) else {}
    address = identity.get("address")
    address = address if isinstance(address, Mapping) else {}
    about_lines: list[str] = []
    in_about = False
    for line in str(compiled_prompt_prefix or "").splitlines():
        if line.startswith("ABOUT ("):
            in_about = True
        elif in_about and line.startswith("- "):
            about_lines.append(line[2:].strip())
        elif in_about:
            break
    fmap = _as_dict(fact_map)
    offers_entry = fmap.get("FACT.active_offers")
    raw_offers = offers_entry.get("value") if isinstance(offers_entry, Mapping) else offers_entry
    offers = _normalize_offers(raw_offers)
    return {
        "persona_name": str(identity.get("ai_persona_name") or ""),
        "primary_language": str(identity.get("primary_language") or ""),
        "address": {key: str(address.get(key) or "") for key in ("line1", "city", "state", "pincode")},
        "about_lines": about_lines,
        "offers": offers,
    }


def compute_golden_data_readiness(
    fact_graph: Mapping[str, Any] | None, *, agents_count: int = 0
) -> dict[str, Any]:
    """Evaluate whether a business has complete Golden Data before placing/starting live calls."""
    if not fact_graph:
        checks = [
            {
                "id": "active_knowledge",
                "label": "Active Business Fact-Graph",
                "passed": False,
                "required": True,
                "tab": "intake",
                "hint": "Speak, paste, or enter your business details to create live knowledge.",
            },
            {
                "id": "services_and_prices",
                "label": "Services & Verified Prices",
                "passed": False,
                "required": True,
                "tab": "catalog",
                "hint": "Add at least 1 service or product with verified pricing.",
            },
            {
                "id": "business_address",
                "label": "Business Address & Pincode",
                "passed": False,
                "required": True,
                "tab": "details",
                "hint": "Add your street, city, state, and 6-digit pincode.",
            },
            {
                "id": "operating_hours",
                "label": "Operating Hours (IST)",
                "passed": False,
                "required": True,
                "tab": "details",
                "hint": "Set at least one open window so callers know when you open.",
            },
            {
                "id": "business_overview",
                "label": "Business Pitch / Overview",
                "passed": False,
                "required": True,
                "tab": "details",
                "hint": "Add 1-3 short lines describing what makes your business special.",
            },
            {
                "id": "active_offers",
                "label": "Offers & Promotions",
                "passed": False,
                "required": False,
                "tab": "offers",
                "hint": "Add active offers/discounts (or leave empty for fixed pricing).",
            },
            {
                "id": "policies",
                "label": "Policies & FAQs",
                "passed": False,
                "required": False,
                "tab": "policies",
                "hint": "Add yes/no rules (parking, UPI, home visit, warranty).",
            },
        ]
        return {
            "ready": False,
            "score_pct": 0,
            "missing_required": [c["label"] for c in checks if c["required"]],
            "missing_recommended": [c["label"] for c in checks if not c["required"]],
            "checks": checks,
            "counts": {
                "services": 0,
                "active_offers": 0,
                "policies": 0,
                "about_lines": 0,
                "agents": agents_count,
            },
        }

    price_map = _as_dict(fact_graph.get("entity_price_map"))
    hours_map = _as_dict(fact_graph.get("hours_map"))
    fact_map = _as_dict(fact_graph.get("fact_map"))
    policy_map = _as_dict(fact_graph.get("policy_claim_map"))
    form = manual_form_source(
        fact_graph.get("canonical_json"),
        fact_graph.get("compiled_prompt_prefix"),
        fact_map,
    )

    addr_entry = fact_map.get("FACT.address")
    addr_val = str(addr_entry.get("value") if isinstance(addr_entry, Mapping) else addr_entry or "")
    has_address = bool(_PINCODE_RE.search(addr_val[-6:]) and len(addr_val.replace(",", "").strip()) >= 12)

    weekly = _as_dict(hours_map.get("weekly"))
    has_hours = any(
        isinstance(v, Sequence) and not isinstance(v, str) and len(v) > 0 for v in weekly.values()
    )

    about_lines = [
        line
        for line in (form.get("about_lines") or [])
        if isinstance(line, str)
        and "answers customer enquiries in Telugu, Hindi, and English." not in line
        and "Confirmed prices, timings, and policies are shared directly" not in line
    ]
    active_offers = [
        o for o in (form.get("offers") or []) if isinstance(o, Mapping) and o.get("is_active", True)
    ]
    policy_keys = [k for k in policy_map if k != "max_discount_pct" and not str(k).endswith("_details")]

    checks = [
        {
            "id": "active_knowledge",
            "label": "Active Business Fact-Graph",
            "passed": True,
            "required": True,
            "tab": "intake",
            "hint": "Active knowledge version is live.",
        },
        {
            "id": "services_and_prices",
            "label": "Services & Verified Prices",
            "passed": len(price_map) >= 1,
            "required": True,
            "tab": "catalog",
            "hint": f"{len(price_map)} verified item(s) saved."
            if price_map
            else "Add at least 1 service or product with verified pricing.",
        },
        {
            "id": "business_address",
            "label": "Business Address & Pincode",
            "passed": has_address,
            "required": True,
            "tab": "details",
            "hint": "Address & 6-digit pincode saved."
            if has_address
            else "Add complete street address and 6-digit Indian pincode.",
        },
        {
            "id": "operating_hours",
            "label": "Operating Hours (IST)",
            "passed": has_hours,
            "required": True,
            "tab": "details",
            "hint": "Opening & closing hours configured."
            if has_hours
            else "Set at least one open window in Business Details & Hours.",
        },
        {
            "id": "business_overview",
            "label": "Business Pitch / Overview",
            "passed": len(about_lines) >= 1,
            "required": True,
            "tab": "details",
            "hint": f"{len(about_lines)} custom overview line(s) saved."
            if about_lines
            else "Add 1-3 lines in About Your Business so the AI pitches persuasively.",
        },
        {
            "id": "active_offers",
            "label": "Offers & Promotions",
            "passed": len(active_offers) >= 1,
            "required": False,
            "tab": "offers",
            "hint": f"{len(active_offers)} active offer(s) ready to pitch."
            if active_offers
            else "Recommended: add active seasonal/first-visit offers to boost conversions.",
        },
        {
            "id": "policies",
            "label": "Policies & FAQs",
            "passed": len(policy_keys) >= 1,
            "required": False,
            "tab": "policies",
            "hint": f"{len(policy_keys)} policy rule(s) saved."
            if policy_keys
            else "Recommended: add FAQs (parking, UPI, home visit, warranty).",
        },
    ]

    req_checks = [c for c in checks if c["required"]]
    rec_checks = [c for c in checks if not c["required"]]
    req_passed = sum(1 for c in req_checks if c["passed"])
    rec_passed = sum(1 for c in rec_checks if c["passed"])
    score_pct = round((req_passed / len(req_checks)) * 80 + (rec_passed / len(rec_checks)) * 20)

    return {
        "ready": req_passed == len(req_checks),
        "score_pct": score_pct,
        "missing_required": [c["label"] for c in req_checks if not c["passed"]],
        "missing_recommended": [c["label"] for c in rec_checks if not c["passed"]],
        "checks": checks,
        "counts": {
            "services": len(price_map),
            "active_offers": len(active_offers),
            "policies": len(policy_keys),
            "about_lines": len(about_lines),
            "agents": agents_count,
        },
    }


def build_manual_fact_graph(payload: Mapping[str, Any]) -> CompiledFactBundle:
    """Compile structured business details from Customer Portal into a FactGraphV2 bundle."""
    legal_name = " ".join(str(payload.get("legal_name") or payload.get("brand_name") or "").split())[:200]
    brand_name = " ".join(str(payload.get("brand_name") or legal_name).split())[:120]
    if not legal_name or not brand_name:
        raise FactGraphBuildError("Business name is required.")
    category = " ".join(str(payload.get("industry_vertical") or "GENERAL").split())[:50] or "GENERAL"
    persona_name = " ".join(str(payload.get("persona_name") or "Sri").split())[:40] or "Sri"
    primary_language = str(payload.get("primary_language") or "en-IN").strip()
    if primary_language not in _LANGUAGES:
        primary_language = "en-IN"

    raw_addr = payload.get("address")
    addr = raw_addr if isinstance(raw_addr, Mapping) else {}
    line1 = " ".join(str(addr.get("line1") or "Main Road").split())[:200] or "Main Road"
    city = " ".join(str(addr.get("city") or "Hyderabad").split())[:80] or "Hyderabad"
    state = " ".join(str(addr.get("state") or "Telangana").split())[:80] or "Telangana"
    pincode = str(addr.get("pincode") or "500081").strip()
    if not _PINCODE_RE.match(pincode):
        raise FactGraphBuildError("Pincode must be a valid 6-digit Indian pincode (e.g. 500081).")

    schedule = _normalize_schedule(
        payload.get("schedule") if isinstance(payload.get("schedule"), Mapping) else None
    )

    used_item_ids: set[str] = set()
    catalog_items: list[dict[str, Any]] = []
    entity_price_map: dict[str, Any] = {}
    item_lexicon: dict[str, list[str]] = {}
    for idx, raw_item in enumerate(payload.get("items") or (), start=1):
        if not isinstance(raw_item, Mapping):
            continue
        name = " ".join(str(raw_item.get("name") or "").split())[:120]
        if not name:
            continue
        item_id = _make_item_id(name, idx, used_item_ids)
        raw_synonyms = raw_item.get("synonyms") or []
        synonyms = [
            " ".join(str(s).split())[:80] for s in raw_synonyms if isinstance(s, str) and " ".join(s.split())
        ][:12]
        if not synonyms:
            synonyms = [name.lower()]
        duration_raw = raw_item.get("duration_mins")
        duration_mins: int | None = None
        if duration_raw not in (None, "", 0):
            try:
                parsed_dur = int(duration_raw)
                if 1 <= parsed_dur <= 1440:
                    duration_mins = parsed_dur
            except (TypeError, ValueError):
                pass
        price_min = raw_item.get("min_price_inr")
        price_max = raw_item.get("max_price_inr")
        if price_min is not None and price_max is not None and int(price_max) > int(price_min):
            min_inr = max(0, int(price_min))
            max_inr = max(min_inr + 1, int(price_max))
            item_doc: dict[str, Any] = {
                "item_id": item_id,
                "name": name,
                "synonyms": synonyms,
                "price_type": "RANGE_REQUIRES_INSPECTION",
                "min_price_inr": min_inr,
                "max_price_inr": max_inr,
                "negotiable": bool(raw_item.get("negotiable", False)),
            }
            price_entry: dict[str, Any] = {
                "price_type": "RANGE_REQUIRES_INSPECTION",
                "negotiable": item_doc["negotiable"],
                "min": min_inr,
                "max": max_inr,
            }
        else:
            try:
                exact_inr = max(0, int(raw_item.get("price_inr", 0)))
            except (TypeError, ValueError):
                raise FactGraphBuildError(f"Price for '{name}' must be a whole number in rupees.") from None
            item_doc = {
                "item_id": item_id,
                "name": name,
                "synonyms": synonyms,
                "price_type": "FIXED",
                "exact_price_inr": exact_inr,
                "negotiable": bool(raw_item.get("negotiable", False)),
            }
            price_entry = {
                "price_type": "FIXED",
                "negotiable": item_doc["negotiable"],
                "exact": exact_inr,
            }
        if duration_mins is not None:
            item_doc["duration_mins"] = duration_mins
            price_entry["duration_mins"] = duration_mins
        catalog_items.append(item_doc)
        entity_price_map[item_id] = price_entry
        item_lexicon[item_id] = [name, *(s for s in synonyms if s != name)]

    bargaining_policy = str(payload.get("bargaining_policy") or "ZERO_DISCOUNT")
    if bargaining_policy not in ("ZERO_DISCOUNT", "ALLOW_UP_TO_X_PCT"):
        bargaining_policy = "ZERO_DISCOUNT"
    max_discount_pct = 0
    if bargaining_policy == "ALLOW_UP_TO_X_PCT":
        try:
            max_discount_pct = max(0, min(50, int(payload.get("max_discount_pct", 0))))
        except (TypeError, ValueError):
            max_discount_pct = 0
        if max_discount_pct == 0:
            bargaining_policy = "ZERO_DISCOUNT"

    used_policy_keys: set[str] = set()
    policy_claims: dict[str, Any] = {"max_discount_pct": max_discount_pct}
    fact_map: dict[str, Any] = {
        "FACT.address": {
            "fact_type": "ADDRESS",
            "value": f"{line1}, {city}, {state} {pincode}",
        },
        "FACT.callback_sla_minutes": {
            "fact_type": "DURATION_MINUTES",
            "value": max(5, min(1440, int(payload.get("callback_sla_minutes") or 60))),
        },
    }
    raw_phone = str(payload.get("business_phone") or "").strip()
    if raw_phone:
        digits = re.sub(r"[\s\-()]", "", raw_phone)
        if len(digits) == 10 and digits.isdigit():
            digits = f"+91{digits}"
        elif len(digits) == 12 and digits.startswith("91") and digits.isdigit():
            digits = f"+{digits}"
        if _E164_RE.match(digits):
            fact_map["FACT.business_phone"] = {"fact_type": "PHONE", "value": digits}

    for lang, line in _DEFAULT_REFUSAL.items():
        fact_map[f"FACT.say_discount_refusal_{_LANG_SUFFIX[lang]}"] = {"fact_type": "TEXT", "value": line}

    offers = _normalize_offers(payload.get("offers"))
    if offers:
        fact_map["FACT.active_offers"] = {
            "fact_type": "TEXT",
            "value": json.dumps(offers, ensure_ascii=False),
        }

    for idx, raw_pol in enumerate(payload.get("policies") or (), start=1):
        if not isinstance(raw_pol, Mapping):
            continue
        raw_key = str(raw_pol.get("key") or raw_pol.get("label") or "").strip()
        if not raw_key:
            continue
        key = _make_policy_key(raw_key, idx, used_policy_keys)
        raw_val = raw_pol.get("value")
        if raw_val == "UNSPECIFIED_ESCALATE":
            policy_claims[key] = "UNSPECIFIED_ESCALATE"
            continue
        bool_val = bool(raw_val)
        policy_claims[key] = bool_val
        defaults = _default_policy_sentences(key, str(raw_pol.get("label") or raw_key), bool_val)
        custom_en = str(raw_pol.get("sentence_en") or "").strip()
        custom_te = str(raw_pol.get("sentence_te") or "").strip()
        custom_hi = str(raw_pol.get("sentence_hi") or "").strip()
        fact_map[f"FACT.say_{key}_en"] = {
            "fact_type": "TEXT",
            "value": _ensure_sentence(custom_en, language="en-IN") if custom_en else defaults["en-IN"],
        }
        fact_map[f"FACT.say_{key}_te"] = {
            "fact_type": "TEXT",
            "value": _ensure_sentence(custom_te, language="te-IN") if custom_te else defaults["te-IN"],
        }
        fact_map[f"FACT.say_{key}_hi"] = {
            "fact_type": "TEXT",
            "value": _ensure_sentence(custom_hi, language="hi-IN") if custom_hi else defaults["hi-IN"],
        }

    about_lines: list[str] = []
    for raw_line in payload.get("about_lines") or ():
        if not isinstance(raw_line, str):
            continue
        clean = _strip_digits(raw_line)
        if clean:
            about_lines.append(clean[:300])
    if not about_lines:
        about_lines = [
            f"{brand_name} answers customer enquiries in Telugu, Hindi, and English.",
            "Confirmed prices, timings, and policies are shared directly, "
            "and our team calls back on any open question.",
        ]

    raw_graph: dict[str, Any] = {
        "business_identity": {
            "legal_name": legal_name,
            "spoken_brand_name": brand_name,
            "category": category,
            "primary_language": primary_language,
            "supported_languages": list(_LANGUAGES),
            "ai_persona_name": persona_name,
            "honest_disclosure_enabled": True,
            "address": {
                "line1": line1,
                "city": city,
                "state": state,
                "pincode": pincode,
            },
        },
        "operating_hours": {
            "timezone": "Asia/Kolkata",
            "schedule": schedule,
            "holiday_overrides": [],
        },
        "verified_policy_claims": policy_claims,
        "catalog_and_pricing": catalog_items,
        "commercial_guardrails": {
            "bargaining_policy": bargaining_policy,
            "bargaining_refusal_script": dict(_DEFAULT_REFUSAL),
            "payment_methods_accepted": list(payload.get("payment_methods") or ["UPI", "NET_BANKING"]),
        },
        "unverified_query_protocol": {
            "action": "LOG_NEEDS_YOU_AND_PROMISE_CALLBACK",
            "callback_sla_minutes": fact_map["FACT.callback_sla_minutes"]["value"],
        },
    }
    try:
        validated = FactGraphV2.model_validate(raw_graph)
    except Exception as err:
        raise FactGraphBuildError(f"Invalid Fact-Graph details: {err}") from err

    canonical_json = validated.model_dump(mode="json", by_alias=True, exclude_none=True)
    hours_map = {
        "timezone": "Asia/Kolkata",
        "weekly": {day: [[w["open"], w["close"]] for w in schedule[day]] for day in _WEEKDAYS},
        "overrides": {},
    }
    prefix = _build_prompt_prefix(
        brand=brand_name,
        persona=persona_name,
        category=category,
        primary_language=primary_language,
        about_lines=about_lines,
        catalog_items=catalog_items,
        policies=policy_claims,
        has_phone="FACT.business_phone" in fact_map,
    )
    return CompiledFactBundle(
        canonical_json=canonical_json,
        entity_price_map=entity_price_map,
        policy_claim_map=dict(canonical_json["verified_policy_claims"]),
        hours_map=hours_map,
        fact_map=fact_map,
        item_lexicon=item_lexicon,
        bargaining_policy=bargaining_policy,
        max_discount_pct=max_discount_pct,
        compiled_prompt_prefix=prefix,
    )


def build_website_fact_graph(
    draft: ExtractedWebsiteDraft,
    *,
    legal_name: str,
    brand_name: str,
    industry_vertical: str,
    owner_mobile_e164: str | None = None,
    primary_language: str = "en-IN",
    extra_items: Sequence[Mapping[str, Any]] = (),
    extra_about: Sequence[str] = (),
    address: Mapping[str, Any] | None = None,
    schedule: Mapping[str, Any] | None = None,
) -> CompiledFactBundle:
    """Upgrade an ``ExtractedWebsiteDraft`` into a full ``FactGraphV2`` bundle for live voice calls."""
    items: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for label, raw_price in draft.entity_price_map.items():
        match = _PRICE_DIGITS_RE.search(str(raw_price))
        if not match:
            continue
        rupees = int(match.group(1).replace(",", ""))
        norm = " ".join(label.lower().split())
        seen_names.add(norm)
        items.append({"name": label, "price_inr": rupees, "synonyms": [label.lower()]})

    for raw_extra in extra_items:
        extra_name = " ".join(str(raw_extra.get("name") or "").split())
        if not extra_name or extra_name.lower() in seen_names:
            continue
        seen_names.add(extra_name.lower())
        items.append(dict(raw_extra))

    about = [
        _strip_digits(line)
        for line in (draft.canonical_json.get("highlights") or ())
        if isinstance(line, str) and _strip_digits(line)
    ][:10]
    for extra_line in extra_about:
        clean = _strip_digits(str(extra_line))
        if clean and clean not in about and len(about) < 12:
            about.append(clean)

    phones = draft.canonical_json.get("phones") or []
    business_phone = str(phones[0]) if phones else (owner_mobile_e164 or "")
    lang = primary_language if primary_language in _LANGUAGES else "en-IN"
    manual_payload: dict[str, Any] = {
        "legal_name": legal_name,
        "brand_name": brand_name,
        "industry_vertical": industry_vertical,
        "persona_name": "Sri",
        "primary_language": lang,
        "business_phone": business_phone,
        "items": items,
        "about_lines": about,
    }
    if address:
        manual_payload["address"] = dict(address)
    if schedule:
        manual_payload["schedule"] = dict(schedule)
    return build_manual_fact_graph(manual_payload)


# ---------------------------------------------------------------------------
# An owner's answer to a Needs you question, kept as a policy the next call can say
# ---------------------------------------------------------------------------

#: Escalations that hold a caller's question. The others are alerts (a refused call, a low wallet).
QUESTION_CATEGORIES: frozenset[str] = frozenset({"UNVERIFIED_QUESTION", "MODEL_DID_NOT_ANSWER"})

_ANSWER_LIMIT = 300  # A TEXT fact holds at most 300 characters.
_TOPIC_WORD_LIMIT = 3
_CURLY_APOSTROPHE = "\u2019"
_TELUGU_RE = re.compile(r"[\u0C00-\u0C7F]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD_RE = re.compile(r"[a-z]+(?:'[a-z]+)*")
_CLAUSE_RE = re.compile(r"[,.;:!?।|]+|\s(?:but|however|except|although|though|lekin|magar|kani|kaani)\s")
# Spaces, quotes, brackets and dashes, curly and en or em ones included.
_TOKEN_SPLIT_RE = re.compile('[\\s"\u201c\u201d()\\[\\]\u2013\u2014-]+')

_REASON_EMPTY = "The answer is empty."
_REASON_NUMBER = (
    "It has a number in it. Prices, timings and other numbers are only said from your business "
    "knowledge, so add them there."
)
_REASON_HOURS = (
    "It is about opening days or hours. Set those in your business knowledge, so every call says the same."
)
_REASON_SCRIPT = "Write the answer in English, Telugu or Hindi, in one script."
_REASON_LONG = f"It is longer than {_ANSWER_LIMIT} characters. Keep a saved answer to one or two sentences."
_REASON_TOPIC = (
    "It is not clear what topic this answers. Name the topic in English letters, or add the answer "
    "to your business knowledge as a policy."
)
_REASON_TOPIC_LETTERS = "Name the topic in English letters, for example: gift vouchers."
_REASON_FORMAT = (
    "Your business knowledge could not be updated from here. Add this answer in Business knowledge instead."
)

# Mostly the call-time verifier's own negation words (pipeline/restricted_lexicon.py), so the yes
# or no saved here is the one the verifier reads in the owner's sentence.
_NEGATION_WORDS = frozenset(
    (
        "no",
        "not",
        "never",
        "don't",
        "dont",
        "doesn't",
        "doesnt",
        "isn't",
        "isnt",
        "aren't",
        "arent",
        "can't",
        "cant",
        "cannot",
        "won't",
        "wont",
        "wouldn't",
        "wouldnt",
        "didn't",
        "didnt",
        "hasn't",
        "hasnt",
        "haven't",
        "havent",
        "without",
        "neither",
        "nor",
        "none",
        "unavailable",
        "లేదు",
        "లేవు",
        "లేను",
        "లేము",
        "కాదు",
        "కాదండి",
        "కాదండీ",
        "లేదండి",
        "లేదండీ",
        "లేవండి",
        "లేవండీ",
        "వద్దు",
        "ఉండదు",
        "ఉండవు",
        "ఉండదండి",
        "లేకుండా",
        "కుదరదు",
        "రాదు",
        "అవ్వదు",
        "చేయము",
        "చేయం",
        "ఇవ్వము",
        "ఇవ్వం",
        "తీసుకోము",
        "తీసుకోం",
        "అంగీకరించము",
        "ఇవ్వబడదు",
        "ledu",
        "ledhu",
        "levu",
        "lenu",
        "lemu",
        "kaadu",
        "kadu",
        "kaadandi",
        "kadandi",
        "ledandi",
        "ledhandi",
        "levandi",
        "vaddu",
        "undadu",
        "undavu",
        "lekunda",
        "kudaradu",
        "raadu",
        "avvadu",
        "cheyamu",
        "cheyam",
        "ivvamu",
        "ivvam",
        "teesukomu",
        "teesukom",
        "ivvabadadu",
        "angeekarinchamu",
        "నో",
        "नो",
        "नहीं",
        "नही",
        "मत",
        "बिना",
        "nahi",
        "nahin",
        "nai",
        "nahee",
        "mat",
        "bina",
    )
)
_NEGATION_SUFFIXES = ("లేదు", "లేవు", "లేము", "లేను", "కూడదు", "ledu", "levu", "lemu")
# "It is fine" words that end like a negation, and the words whose negation is a yes ("no problem").
_FINE_WORDS = frozenset(("పర్వాలేదు", "ఫర్వాలేదు", "parvaledu", "paravaledu", "paravaaledu", "farvaledu"))
_PROBLEM_WORDS = frozenset(
    (
        "problem",
        "problems",
        "issue",
        "issues",
        "worry",
        "worries",
        "tension",
        "dikkat",
        "samasya",
        "pareshani",
        "ఇబ్బంది",
        "సమస్య",
        "दिक्कत",
        "समस्या",
        "परेशानी",
    )
)
# A clause made only of these says nothing yet ("Sorry," or "Thank you,"): the next clause answers.
_FILLER_WORDS = frozenset(
    (
        "sorry",
        "ok",
        "okay",
        "hello",
        "hi",
        "well",
        "actually",
        "unfortunately",
        "sir",
        "madam",
        "maam",
        "ji",
        "jee",
        "andi",
        "garu",
        "dear",
        "hmm",
        "so",
        "thanks",
        "thank",
        "you",
        "please",
        "kindly",
        "namaste",
        "namaskaram",
        "నమస్కారం",
        "నమస్తే",
        "క్షమించండి",
        "नमस्ते",
        "सॉरी",
    )
)
# Numbers in words: the verifier blocks a number no fact backs, so such an answer cannot be said.
_NUMBER_WORDS = frozenset(
    (
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "hundreds",
        "thousand",
        "thousands",
        "lakh",
        "lakhs",
        "crore",
        "crores",
        "dozen",
    )
)
# Opening days and hours belong in hours_map, which template HOURS_DAY speaks.
_HOURS_WORDS = frozenset(
    (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
        "mondays",
        "tuesdays",
        "wednesdays",
        "thursdays",
        "fridays",
        "saturdays",
        "sundays",
        "weekday",
        "weekdays",
        "weekend",
        "weekends",
        "timing",
        "timings",
        "hours",
        "o'clock",
        "oclock",
        "morning",
        "mornings",
        "afternoon",
        "afternoons",
        "evening",
        "evenings",
        "night",
        "nights",
        "noon",
        "midnight",
        "holiday",
        "holidays",
    )
)
_HOURS_TEXT = (
    "ఆదివారం",
    "సోమవారం",
    "మంగళవారం",
    "బుధవారం",
    "గురువారం",
    "శుక్రవారం",
    "శనివారం",
    "ఉదయం",
    "సాయంత్రం",
    "రాత్రి",
    "మధ్యాహ్నం",
    "रविवार",
    "सोमवार",
    "मंगलवार",
    "बुधवार",
    "गुरुवार",
    "शुक्रवार",
    "शनिवार",
    "सुबह",
    "शाम",
    "रात",
    "दोपहर",
)
# Words that never name a topic. A policy key's longer words become words the agent may only say
# through template POLICY, so an everyday word in a key would block ordinary sentences on calls.
_STOP_WORDS = frozenset(
    (
        # English.
        "a",
        "an",
        "the",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "am",
        "do",
        "does",
        "did",
        "done",
        "doing",
        "can",
        "could",
        "will",
        "would",
        "shall",
        "should",
        "may",
        "might",
        "must",
        "have",
        "has",
        "had",
        "having",
        "me",
        "my",
        "we",
        "us",
        "our",
        "ours",
        "you",
        "your",
        "yours",
        "he",
        "him",
        "his",
        "she",
        "her",
        "it",
        "its",
        "they",
        "them",
        "their",
        "this",
        "that",
        "these",
        "those",
        "there",
        "here",
        "what",
        "which",
        "who",
        "whom",
        "whose",
        "when",
        "where",
        "why",
        "how",
        "if",
        "then",
        "else",
        "than",
        "so",
        "too",
        "very",
        "just",
        "only",
        "also",
        "any",
        "anything",
        "some",
        "something",
        "all",
        "each",
        "every",
        "both",
        "either",
        "or",
        "and",
        "but",
        "of",
        "in",
        "on",
        "at",
        "to",
        "for",
        "from",
        "by",
        "with",
        "about",
        "into",
        "onto",
        "over",
        "under",
        "up",
        "down",
        "out",
        "off",
        "as",
        "like",
        "please",
        "pls",
        "plz",
        "hi",
        "hello",
        "sir",
        "madam",
        "maam",
        "ok",
        "okay",
        "yes",
        "no",
        "not",
        "ya",
        "yeah",
        "get",
        "gets",
        "got",
        "give",
        "gives",
        "given",
        "take",
        "takes",
        "taken",
        "provide",
        "provides",
        "offer",
        "offers",
        "sell",
        "sells",
        "buy",
        "buys",
        "accept",
        "accepts",
        "allow",
        "allows",
        "tell",
        "know",
        "want",
        "wanted",
        "need",
        "needed",
        "needs",
        "ask",
        "asking",
        "asked",
        "say",
        "said",
        "let",
        "make",
        "makes",
        "see",
        "look",
        "looking",
        "come",
        "coming",
        "go",
        "going",
        "call",
        "calling",
        "called",
        "number",
        "much",
        "many",
        "more",
        "most",
        "less",
        "other",
        "another",
        "same",
        "such",
        "own",
        "now",
        "today",
        "tomorrow",
        "yesterday",
        "still",
        "already",
        "again",
        "ever",
        "really",
        "actually",
        "possible",
        "kindly",
        "thanks",
        "thank",
        "regarding",
        "available",
        "someone",
        "anyone",
        "people",
        "guys",
        "team",
        "business",
        "shop",
        "store",
        "place",
        "time",
        "times",
        "way",
        "thing",
        "things",
        "kind",
        "type",
        "sort",
        "price",
        "prices",
        "cost",
        "costs",
        "rate",
        "rates",
        "rupees",
        "amount",
        "there's",
        "able",
        "sure",
        "good",
        "fine",
        "one",
        "new",
        "order",
        "orders",
        "help",
        # Hindi, in Roman letters.
        "aap",
        "aapka",
        "aapke",
        "aapki",
        "ap",
        "hum",
        "hamara",
        "hamare",
        "hamari",
        "main",
        "mai",
        "mera",
        "meri",
        "mere",
        "tum",
        "yeh",
        "ye",
        "woh",
        "wo",
        "vo",
        "hai",
        "hain",
        "ho",
        "hoga",
        "hogi",
        "honge",
        "tha",
        "thi",
        "kya",
        "kyu",
        "kyun",
        "kaise",
        "kaisa",
        "kitna",
        "kitne",
        "kitni",
        "kab",
        "kahan",
        "kaun",
        "kon",
        "mein",
        "me",
        "ka",
        "ki",
        "ke",
        "ko",
        "se",
        "par",
        "pe",
        "bhi",
        "toh",
        "na",
        "nahi",
        "nahin",
        "haan",
        "han",
        "ha",
        "ji",
        "jee",
        "aur",
        "lekin",
        "magar",
        "log",
        "sab",
        "kuch",
        "koi",
        "karte",
        "karta",
        "karti",
        "karna",
        "karo",
        "kar",
        "kare",
        "karenge",
        "sakte",
        "sakta",
        "sakti",
        "milta",
        "milti",
        "milte",
        "milega",
        "milegi",
        "milenge",
        "dete",
        "deta",
        "deti",
        "dena",
        "denge",
        "lete",
        "leta",
        "leti",
        "lena",
        "chahiye",
        "chaiye",
        "hota",
        "hoti",
        "hote",
        "raha",
        "rahe",
        "rahi",
        "abhi",
        "aaj",
        "kal",
        "wala",
        "wali",
        "wale",
        "bata",
        "batao",
        "bataiye",
        "bhai",
        "didi",
        # Telugu, in Roman letters.
        "meeru",
        "miru",
        "mee",
        "mi",
        "memu",
        "maa",
        "ma",
        "nenu",
        "naa",
        "mana",
        "adi",
        "idi",
        "ee",
        "aa",
        "emi",
        "emiti",
        "enti",
        "ela",
        "elaa",
        "entha",
        "enta",
        "ekkada",
        "eppudu",
        "evaru",
        "enduku",
        "unda",
        "undha",
        "undi",
        "unnaya",
        "unnayi",
        "unnara",
        "unnaru",
        "ledu",
        "levu",
        "kaadu",
        "avunu",
        "aunu",
        "andi",
        "andee",
        "garu",
        "ga",
        "gaa",
        "kuda",
        "kooda",
        "kavali",
        "kaavali",
        "cheyyandi",
        "cheyandi",
        "chestara",
        "chestaru",
        "chesthara",
        "istara",
        "isthara",
        "istaru",
        "ivvandi",
        "ivvagalara",
        "teesukuntara",
        "teesukuntaru",
        "cheppandi",
        "cheppu",
        "chepandi",
        "ante",
        "anna",
        "akka",
        "bro",
    )
)


class OwnerAnswerRejected(FactGraphBuildError):
    """The owner's answer cannot be kept as a fact. The message says why, in the owner's terms."""


@dataclass(frozen=True, slots=True)
class OwnerAnswerFact:
    """The next Fact-Graph version, with the owner's answer as the policy ``policy_key``."""

    bundle: CompiledFactBundle
    policy_key: str
    value: bool
    languages: tuple[str, ...]
    replaced: bool  # an existing policy was updated rather than a new one added


def _answer_languages(text: str) -> tuple[str, ...] | None:
    """The call languages the answer can be said in, or None when its script is not one of ours."""
    telugu = _TELUGU_RE.search(text) is not None
    hindi = _DEVANAGARI_RE.search(text) is not None
    foreign = any(
        ch.isalpha() and not ch.isascii() and not _TELUGU_RE.match(ch) and not _DEVANAGARI_RE.match(ch)
        for ch in text
    )
    if foreign or (telugu and hindi):
        return None
    if telugu:
        return ("te-IN",)
    if hindi:
        return ("hi-IN",)
    # English, or Telugu and Hindi written in Roman letters: the same sentence for every call language.
    return _LANGUAGES


def _says_no(text: str) -> bool:
    """Whether the answer is a no: a negation in its first clause that says anything."""
    lowered = text.lower().replace(_CURLY_APOSTROPHE, "'")
    for clause in _CLAUSE_RE.split(f" {lowered} "):
        tokens = [token.strip("'") for token in _TOKEN_SPLIT_RE.split(clause) if token.strip("'")]
        if not tokens or all(token in _FILLER_WORDS for token in tokens):
            continue
        for index, token in enumerate(tokens):
            if token in _FINE_WORDS or not (token in _NEGATION_WORDS or token.endswith(_NEGATION_SUFFIXES)):
                continue
            neighbours = tokens[max(0, index - 1) : index] + tokens[index + 1 : index + 2]
            if not any(word in _PROBLEM_WORDS for word in neighbours):
                return True
        return False
    return False


def _topic_words(text: str, skip: frozenset[str]) -> list[str]:
    """The words of ``text`` that can name a topic, in order and without repeats."""
    words: list[str] = []
    for word in _LATIN_WORD_RE.findall(text.lower().replace(_CURLY_APOSTROPHE, "'")):
        if "'" in word or len(word) < 2 or word in _STOP_WORDS or word in skip or word in words:
            continue
        words.append(word)
    return words


def _business_words(active: Mapping[str, Any]) -> frozenset[str]:
    """Words of the business's own names and items, which the agent must stay free to say."""
    texts: list[str] = []
    canonical = active.get("canonical_json")
    identity = canonical.get("business_identity") if isinstance(canonical, Mapping) else None
    if isinstance(identity, Mapping):
        names = ("legal_name", "spoken_brand_name", "ai_persona_name", "category")
        texts += [str(identity.get(field) or "") for field in names]
    lexicon = active.get("item_lexicon")
    if isinstance(lexicon, Mapping):
        for phrases in lexicon.values():
            if isinstance(phrases, Sequence) and not isinstance(phrases, str):
                texts += [str(phrase) for phrase in phrases]
    return frozenset(word for text in texts for word in re.findall(r"[a-z]+", text.lower()))


def add_owner_answer(
    active: Mapping[str, Any], *, question: str, answer: str, topic: str | None = None
) -> OwnerAnswerFact:
    """The ACTIVE Fact-Graph with the owner's answer added as a verified yes or no policy.

    ``active`` holds the ACTIVE row's columns, with its JSON decoded. The answer is kept word for
    word as the policy's sentence (``FACT.say_<key>_<language>``), so the next call says exactly
    what the owner wrote, through template POLICY, and the zero-guess verifier still checks it.
    The policy is named from the caller's question, or from ``topic`` when the owner names it;
    a policy of exactly that name is updated. Every other column is copied unchanged.

    Raises ``OwnerAnswerRejected`` when the answer cannot be said safely that way.
    """
    text = " ".join(str(answer).replace("{", " ").replace("}", " ").split())
    if not text:
        raise OwnerAnswerRejected(_REASON_EMPTY)
    latin_words = set(_LATIN_WORD_RE.findall(text.lower().replace(_CURLY_APOSTROPHE, "'")))
    if any(ch.isdigit() for ch in text) or latin_words & _NUMBER_WORDS:
        raise OwnerAnswerRejected(_REASON_NUMBER)
    if latin_words & _HOURS_WORDS or any(word in text for word in _HOURS_TEXT):
        raise OwnerAnswerRejected(_REASON_HOURS)
    languages = _answer_languages(text)
    if languages is None:
        raise OwnerAnswerRejected(_REASON_SCRIPT)
    full_stop = "।" if languages == ("hi-IN",) else "."
    sentence = text if text.endswith((".", "!", "?", "।")) else text + full_stop
    if len(sentence) > _ANSWER_LIMIT:
        raise OwnerAnswerRejected(_REASON_LONG)
    value = not _says_no(text)

    policy_map = active.get("policy_claim_map")
    fact_map = active.get("fact_map")
    canonical = active.get("canonical_json")
    prefix = active.get("compiled_prompt_prefix")
    if (
        not isinstance(policy_map, Mapping)
        or not isinstance(fact_map, Mapping)
        or not isinstance(canonical, Mapping)
        or not isinstance(prefix, str)
        or _POLICIES_HEADER not in prefix.split("\n")
    ):
        raise OwnerAnswerRejected(_REASON_FORMAT)

    if topic is not None and topic.strip():
        words = _topic_words(topic, frozenset())
        if not words:
            raise OwnerAnswerRejected(_REASON_TOPIC_LETTERS)
    else:
        # From the question only: an answer has more words than its topic, and every longer word
        # of a policy key becomes one the agent may only say through template POLICY.
        words = _topic_words(question, _business_words(active))
    if not words:
        raise OwnerAnswerRejected(_REASON_TOPIC)
    words = words[:_TOPIC_WORD_LIMIT]
    existing = next(
        (
            key
            for key in sorted(policy_map)
            if key != "max_discount_pct"
            and not key.endswith("_details")
            and set(key.split("_")) == set(words)
        ),
        None,
    )
    key = existing or _make_policy_key("_".join(words), 0, {*policy_map, "discount_refusal"})
    previous = policy_map.get(key)

    new_policy_map = dict(policy_map)
    new_policy_map[key] = value
    new_fact_map = dict(fact_map)
    if not (isinstance(previous, bool) and previous == value):
        # The yes or no changed, so no earlier sentence for this policy may be said again.
        for lang in _LANGUAGES:
            new_fact_map.pop(f"FACT.say_{key}_{_LANG_SUFFIX[lang]}", None)
    for lang in languages:
        new_fact_map[f"FACT.say_{key}_{_LANG_SUFFIX[lang]}"] = {"fact_type": "TEXT", "value": sentence}

    graph = copy.deepcopy(dict(canonical))
    claims = dict(graph.get("verified_policy_claims") or {})
    claims[key] = value
    graph["verified_policy_claims"] = claims
    try:
        validated = FactGraphV2.model_validate(graph)
    except Exception as err:
        raise OwnerAnswerRejected(_REASON_FORMAT) from err

    lines = prefix.split("\n")
    start = lines.index(_POLICIES_HEADER) + 1
    end = start
    while end < len(lines) and lines[end].startswith("- "):
        end += 1
    bundle = CompiledFactBundle(
        canonical_json=validated.model_dump(mode="json", by_alias=True, exclude_none=True),
        entity_price_map=dict(active.get("entity_price_map") or {}),
        policy_claim_map=new_policy_map,
        hours_map=dict(active.get("hours_map") or {}),
        fact_map=new_fact_map,
        item_lexicon=dict(active.get("item_lexicon") or {}),
        bargaining_policy=str(active.get("strict_bargaining_policy") or "ZERO_DISCOUNT"),
        max_discount_pct=int(active.get("max_discount_pct") or 0),
        compiled_prompt_prefix="\n".join([*lines[:start], *_policy_lines(new_policy_map), *lines[end:]]),
    )
    return OwnerAnswerFact(bundle, key, value, languages, replaced=existing is not None)
