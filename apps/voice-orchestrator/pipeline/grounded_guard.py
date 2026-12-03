"""Grounded Business Brief builder and targeted commercial fact guard.

Provides natural conversational AI responses with zero hallucination on commercial facts
(prices, active offers/discounts, and phone numbers) without blocking everyday human phrasing
such as "one minute", "this evening", "free trial", or "we offer".
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from pipeline.answer_templates import TemplateData

_FOLLOWUP_MARKER: Final = "[NEEDS_OWNER_FOLLOWUP]"
_WEEKDAY_LABELS: Final[tuple[tuple[str, str], ...]] = (
    ("mon", "Mon"),
    ("tue", "Tue"),
    ("wed", "Wed"),
    ("thu", "Thu"),
    ("fri", "Fri"),
    ("sat", "Sat"),
    ("sun", "Sun"),
)

# Abbreviations that should not trigger sentence splitting on their trailing period.
_NO_SPLIT_ABBREVS: Final = frozenset(
    {"rs", "dr", "mr", "mrs", "ms", "prof", "st", "no", "vs", "etc", "approx"}
)

# Currency / price cues (prefix or suffix)
_PRICE_PREFIX_RE: Final = re.compile(
    r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)
_PRICE_SUFFIX_RE: Final = re.compile(
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:/-|rupees?|rs\.?|inr|రూపాయలు|రూపాయల|रुपये|रुपए|rupaye)\b",
    re.IGNORECASE,
)
_RATE_SUFFIX_RE: Final = re.compile(
    r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(?:/\s*(?:min|minute|hr|hour|month|mo|day|visit|session|call|pulse)"
    r"|per\s+(?:min|minute|hour|month|day|visit|session|call|pulse))\b",
    re.IGNORECASE,
)
_RANGE_CURRENCY_RE: Final = re.compile(
    r"([0-9][0-9,]*)\s*(?:-|\u2013|to|నుంచి|से)\s*([0-9][0-9,]*)\s*"
    r"(?:rupees?|rs\.?|inr|రూపాయలు|రూపాయల|रुपये|रुपए)\b",
    re.IGNORECASE,
)

# Discount / promo percentage checks
_PCT_RE: Final = re.compile(r"([0-9]{1,3})\s*(?:%|percent|శాతం|प्रतिशत)", re.IGNORECASE)
_DISCOUNT_CUE_RE: Final = re.compile(
    r"\b(?:discount|off|cashback|offer|promo|deal|concession|rebate)\b"
    r"|(?:తగ్గింపు|డిస్కౌంట్|ఆఫర్|రాయితీ|छूट|डिस्काउंट|ऑफर)",
    re.IGNORECASE,
)
_TAX_ONLY_CUE_RE: Final = re.compile(r"\b(?:gst|tax)\b|(?:జిఎస్టి|जीएसटी)", re.IGNORECASE)

# Indian 10-digit phone numbers (contiguous, hyphenated, or spaced digit-by-digit)
_PHONE_RE: Final = re.compile(
    r"(?<!\d)(?:\+?91[\s-]?)?([6-9](?:[\s-]?\d){9})(?!\d)"
)
_ALL_INTS_RE: Final = re.compile(r"[0-9][0-9,]*")


@dataclass(frozen=True, slots=True)
class GuardVerdict:
    """Result of checking a spoken conversational clause against verified commercial facts."""

    passed: bool
    reason: str | None = None
    detail: str | None = None


def _national_10(digits: str) -> str | None:
    only = "".join(ch for ch in digits if ch.isdigit())
    if len(only) >= 10:
        tail = only[-10:]
        if tail[0] in {"6", "7", "8", "9"}:
            return tail
    return None


def _parse_int_token(raw: str) -> int | None:
    cleaned = raw.replace(",", "").strip()
    if "." in cleaned:
        cleaned = cleaned.split(".", 1)[0]
    if not cleaned.isdigit():
        return None
    return int(cleaned)


def _format_clock_12h(clock: str) -> str:
    if ":" not in clock:
        return clock
    hh, mm = clock.split(":", 1)
    if not (hh.isdigit() and mm.isdigit()):
        return clock
    hour = int(hh)
    minute = int(mm)
    suffix = "AM" if hour < 12 else "PM"
    hour12 = hour % 12 or 12
    return f"{hour12}:{minute:02d} {suffix}" if minute else f"{hour12} {suffix}"


def _extract_about_lines(prompt_prefix: str) -> list[str]:
    lines: list[str] = []
    in_about = False
    for line in (prompt_prefix or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("ABOUT"):
            in_about = True
            continue
        if in_about:
            if stripped.startswith("- "):
                item = stripped[2:].strip()
                if item:
                    lines.append(item)
            elif stripped == "":
                continue
            else:
                break
    return lines


def _extract_offers_from_data(
    data: TemplateData, active_offers: Sequence[Mapping[str, Any]] = ()
) -> list[Mapping[str, Any]]:
    offers: list[Mapping[str, Any]] = [o for o in active_offers if isinstance(o, Mapping)]
    raw_fact = data.fact("FACT.active_offers", "TEXT")
    if isinstance(raw_fact, str) and raw_fact.strip():
        offers.append({"title": "Active Offer", "details": raw_fact.strip()})
    fact_entry = data.document.get("fact_map", {}).get("FACT.active_offers")
    if isinstance(fact_entry, Mapping):
        val = fact_entry.get("value")
        if isinstance(val, list):
            for entry in val:
                if isinstance(entry, str) and entry.strip():
                    offers.append({"title": "Active Offer", "details": entry.strip()})
    return offers


def build_grounded_business_brief(
    data: TemplateData,
    *,
    brand: str,
    persona: str,
    primary_language: str,
    supported_languages: Sequence[str],
    prompt_prefix: str = "",
    active_offers: Sequence[Mapping[str, Any]] = (),
) -> str:
    """Compile the tenant's full verified business knowledge into a clear brief for the LLM."""
    doc = data.document
    lines: list[str] = [
        f"Business Name: {brand}",
        f"Your Persona Name: {persona}",
        f"Primary Language: {primary_language} | Supported: {', '.join(supported_languages)}",
    ]

    address = data.fact("FACT.address", "ADDRESS")
    if isinstance(address, str) and address.strip():
        lines.append(f"Address: {address.strip()}")

    phone = data.fact("FACT.business_phone", "PHONE")
    if isinstance(phone, str) and phone.strip():
        lines.append(f"Business Contact Phone: {phone.strip()}")

    sla = data.fact("FACT.callback_sla_minutes", "DURATION_MINUTES")
    if isinstance(sla, int) and not isinstance(sla, bool):
        lines.append(f"Human Callback SLA: within {sla} minutes")

    about_lines = _extract_about_lines(prompt_prefix)
    if about_lines:
        lines.append("")
        lines.append("BUSINESS OVERVIEW:")
        lines.extend(f"- {item}" for item in about_lines)

    # Services, prices, durations, and add-ons
    prices = doc.get("entity_price_map") or {}
    lexicon = doc.get("item_lexicon") or {}
    if prices:
        lines.append("")
        lines.append("VERIFIED SERVICES & PRICING (INR):")
        for item_id, entry in prices.items():
            if not isinstance(entry, Mapping):
                continue
            names = [str(n) for n in (lexicon.get(item_id) or [item_id]) if str(n).strip()]
            primary_name = names[0] if names else item_id
            aliases = f" (also called: {', '.join(names[1:5])})" if len(names) > 1 else ""
            ptype = entry.get("price_type")
            if ptype == "FIXED":
                exact = entry.get("exact", 0)
                price_str = "Free / ₹0" if exact == 0 else f"₹{exact}"
            else:
                price_str = f"₹{entry.get('min', 0)} to ₹{entry.get('max', 0)}"
            dur = entry.get("duration_mins")
            dur_str = f", duration {dur} mins" if dur else ""
            lines.append(f"- {primary_name}{aliases}: {price_str}{dur_str}")
            extra = entry.get("extra") or {}
            if isinstance(extra, Mapping):
                for addon_id, addon_price in extra.items():
                    addon_names = lexicon.get(addon_id) or [addon_id]
                    lines.append(f"  - Add-on {addon_names[0]}: +₹{addon_price}")

    # Active offers & discount guardrails
    offers = _extract_offers_from_data(data, active_offers)
    bargaining = str(doc.get("bargaining_policy") or "ZERO_DISCOUNT")
    policy_map = doc.get("policy_claim_map") or {}
    max_disc = int(policy_map.get("max_discount_pct") or 0)
    lines.append("")
    lines.append("ACTIVE OFFERS & PRICING RULES:")
    if offers:
        for offer in offers:
            title = str(offer.get("title") or "Offer").strip()
            details = str(offer.get("details") or offer.get("description") or "").strip()
            valid = str(offer.get("valid_until") or "").strip()
            valid_note = f" (valid until {valid})" if valid else ""
            lines.append(f"- {title}: {details}{valid_note}".strip())
    if bargaining == "ZERO_DISCOUNT" and max_disc <= 0:
        if offers:
            lines.append("- Base prices are fixed; only mention the verified active offers listed above.")
        else:
            lines.append("- Pricing is fixed for everyone; no unapproved discounts or freebies exist.")
    elif max_disc > 0:
        lines.append(f"- Negotiable up to a maximum discount of {max_disc}%.")

    # Operating hours
    hours_map = doc.get("hours_map") or {}
    weekly = hours_map.get("weekly") or {}
    if weekly:
        lines.append("")
        lines.append("OPERATING HOURS (IST):")
        for day_key, day_label in _WEEKDAY_LABELS:
            wins = weekly.get(day_key) or []
            if not wins:
                lines.append(f"- {day_label}: Closed")
            else:
                fmt = ", ".join(
                    f"{_format_clock_12h(str(w[0]))} to {_format_clock_12h(str(w[1]))}"
                    for w in wins
                    if isinstance(w, Sequence) and len(w) >= 2
                )
                lines.append(f"- {day_label}: {fmt}")

    # Policies & extra facts
    fact_map = doc.get("fact_map") or {}
    policy_lines: list[str] = []
    for pkey, pval in sorted(policy_map.items()):
        if pkey == "max_discount_pct" or pkey.endswith("_details"):
            continue
        label = pkey.replace("_", " ")
        if pval is True:
            en_say = data.fact(f"FACT.say_{pkey}_en", "TEXT")
            detail = f" ({en_say})" if isinstance(en_say, str) and en_say.strip() else ""
            policy_lines.append(f"- {label}: Yes{detail}")
        elif pval is False:
            en_say = data.fact(f"FACT.say_{pkey}_en", "TEXT")
            detail = f" ({en_say})" if isinstance(en_say, str) and en_say.strip() else ""
            policy_lines.append(f"- {label}: No{detail}")
        else:
            policy_lines.append(f"- {label}: Not confirmed (offer team follow-up if asked)")
    if policy_lines:
        lines.append("")
        lines.append("VERIFIED POLICIES:")
        lines.extend(policy_lines)

    extra_fact_lines: list[str] = []
    for fkey, fentry in sorted(fact_map.items()):
        if not isinstance(fentry, Mapping):
            continue
        if fkey in {"FACT.address", "FACT.business_phone", "FACT.callback_sla_minutes", "FACT.active_offers"}:
            continue
        if fkey.startswith("FACT.say_"):
            continue
        short_name = fkey.removeprefix("FACT.").replace("_", " ")
        extra_fact_lines.append(f"- {short_name}: {fentry.get('value')}")
    if extra_fact_lines:
        lines.append("")
        lines.append("ADDITIONAL VERIFIED FACTS:")
        lines.extend(extra_fact_lines)

    return "\n".join(lines).strip()


def _collect_allowed_commercial_sets(
    data: TemplateData,
    *,
    allowed_tool_values: Sequence[str] = (),
    active_offers: Sequence[Mapping[str, Any]] = (),
) -> tuple[set[int], set[int], set[str], int, str]:
    doc = data.document
    allowed_prices: set[int] = set()
    allowed_pcts: set[int] = set()
    allowed_phones: set[str] = set()

    prices = doc.get("entity_price_map") or {}
    for entry in prices.values():
        if not isinstance(entry, Mapping):
            continue
        for key in ("exact", "min", "max"):
            val = entry.get(key)
            if isinstance(val, int) and not isinstance(val, bool):
                allowed_prices.add(val)
        extra = entry.get("extra") or {}
        if isinstance(extra, Mapping):
            for aval in extra.values():
                if isinstance(aval, int) and not isinstance(aval, bool):
                    allowed_prices.add(aval)

    fact_map = doc.get("fact_map") or {}
    for fkey, fentry in fact_map.items():
        if not isinstance(fentry, Mapping):
            continue
        ftype = fentry.get("fact_type")
        val = fentry.get("value")
        if ftype == "CURRENCY_INR" and isinstance(val, int) and not isinstance(val, bool):
            allowed_prices.add(val)
        if ftype == "PHONE" and isinstance(val, str):
            norm = _national_10(val)
            if norm:
                allowed_phones.add(norm)
        if fkey == "FACT.business_phone" and isinstance(val, str):
            norm = _national_10(val)
            if norm:
                allowed_phones.add(norm)

    offers = _extract_offers_from_data(data, active_offers)
    for offer in offers:
        blob = " ".join(str(offer.get(k) or "") for k in ("title", "details", "description", "code"))
        for m in _ALL_INTS_RE.findall(blob):
            parsed = _parse_int_token(m)
            if parsed is not None:
                allowed_prices.add(parsed)
                if 0 <= parsed <= 100:
                    allowed_pcts.add(parsed)

    for tval in allowed_tool_values:
        text = str(tval)
        for m in _ALL_INTS_RE.findall(text):
            parsed = _parse_int_token(m)
            if parsed is not None:
                allowed_prices.add(parsed)
                if 0 <= parsed <= 100:
                    allowed_pcts.add(parsed)
        for pm in _PHONE_RE.findall(text):
            norm = _national_10(pm)
            if norm:
                allowed_phones.add(norm)

    policy_map = doc.get("policy_claim_map") or {}
    max_disc = int(policy_map.get("max_discount_pct") or 0)
    if max_disc > 0:
        allowed_pcts.update(range(1, max_disc + 1))
    bargaining = str(doc.get("bargaining_policy") or "ZERO_DISCOUNT")
    return allowed_prices, allowed_pcts, allowed_phones, max_disc, bargaining


def check_grounded_clause(
    clause: str,
    data: TemplateData,
    *,
    allowed_tool_values: Sequence[str] = (),
    active_offers: Sequence[Mapping[str, Any]] = (),
    language: str = "en-IN",
) -> GuardVerdict:
    """Validate only commercial claims (prices, discount percentages, phone numbers) in prose."""
    del language
    text = clause.strip()
    if not text:
        return GuardVerdict(True)

    allowed_prices, allowed_pcts, allowed_phones, max_disc, bargaining = _collect_allowed_commercial_sets(
        data, allowed_tool_values=allowed_tool_values, active_offers=active_offers
    )

    # 1. Explicit currency / price / rate claims
    quoted_prices: list[int] = []
    for pattern in (_PRICE_PREFIX_RE, _PRICE_SUFFIX_RE, _RATE_SUFFIX_RE):
        for match in pattern.finditer(text):
            num = _parse_int_token(match.group(1))
            if num is not None:
                quoted_prices.append(num)
    for match in _RANGE_CURRENCY_RE.finditer(text):
        for grp in (1, 2):
            num = _parse_int_token(match.group(grp))
            if num is not None:
                quoted_prices.append(num)

    for amount in quoted_prices:
        if amount not in allowed_prices:
            return GuardVerdict(False, "UNVERIFIED_PRICE", f"unverified price {amount}")

    # 2. Discount / promotional percentage claims (skip pure GST/tax percentages)
    if _DISCOUNT_CUE_RE.search(text):
        for match in _PCT_RE.finditer(text):
            pct = int(match.group(1))
            # Check local window around percentage for GST-only mention
            start = max(0, match.start() - 25)
            end = min(len(text), match.end() + 25)
            local = text[start:end]
            if _TAX_ONLY_CUE_RE.search(local) and not _DISCOUNT_CUE_RE.search(local):
                continue
            if pct not in allowed_pcts and (bargaining == "ZERO_DISCOUNT" or pct > max_disc):
                return GuardVerdict(False, "UNVERIFIED_DISCOUNT", f"unverified discount {pct}%")

    # 3. Phone numbers (10-digit Indian mobile/landline numbers)
    for match in _PHONE_RE.finditer(text):
        norm = _national_10(match.group(1))
        if norm and norm not in allowed_phones:
            return GuardVerdict(False, "UNVERIFIED_PHONE", "unverified phone number")

    return GuardVerdict(True)


def extract_followup_marker(text: str) -> tuple[str, bool]:
    """Strip any internal ``[NEEDS_OWNER_FOLLOWUP]`` marker and report whether it was present."""
    if _FOLLOWUP_MARKER in text:
        cleaned = text.replace(_FOLLOWUP_MARKER, "").strip()
        return cleaned, True
    return text, False


def _is_non_breaking_period(text: str, dot_index: int) -> bool:
    if (
        0 < dot_index < len(text) - 1
        and text[dot_index - 1].isdigit()
        and text[dot_index + 1].isdigit()
    ):
        return True
    if dot_index > 0 and text[dot_index - 1] == ".":
        return True
    if dot_index + 1 < len(text) and text[dot_index + 1] == ".":
        return True
    # Extract preceding ASCII word token
    j = dot_index - 1
    while j >= 0 and text[j].isalpha():
        j -= 1
    word = text[j + 1 : dot_index].lower()
    return word in _NO_SPLIT_ABBREVS


def split_complete_sentences(buffer: str) -> tuple[list[str], str]:
    """Split a streaming text buffer into complete sentences plus the trailing incomplete remainder."""
    sentences: list[str] = []
    start = 0
    i = 0
    length = len(buffer)
    while i < length:
        ch = buffer[i]
        if ch == "\n":
            chunk = buffer[start:i].strip()
            if chunk:
                sentences.append(chunk)
            start = i + 1
        elif ch in {"?", "!", "।"} or (
            ch == "."
            and not _is_non_breaking_period(buffer, i)
            and i + 1 < length
            and (buffer[i + 1].isspace() or buffer[i + 1] in {'"', "'", ")"})
        ):
            chunk = buffer[start : i + 1].strip()
            if chunk:
                sentences.append(chunk)
            start = i + 1
        i += 1
    remainder = buffer[start:].lstrip() if sentences else buffer[start:]
    return sentences, remainder
