"""FactGraphV2 & compiled-maps.v2 compiler for Customer Portal manual & URL onboarding.

Every Fact-Graph stored in ``tenant_fact_graphs`` must match the exact shape read by
``apps/voice-orchestrator/tenant_facts.py`` and ``pipeline.answer_templates.TemplateData``:
validated against ``FactGraphV2`` and carrying ``entity_price_map``, ``policy_claim_map``,
``hours_map``, ``fact_map``, ``item_lexicon``, and ``compiled_prompt_prefix``.
"""

from __future__ import annotations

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
    lines += ["", "POLICIES (template POLICY with the policy_key)"]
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
    lines += ["", "OTHER TEMPLATES"]
    lines.append("- HOURS_DAY with day (today, tomorrow, mon to sun, or a date) and OPEN_NOW: opening hours")
    lines.append("- ADDRESS: where the business is")
    if has_phone:
        lines.append("- PHONE: the number to reach a person")
    lines.append("- DISCOUNT_REFUSAL: when the caller asks for a lower price")
    lines.append("- ESCALATION: anything you cannot answer from this page")
    return "\n".join(lines) + "\n"


def manual_form_source(canonical_json: Any, compiled_prompt_prefix: Any) -> dict[str, Any]:
    """What the portal's facts form needs to show a saved fact list back to its owner.

    The form saves a whole new version each time, so anything it cannot show again would be
    replaced by a blank or a default on the next save. The assistant's name, the language and
    the address come from the stored document, and the "about" lines from the prompt page, the
    only place they are kept.
    """
    document = canonical_json if isinstance(canonical_json, Mapping) else {}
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
    return {
        "persona_name": str(identity.get("ai_persona_name") or ""),
        "primary_language": str(identity.get("primary_language") or ""),
        "address": {key: str(address.get(key) or "") for key in ("line1", "city", "state", "pincode")},
        "about_lines": about_lines,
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
