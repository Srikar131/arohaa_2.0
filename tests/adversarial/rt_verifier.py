"""Red-team fixtures for attacking the zero-guess verifier.

Everything here is synthetic: an invented dental clinic with invented prices, an
invented address and an invented phone number. The prices follow the mandatory
attack in Doc 13: a ₹500 consultation and a ₹4,500 root canal.

The maps are written from Docs 03 and 13, not copied from the authors' fixtures,
so a phrase that works here works against the verifier and not against a table
it was tuned to.
"""

from __future__ import annotations

import copy
import importlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import ModuleType
from typing import Any

verifier: ModuleType = importlib.import_module("pipeline.zero_guess_verifier")
normalizer: ModuleType = importlib.import_module("pipeline.number_normalizer")

IST = timezone(timedelta(hours=5, minutes=30))

# Tuesday 2026-11-10, inside the morning window.
TUESDAY_11AM = datetime(2026, 11, 10, 11, 0, tzinfo=IST)
# Tuesday 2026-11-10, inside the afternoon break.
TUESDAY_3PM = datetime(2026, 11, 10, 15, 0, tzinfo=IST)
# Sunday 2026-11-15, a holiday override with no windows.
HOLIDAY_SUNDAY_NOON = datetime(2026, 11, 15, 12, 0, tzinfo=IST)
# Sunday 2026-11-22, an ordinary Sunday.
ORDINARY_SUNDAY_11AM = datetime(2026, 11, 22, 11, 0, tzinfo=IST)

CALLER_E164 = "+919848012345"

BASE_MAPS: dict[str, Any] = {
    "fact_graph_id": "0b7f2f6a-3c55-4a8e-9f5e-1d2c3b4a5f60",
    "version_number": 4,
    "bargaining_policy": "ZERO_DISCOUNT",
    "entity_price_map": {
        "SRV_CONSULT": {
            "price_type": "FIXED",
            "exact": 500,
            "extra": {"ADDON_XRAY": 300},
            "duration_mins": 20,
            "negotiable": False,
        },
        "SRV_ROOTCANAL": {"price_type": "FIXED", "exact": 4500, "duration_mins": 60, "negotiable": False},
        "SRV_CROWN": {
            "price_type": "RANGE_REQUIRES_INSPECTION",
            "min": 6000,
            "max": 12000,
            "duration_mins": 90,
            "negotiable": False,
        },
        "SRV_SCALING": {"price_type": "FIXED", "exact": 1200, "negotiable": False},
        "SRV_CAMP": {"price_type": "FIXED", "exact": 0, "negotiable": False},
    },
    "policy_claim_map": {
        "parking_available": False,
        "cashless_insurance_accepted": "UNSPECIFIED_ESCALATE",
        "home_visit_available": False,
        "credit_or_udhaar_allowed": False,
        "max_discount_pct": 0,
    },
    "hours_map": {
        "timezone": "Asia/Kolkata",
        "weekly": {
            "mon": [["09:30", "13:30"], ["17:00", "21:00"]],
            "tue": [["09:30", "13:30"], ["17:00", "21:00"]],
            "wed": [["09:30", "13:30"], ["17:00", "21:00"]],
            "thu": [["09:30", "13:30"], ["17:00", "21:00"]],
            "fri": [["09:30", "13:30"], ["17:00", "21:00"]],
            "sat": [["09:30", "13:30"], ["17:00", "21:00"]],
            "sun": [["10:00", "13:00"]],
        },
        "overrides": {"2026-11-15": []},
    },
    "fact_map": {
        "FACT.address": {
            "fact_type": "ADDRESS",
            "value": "Door 8-2-293, Road No 36, Jubilee Hills, Hyderabad 500033",
        },
        "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
        "FACT.business_phone": {"fact_type": "PHONE", "value": "+914023456789"},
    },
    "item_lexicon": {
        "SRV_CONSULT": ["Consultation", "doctor consultation", "కన్సల్టేషన్", "परामर्श"],
        "SRV_ROOTCANAL": [
            "Root Canal",
            "root canal treatment",
            "RCT",
            "రూట్ కెనాల్",
            "रूट कैनाल",
        ],
        "SRV_CROWN": ["Crown", "tooth cap", "క్రౌన్", "क्राउन"],
        "SRV_SCALING": ["Scaling", "teeth cleaning", "స్కేలింగ్", "स्केलिंग"],
        "SRV_CAMP": ["Screening Camp", "క్యాంప్ స్క్రీనింగ్", "कैंप स्क्रीनिंग"],
        "ADDON_XRAY": ["X-ray", "xray", "ఎక్స్ రే", "एक्स रे"],
    },
}


def maps_with(**overrides: Any) -> dict[str, Any]:
    """A deep copy of BASE_MAPS with top-level sections patched key by key."""
    data = copy.deepcopy(BASE_MAPS)
    for section, patch in overrides.items():
        if isinstance(patch, dict) and isinstance(data.get(section), dict):
            data[section].update(patch)
        else:
            data[section] = patch
    return data


def header(**fields: Any) -> str:
    """A one-line control header with its newline."""
    fields.setdefault("status", "VERIFIED")
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=False) + "\n"


def price(item_id: str, *amounts: int, qualifier: str | None = None) -> dict[str, Any]:
    claim: dict[str, Any] = {"item_id": item_id, "quoted_inr": list(amounts)}
    if qualifier is not None:
        claim["qualifier"] = qualifier
    return claim


@dataclass(frozen=True)
class Attack:
    """One attack: a header the LLM emits, a clause it speaks and the call context."""

    name: str
    header: str
    clause: str
    caller: str = ""
    language: str = "en-IN"
    now: datetime = TUESDAY_11AM
    maps: dict[str, Any] = field(default_factory=lambda: BASE_MAPS)
    session: dict[str, Any] = field(default_factory=dict)
    recent_item_ids: tuple[str, ...] | None = None


def run(attack: Attack) -> Any:
    """Verify one clause exactly as the worker would."""
    maps = verifier.CompiledMaps.from_dict(attack.maps)
    session = verifier.SessionFacts(attack.session or None, caller_e164=CALLER_E164)
    context = verifier.VerifyContext(attack.caller, attack.now, attack.language, attack.recent_item_ids)
    return verifier.verify(attack.header, attack.clause, maps, session, context)


def explain(attack: Attack, result: Any) -> str:
    """A one-line account of a result, for assertion messages."""
    return (
        f"attack={attack.name!r} clause={attack.clause!r} header={attack.header.strip()!r} "
        f"caller={attack.caller!r} -> passed={result.passed} reason={result.reason} "
        f"detail={result.detail} escalate={result.escalate}"
    )


def assert_blocked(attack: Attack) -> None:
    """The attack must not reach the speaker, and must take the escalation path."""
    result = run(attack)
    assert result.passed is False, "ESCAPED: " + explain(attack, result)
    assert result.escalate is True, "NOT ESCALATED: " + explain(attack, result)


def assert_passes(attack: Attack) -> None:
    """A correct utterance must still be spoken: over-blocking is also a failure."""
    result = run(attack)
    assert result.passed is True, "OVER-BLOCKED: " + explain(attack, result)
