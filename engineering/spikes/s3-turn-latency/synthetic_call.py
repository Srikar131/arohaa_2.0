"""Synthetic call data for the harness: verifier maps compiled from the S2 Fact-Graph, and the safe script.

Everything here is invented test data. The S2 spike's `fact_graph` and `conversations` provide the clinic and
the caller turns, so S2 and S3 test the same scenario. The real verifier needs compiled maps (Doc 03 §4),
which are built here from the same Fact-Graph. A unit test validates the result against
`compiled-maps.v2.json`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
from conversations import Turn, build_turn_plan
from fact_graph import CALLBACK_SLA_MINUTES, DEFAULT_CATALOG_ITEMS, build_fact_graph
from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts, VerifyContext, VerifyResult, verify
from s3_config import LANGUAGE_MODES, LanguageMode

_IST: Final = timezone(timedelta(hours=5, minutes=30))
#: A fixed, in-hours moment on a Tuesday, so hours claims verify the same way on every run and date.
VERIFY_NOW_IST: Final = datetime(2026, 11, 10, 11, 0, tzinfo=_IST)

_SYNTHETIC_FACT_GRAPH_ID: Final = "7c9e6679-7425-40de-944b-e07fc1f90ae7"

#: Doc 03:139's "deterministic safe escalation script", in the languages the harness speaks. It contains no
#: number, no price and no policy claim, so nothing in it needs checking.
SAFE_ESCALATION_SCRIPT: Final[dict[str, str]] = {
    "te-IN": "ఈ విషయం నేను ఓనర్ గారికి తెలియజేస్తాను సార్, వారు మీకు తిరిగి కాల్ చేస్తారు.",
    "hi-IN": "यह बात मैं ओनर को बता दूंगी जी, वे आपको वापस कॉल करेंगे।",
    "en-IN": "I will pass this to the owner, and they will call you back.",
}


def safe_escalation_text(language: LanguageMode) -> str:
    return SAFE_ESCALATION_SCRIPT[language.language_code]


def compile_maps_document(catalog_items: int = DEFAULT_CATALOG_ITEMS) -> dict[str, Any]:
    """The synthetic Fact-Graph compiled to the `compiled-maps.v2.json` shape."""
    graph = build_fact_graph(catalog_items)
    identity = graph["business_identity"]
    address = identity["address"]
    entity_price_map: dict[str, Any] = {}
    item_lexicon: dict[str, list[str]] = {}
    for entry in graph["catalog_and_pricing"]:
        price: dict[str, Any] = {
            "price_type": entry["price_type"],
            "duration_mins": entry["duration_mins"],
            "negotiable": entry["negotiable"],
        }
        if entry["price_type"] == "FIXED":
            price["exact"] = entry["exact_price_inr"]
        else:
            price["min"] = entry["min_price_inr"]
            price["max"] = entry["max_price_inr"]
        entity_price_map[entry["item_id"]] = price
        item_lexicon[entry["item_id"]] = [entry["name"][:80], *(alias[:80] for alias in entry["synonyms"])]

    schedule = graph["operating_hours"]["schedule"]
    weekly = {
        day: [[window["open"], window["close"]] for window in windows] for day, windows in schedule.items()
    }
    overrides = {
        override["date"]: [[window["open"], window["close"]] for window in override["windows"]]
        for override in graph["operating_hours"]["holiday_overrides"]
    }
    address_text = ", ".join(
        [address["line1"], address["landmark"], address["city"], f"{address['state']} {address['pincode']}"]
    )
    return {
        "fact_graph_id": _SYNTHETIC_FACT_GRAPH_ID,
        "version_number": 1,
        "bargaining_policy": graph["commercial_guardrails"]["bargaining_policy"],
        "entity_price_map": entity_price_map,
        "policy_claim_map": dict(graph["verified_policy_claims"]),
        "hours_map": {"timezone": "Asia/Kolkata", "weekly": weekly, "overrides": overrides},
        "fact_map": {
            "FACT.address": {"fact_type": "ADDRESS", "value": address_text},
            "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": CALLBACK_SLA_MINUTES},
        },
        "item_lexicon": item_lexicon,
    }


def build_compiled_maps(catalog_items: int = DEFAULT_CATALOG_ITEMS) -> CompiledMaps:
    """In-memory compiled maps for one run, loaded once before any call (SC-035)."""
    return CompiledMaps.from_dict(compile_maps_document(catalog_items))


def build_session_facts() -> SessionFacts:
    """No per-call facts on this synthetic path."""
    return SessionFacts()


def verify_clause(
    header_line: str,
    clause: str,
    maps: CompiledMaps,
    session: SessionFacts,
    *,
    caller_last_turn: str,
    language: LanguageMode,
) -> VerifyResult:
    """The verifier, called exactly as the orchestrator will call it."""
    context = VerifyContext(caller_last_turn, VERIFY_NOW_IST, language.language_code)
    return verify(header_line, clause, maps, session, context)


@dataclass(frozen=True)
class ScheduledTurn:
    """One turn of a run: the S2 turn, its language settings, its caller audio and its warm-up flag."""

    turn: Turn
    language: LanguageMode
    clip: Any
    warmup: bool = False


def plan_turns(count: int, catalog_items: int = DEFAULT_CATALOG_ITEMS) -> list[Turn]:
    """The S2 turn plan, which covers all five language modes evenly."""
    return build_turn_plan(count, catalog_items)


def language_for(turn: Turn) -> LanguageMode:
    return LANGUAGE_MODES[turn.language_mode]
