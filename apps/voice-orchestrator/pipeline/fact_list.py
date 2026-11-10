"""Reads a tenant's hand-written fact list and compiles it into what a call uses.

The fact list is one TOML file with three parts:

- `[tenant]`: the tenant's slug and industry.
- `[fact_graph]`: a Fact-Graph document (fact-graph.v2.json). Prices, policies and hours.
- `[facts]` and `[about]`: other typed facts that may be spoken, and descriptive lines the
  model may put in its own words. Descriptive lines carry no digits (FR-41).
- `[policy_answers]`: for each yes/no policy, the sentence that is spoken for "yes" and for
  "no", in every supported language (FR-41). Only the one matching the policy's value is
  stored. A number is written as a `{name}` slot naming a whole-number fact.

Compiling produces the verification maps (compiled-maps.v2.json) and the prompt prefix.
Nothing here talks to a database or a network: `load_fact_list.py` does the writing.
"""

from __future__ import annotations

import re
import tomllib
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from arohha_contracts.generated.fact_graph_v2 import FactGraphV2
from pipeline.answer_templates import (
    TemplateData,
    policy_answer_fact,
    refusal_fact,
    speak_answer,
)
from pipeline.zero_guess_verifier import (
    IST,
    CompiledMapsError,
    SessionFacts,
    VerifyContext,
)

# A value the founder still has to write. A file that contains it is never loaded.
PLACEHOLDER = "FOUNDER_TO_FILL"

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_SLUG_RE = re.compile(r"^[a-z][a-z0-9-]{1,78}[a-z0-9]$")
_FACT_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_FACT_TYPES = frozenset(
    {
        "CURRENCY_INR",
        "DURATION_MINUTES",
        "CLOCK_TIME",
        "DATE",
        "ADDRESS",
        "PHONE",
        "IDENTIFIER",
        "COUNT",
        "TEXT",
    }
)
# Derived from the Fact-Graph itself, so the file may not set them a second time.
_DERIVED_FACTS = frozenset({"address", "callback_sla_minutes"})
_TOP_LEVEL = frozenset({"tenant", "fact_graph", "facts", "about", "policy_answers"})
_SLOT_RE = re.compile(r"\{([^{}]*)\}")
_MAX_POLICY_KEY_FOR_ANSWER = 57  # "say_" + key + "_te" must fit a fact name
_MAX_ABOUT_LINES = 40
_MAX_ABOUT_CHARS = 300


class FactListError(ValueError):
    """The fact list cannot be loaded. `problems` holds one readable line per fault."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class TenantIdentity:
    slug: str
    legal_business_name: str
    spoken_brand_name: str
    industry_vertical: str


@dataclass(frozen=True)
class CompiledFactList:
    """Everything one `tenant_fact_graphs` row needs, already checked by the verifier's loader."""

    tenant: TenantIdentity
    canonical_json: dict[str, Any]
    entity_price_map: dict[str, Any]
    policy_claim_map: dict[str, Any]
    hours_map: dict[str, Any]
    fact_map: dict[str, Any]
    item_lexicon: dict[str, list[str]]
    bargaining_policy: str
    max_discount_pct: int
    prompt_prefix: str

    def maps_document(self, fact_graph_id: str, version_number: int) -> dict[str, Any]:
        """The compiled-maps.v2 document for a stored version."""
        return {
            "fact_graph_id": fact_graph_id,
            "version_number": version_number,
            "bargaining_policy": self.bargaining_policy,
            "entity_price_map": self.entity_price_map,
            "policy_claim_map": self.policy_claim_map,
            "hours_map": self.hours_map,
            "fact_map": self.fact_map,
            "item_lexicon": self.item_lexicon,
        }


def read_fact_list(path: Path) -> CompiledFactList:
    """Read and compile a fact list file, or raise FactListError naming every fault."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise FactListError([f"cannot read {path}: {error.strerror or error}"]) from None
    return compile_fact_list(text)


def compile_fact_list(text: str) -> CompiledFactList:
    """Compile fact list text, or raise FactListError naming every fault."""
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise FactListError([f"not valid TOML: {error}"]) from None

    problems: list[str] = []
    unfilled = sorted(_placeholder_paths(document, ""))
    if unfilled:
        raise FactListError([f"{where} is still {PLACEHOLDER}" for where in unfilled])
    unknown = sorted(document.keys() - _TOP_LEVEL)
    if unknown:
        problems.append(f"unknown sections: {', '.join(unknown)}")
    for section in ("tenant", "fact_graph"):
        if not isinstance(document.get(section), dict):
            problems.append(f"[{section}] is missing")
    if problems:
        raise FactListError(problems)

    try:
        graph = FactGraphV2.model_validate(document["fact_graph"])
    except ValidationError as error:
        for fault in error.errors(include_url=False, include_input=False, include_context=False):
            location = ".".join(str(part) for part in fault["loc"])
            problems.append(f"fact_graph.{location}: {fault['msg']}")
        raise FactListError(problems) from None

    tenant = _tenant_identity(document["tenant"], graph, problems)
    _check_graph(graph, problems)
    extra_facts = _extra_facts(document.get("facts", {}), problems)
    about = _about_lines(document.get("about", {}), problems)
    if problems or tenant is None:
        raise FactListError(problems)

    entity_price_map: dict[str, Any] = {}
    item_lexicon: dict[str, list[str]] = {}
    for item in graph.catalog_and_pricing:
        entry: dict[str, Any] = {"price_type": item.price_type, "negotiable": item.negotiable}
        if item.price_type == "FIXED":
            entry["exact"] = item.exact_price_inr
        else:
            entry["min"] = item.min_price_inr
            entry["max"] = item.max_price_inr
        if item.addons:
            entry["extra"] = {addon.addon_id: addon.price_inr for addon in item.addons}
            for addon in item.addons:
                item_lexicon[addon.addon_id] = _phrases(addon.name, addon.synonyms or [])
        if item.duration_mins is not None:
            entry["duration_mins"] = item.duration_mins
        entity_price_map[item.item_id] = entry
        item_lexicon[item.item_id] = _phrases(item.name, item.synonyms)

    hours = graph.operating_hours
    hours_map = {
        "timezone": hours.timezone,
        "weekly": {day: _windows(getattr(hours.schedule, day)) for day in _WEEKDAYS},
        "overrides": {
            override.date.isoformat(): _windows(override.windows) for override in hours.holiday_overrides
        },
    }

    address = graph.business_identity.address
    street = [address.line1, address.line2, address.landmark, address.city]
    fact_map: dict[str, Any] = {
        "FACT.address": {
            "fact_type": "ADDRESS",
            "value": ", ".join(part for part in street if part) + f", {address.state} {address.pincode}",
        },
        "FACT.callback_sla_minutes": {
            "fact_type": "DURATION_MINUTES",
            "value": graph.unverified_query_protocol.callback_sla_minutes,
        },
    }
    fact_map.update(extra_facts)
    for language, line in graph.commercial_guardrails.bargaining_refusal_script.items():
        if any(character.isdigit() for character in line):
            problems.append(f"bargaining_refusal_script.{language} has a digit")
        fact_map[refusal_fact(language)] = {"fact_type": "TEXT", "value": line}
    fact_map.update(
        _policy_answers(
            document.get("policy_answers", {}),
            graph.model_dump(mode="json")["verified_policy_claims"],
            languages=list(graph.business_identity.supported_languages),
            fact_map=fact_map,
            problems=problems,
        )
    )
    if problems:
        raise FactListError(problems)

    # The stored document is the validated one, in its JSON form (dates as text).
    canonical_json: dict[str, Any] = graph.model_dump(mode="json", by_alias=True, exclude_none=True)
    policy_claim_map: dict[str, Any] = dict(canonical_json["verified_policy_claims"])
    compiled = CompiledFactList(
        tenant=tenant,
        canonical_json=canonical_json,
        entity_price_map=entity_price_map,
        policy_claim_map=policy_claim_map,
        hours_map=hours_map,
        fact_map=fact_map,
        item_lexicon=item_lexicon,
        bargaining_policy=graph.commercial_guardrails.bargaining_policy,
        max_discount_pct=graph.verified_policy_claims.max_discount_pct,
        prompt_prefix=_prompt_prefix(graph, policy_claim_map, fact_map, about),
    )
    # The verifier's own loader is the last word on whether a call can use these maps.
    try:
        data = TemplateData.from_document(compiled.maps_document(str(uuid.UUID(int=0)), 1))
    except CompiledMapsError as error:
        raise FactListError([f"the verifier refuses these facts: {error}"]) from None
    _check_answers_are_speakable(data, graph, problems)
    if problems:
        raise FactListError(problems)
    return compiled


def _check_answers_are_speakable(data: TemplateData, graph: FactGraphV2, problems: list[str]) -> None:
    """Every owner-written sentence must pass the verifier now, not fail on a call later.

    This catches a sentence that says the opposite of its policy's value, and one the verifier
    reads as a claim about something else.
    """
    session = SessionFacts({})
    moment = datetime(2026, 1, 5, 12, 0, tzinfo=IST)
    for language in graph.business_identity.supported_languages:
        # Each answer is tried twice: unprompted, and after a caller who names the topic, which
        # is when the verifier asks the most of it.
        cases: list[tuple[dict[str, str], str]] = []
        if graph.commercial_guardrails.bargaining_policy == "ZERO_DISCOUNT":
            cases.append(({"template": "DISCOUNT_REFUSAL"}, "discount"))
        for key, value in data.document["policy_claim_map"].items():
            if isinstance(value, bool):
                cases.append(({"template": "POLICY", "policy_key": key}, key.replace("_", " ")))
        for selection, topic in cases:
            for caller in ("", f"{topic}?"):
                spoken = speak_answer(selection, data, session, VerifyContext(caller, moment, language))
                if spoken.escalated:
                    name = selection.get("policy_key", "the discount refusal")
                    asked = f" when the caller says {caller!r}" if caller else ""
                    problems.append(
                        f"the answer for {name} in {language} cannot be spoken{asked}: {spoken.reason}"
                    )
                    break


def _policy_answers(
    raw: Any,
    policies: dict[str, Any],
    *,
    languages: list[str],
    fact_map: dict[str, Any],
    problems: list[str],
) -> dict[str, Any]:
    """The sentence for each yes/no policy's current value, as TEXT facts."""
    answers: dict[str, Any] = {}
    if not isinstance(raw, dict):
        problems.append("[policy_answers] must be a table")
        return answers
    for key in sorted(raw.keys() - policies.keys()):
        problems.append(f"policy_answers.{key}: there is no such policy")
    for key, value in policies.items():
        if not isinstance(value, bool):
            continue
        wanted = "yes" if value else "no"
        if len(key) > _MAX_POLICY_KEY_FOR_ANSWER:
            problems.append(f"policy {key}: the key is longer than {_MAX_POLICY_KEY_FOR_ANSWER} characters")
            continue
        variants = raw.get(key)
        if not isinstance(variants, dict) or variants.keys() - {"yes", "no"}:
            problems.append(f"policy_answers.{key} needs a `{wanted}` table, and holds only yes and no")
            continue
        sentences = variants.get(wanted)
        if not isinstance(sentences, dict):
            problems.append(f"policy_answers.{key}.{wanted} is missing: the policy is {str(value).lower()}")
            continue
        for language in languages:
            where = f"policy_answers.{key}.{wanted}.{language}"
            sentence = sentences.get(language)
            if not isinstance(sentence, str) or not 1 <= len(sentence.strip()) <= 300:
                problems.append(f"{where} must be 1 to 300 characters of text")
            elif any(character.isdigit() for character in sentence):
                problems.append(f"{where} has a digit. Write the number as a {{name}} slot from [facts]")
            elif not sentence.strip().endswith((".", "!", "।")):
                problems.append(f"{where} must be a full sentence ending in a full stop")
            else:
                bad_slots = [
                    slot
                    for slot in _SLOT_RE.findall(sentence)
                    if not _FACT_NAME_RE.fullmatch(slot)
                    or not _is_whole_number(fact_map.get(f"FACT.{slot}", {}).get("value"))
                ]
                if bad_slots:
                    problems.append(f"{where}: {', '.join(bad_slots)} is not a whole-number fact")
                else:
                    answers[policy_answer_fact(key, language)] = {
                        "fact_type": "TEXT",
                        "value": sentence.strip(),
                    }
    return answers


def _is_whole_number(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _placeholder_paths(value: Any, where: str) -> list[str]:
    if isinstance(value, str):
        return [where] if PLACEHOLDER in value else []
    if isinstance(value, dict):
        found: list[str] = []
        for key, child in value.items():
            found.extend(_placeholder_paths(child, f"{where}.{key}" if where else str(key)))
        return found
    if isinstance(value, list):
        found = []
        for index, child in enumerate(value):
            found.extend(_placeholder_paths(child, f"{where}[{index}]"))
        return found
    return []


def _tenant_identity(raw: dict[str, Any], graph: FactGraphV2, problems: list[str]) -> TenantIdentity | None:
    unknown = sorted(raw.keys() - {"slug", "industry_vertical"})
    if unknown:
        problems.append(f"tenant: unknown fields {', '.join(unknown)}")
    slug = raw.get("slug")
    industry = raw.get("industry_vertical")
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        problems.append("tenant.slug must be lower-case letters, digits and hyphens")
        return None
    if not isinstance(industry, str) or not 1 <= len(industry) <= 50:
        problems.append("tenant.industry_vertical must be 1 to 50 characters")
        return None
    identity = graph.business_identity
    return TenantIdentity(slug, identity.legal_name, identity.spoken_brand_name, industry)


def _check_graph(graph: FactGraphV2, problems: list[str]) -> None:
    """Rules the JSON contract cannot express."""
    identity = graph.business_identity
    if identity.primary_language not in identity.supported_languages:
        problems.append("business_identity.primary_language is not in supported_languages")

    seen: set[str] = set()
    for item in graph.catalog_and_pricing:
        ids = [item.item_id, *(addon.addon_id for addon in item.addons or [])]
        for item_id in ids:
            if item_id in seen:
                problems.append(f"catalog_and_pricing: {item_id} appears twice")
            seen.add(item_id)
        if item.price_type == "FIXED":
            if (
                item.exact_price_inr is None
                or item.min_price_inr is not None
                or item.max_price_inr is not None
            ):
                problems.append(f"{item.item_id}: a FIXED price needs exact_price_inr only")
        elif (
            item.exact_price_inr is not None
            or item.min_price_inr is None
            or item.max_price_inr is None
            or item.min_price_inr >= item.max_price_inr
        ):
            problems.append(
                f"{item.item_id}: a range needs min_price_inr below max_price_inr and no exact price"
            )

    schedule = graph.operating_hours.schedule
    for day in _WEEKDAYS:
        _check_windows(getattr(schedule, day), f"operating_hours.schedule.{day}", problems)
    dates: set[str] = set()
    for override in graph.operating_hours.holiday_overrides:
        day_text = override.date.isoformat()
        if day_text in dates:
            problems.append(f"operating_hours.holiday_overrides: {day_text} appears twice")
        dates.add(day_text)
        _check_windows(override.windows, f"holiday_overrides.{day_text}", problems)

    guardrails = graph.commercial_guardrails
    discount = graph.verified_policy_claims.max_discount_pct
    if guardrails.bargaining_policy == "ZERO_DISCOUNT" and discount != 0:
        problems.append("ZERO_DISCOUNT needs verified_policy_claims.max_discount_pct = 0")
    missing = [
        language
        for language in identity.supported_languages
        if language not in guardrails.bargaining_refusal_script
    ]
    if missing:
        problems.append(f"bargaining_refusal_script has no line for {', '.join(missing)}")


def _check_windows(windows: Any, where: str, problems: list[str]) -> None:
    previous_close = ""
    for window in windows:
        # Clock times are zero-padded HH:MM, so text order is time order.
        if window.open >= window.close:
            problems.append(f"{where}: {window.open} to {window.close} does not end after it starts")
        if window.open < previous_close:
            problems.append(f"{where}: windows overlap or are out of order")
        previous_close = window.close


def _windows(windows: Any) -> list[list[str]]:
    return [[window.open, window.close] for window in windows]


def _phrases(name: str, synonyms: list[str]) -> list[str]:
    ordered: list[str] = []
    for phrase in (name, *synonyms):
        if len(phrase) <= 80 and phrase not in ordered:
            ordered.append(phrase)
    return ordered


def _extra_facts(raw: Any, problems: list[str]) -> dict[str, Any]:
    facts: dict[str, Any] = {}
    if not isinstance(raw, dict):
        problems.append("[facts] must be a table")
        return facts
    for name, fact in raw.items():
        where = f"facts.{name}"
        if not _FACT_NAME_RE.fullmatch(name):
            problems.append(f"{where}: the name must be lower-case letters, digits and underscores")
        elif name in _DERIVED_FACTS or name.startswith("say_"):
            problems.append(f"{where} is set from elsewhere in the file and cannot be set here")
        elif not isinstance(fact, dict) or set(fact) != {"fact_type", "value"}:
            problems.append(f"{where} needs exactly fact_type and value")
        elif fact["fact_type"] not in _FACT_TYPES:
            problems.append(f"{where}: unknown fact_type {fact['fact_type']!r}")
        elif not _is_fact_value(fact["value"]):
            problems.append(f"{where}: value must be a whole number, text, or a list of those")
        else:
            facts[f"FACT.{name}"] = {"fact_type": fact["fact_type"], "value": fact["value"]}
    return facts


def _is_fact_value(value: Any) -> bool:
    if isinstance(value, list):
        return bool(value) and all(_is_scalar_fact(entry) for entry in value)
    return _is_scalar_fact(value)


def _is_scalar_fact(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and 1 <= len(value) <= 300


def _about_lines(raw: Any, problems: list[str]) -> list[str]:
    if not isinstance(raw, dict) or raw.keys() - {"lines"}:
        problems.append("[about] holds only `lines`")
        return []
    lines = raw.get("lines", [])
    if not isinstance(lines, list) or len(lines) > _MAX_ABOUT_LINES:
        problems.append(f"about.lines must be a list of at most {_MAX_ABOUT_LINES} lines")
        return []
    kept: list[str] = []
    for index, line in enumerate(lines):
        where = f"about.lines[{index}]"
        if not isinstance(line, str) or not 1 <= len(line.strip()) <= _MAX_ABOUT_CHARS:
            problems.append(f"{where} must be 1 to {_MAX_ABOUT_CHARS} characters of text")
        elif any(character.isdigit() for character in line):
            # FR-41: the model's own words carry no number, so nothing it rephrases may hold one.
            problems.append(f"{where} has a digit. Put numbers in the fact graph or [facts] instead")
        elif "\n" in line or "\r" in line:
            problems.append(f"{where} must be a single line")
        else:
            kept.append(line.strip())
    return kept


def _prompt_prefix(
    graph: FactGraphV2, policies: dict[str, Any], fact_map: dict[str, Any], about: list[str]
) -> str:
    """The tenant's part of the model prompt: what exists and what it is called.

    It names every item, policy and fact the model may cite, and holds no price, time or
    other number: those are spoken only by a template filled from the maps (FR-41).
    """
    identity = graph.business_identity
    lines = [
        "BUSINESS",
        f"name: {identity.spoken_brand_name}",
        f"assistant_name: {identity.ai_persona_name}",
        f"category: {identity.category}",
        f"languages: {', '.join(identity.supported_languages)} (primary {identity.primary_language})",
        "",
        "ABOUT (say these in your own words, without numbers)",
    ]
    lines.extend(f"- {line}" for line in about)
    lines += ["", "ITEMS (template PRICE with the item_id, or DURATION where the item has one)"]
    for item in graph.catalog_and_pricing:
        names = " | ".join(_phrases(item.name, item.synonyms))
        lines.append(f"- {item.item_id}: {names}")
        for addon in item.addons or []:
            addon_names = " | ".join(_phrases(addon.name, addon.synonyms or []))
            lines.append(f"  - add-on {addon.addon_id}: {addon_names}")
    lines += ["", "POLICIES (template POLICY with the policy_key)"]
    for key in sorted(policies):
        value = policies[key]
        if key == "max_discount_pct" or key.endswith("_details"):
            continue
        if value is True:
            lines.append(f"- {key}: yes")
        elif value is False:
            lines.append(f"- {key}: no")
        else:
            lines.append(f"- {key}: not known, use template ESCALATION")
    lines += ["", "OTHER TEMPLATES"]
    lines.append("- HOURS_DAY with day (today, tomorrow, mon to sun, or a date) and OPEN_NOW: opening hours")
    lines.append("- ADDRESS: where the business is")
    if "FACT.business_phone" in fact_map:
        lines.append("- PHONE: the number to reach a person")
    lines.append("- DISCOUNT_REFUSAL: when the caller asks for a lower price")
    lines.append("- ESCALATION: anything you cannot answer from this page")
    return "\n".join(lines) + "\n"
