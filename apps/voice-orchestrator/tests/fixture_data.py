"""Shared synthetic test data for the verifier suite.

Everything here is invented: a dental clinic with made-up prices, addresses and
phone numbers. No real personal data.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts, VerifyContext

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_DIR = REPO_ROOT / "packages" / "shared-schemas" / "json"
IST = timezone(timedelta(hours=5, minutes=30))

# Tuesday 2026-11-10 11:00 IST, during the morning window.
TUESDAY_MORNING = datetime(2026, 11, 10, 11, 0, tzinfo=IST)
# Tuesday 2026-11-10 15:00 IST, between the morning and evening windows.
TUESDAY_BREAK = datetime(2026, 11, 10, 15, 0, tzinfo=IST)
# Sunday 2026-11-08 12:00 IST, a holiday override with no windows.
HOLIDAY_SUNDAY = datetime(2026, 11, 8, 12, 0, tzinfo=IST)

CLINIC_MAPS: dict[str, Any] = {
    "fact_graph_id": "7c9e6679-7425-40de-944b-e07fc1f90ae7",
    "version_number": 3,
    "bargaining_policy": "ZERO_DISCOUNT",
    "entity_price_map": {
        "SRV_001": {
            "price_type": "FIXED",
            "exact": 500,
            "extra": {"ADDON_XRAY": 300},
            "duration_mins": 20,
            "negotiable": False,
        },
        "SRV_002": {
            "price_type": "RANGE_REQUIRES_INSPECTION",
            "min": 4500,
            "max": 6500,
            "duration_mins": 60,
            "negotiable": False,
        },
        "SRV_003": {
            "price_type": "FIXED",
            "exact": 1200,
            "negotiable": False,
        },
        "SRV_004": {
            "price_type": "FIXED",
            "exact": 0,
            "negotiable": False,
        },
    },
    "policy_claim_map": {
        "parking_available": True,
        "parking_details": "Cellar parking for two-wheelers and 2 cars",
        "wheelchair_accessible": True,
        "home_visit_available": False,
        "cashless_insurance_accepted": "UNSPECIFIED_ESCALATE",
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
        "overrides": {"2026-11-08": []},
    },
    "fact_map": {
        "FACT.address": {
            "fact_type": "ADDRESS",
            "value": "Plot 14, Road No 2, Banjara Hills, Hyderabad, Telangana 500034",
        },
        "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
        "FACT.business_phone": {"fact_type": "PHONE", "value": "+914023456789"},
        "FACT.parking_car_slots": {"fact_type": "COUNT", "value": 2},
    },
    "item_lexicon": {
        "SRV_001": [
            "General Dental Consultation",
            "consultation",
            "doctor checkup",
            "OP fee",
            "tapsana",
            "కన్సల్టేషన్",
            "కన్సల్టేషన్ ఫీజు",
            "డాక్టర్ చెకప్",
            "कंसल्टेशन",
            "परामर्श",
            "ओपीडी फीस",
        ],
        "SRV_002": [
            "Root Canal Treatment",
            "root canal",
            "RCT",
            "panti noppi surgery",
            "రూట్ కెనాల్",
            "రూట్ కెనాల్ ట్రీట్మెంట్",
            "పంటి నొప్పి సర్జరీ",
            "रूट कैनाल",
            "आरसीटी",
        ],
        "SRV_003": [
            "Teeth Cleaning",
            "scaling",
            "dental cleaning",
            "పళ్ళ క్లీనింగ్",
            "స్కేలింగ్",
            "दांतों की सफाई",
            "स्केलिंग",
        ],
        "SRV_004": ["Free Camp Screening", "camp screening", "క్యాంప్ స్క్రీనింగ్", "कैंप स्क्रीनिंग"],
        "ADDON_XRAY": ["X-ray", "xray", "digital xray", "ఎక్స్-రే", "ఎక్స్ రే", "एक्स-रे", "एक्स रे"],
    },
}


def make_maps(overrides: dict[str, Any] | None = None) -> CompiledMaps:
    """Build a CompiledMaps from CLINIC_MAPS with a deep-merged override."""
    data = copy.deepcopy(CLINIC_MAPS)
    if overrides:
        deep_merge(data, overrides)
    return CompiledMaps.from_dict(data)


def deep_merge(target: dict[str, Any], patch: dict[str, Any]) -> None:
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            deep_merge(target[key], value)
        else:
            target[key] = value


def make_session() -> SessionFacts:
    return SessionFacts(
        {
            "SESSION.cod_amount_inr": {"fact_type": "CURRENCY_INR", "value": 1899},
            "SESSION.order_id": {"fact_type": "IDENTIFIER", "value": "ORD-99412"},
            "SESSION.delivery_date": {"fact_type": "DATE", "value": "2026-11-12"},
            "SESSION.delivery_slot": {"fact_type": "CLOCK_TIME", "value": "18:15"},
            "TOOL.check_slots.available": {"fact_type": "CLOCK_TIME", "value": ["10:00", "10:30"]},
            "TOOL.check_slots.date": {"fact_type": "DATE", "value": "2026-11-11"},
            "SESSION.discount_pct": {"fact_type": "COUNT", "value": 10},
            "SESSION.flat_address": {
                "fact_type": "ADDRESS",
                "value": "Flat 302, Green Valley Apts, Kondapur, 500084",
            },
            "SESSION.wait_minutes": {"fact_type": "DURATION_MINUTES", "value": 15},
            "SESSION.transit_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
            "SESSION.doctor_phone": {"fact_type": "PHONE", "value": "+918888877777"},
            "SESSION.gst_pct": {"fact_type": "COUNT", "value": 18},
        },
        caller_e164="+919848012345",
    )


def context(
    caller_last_turn: str = "",
    now: datetime = TUESDAY_MORNING,
    language: str = "te-IN",
) -> VerifyContext:
    return VerifyContext(caller_last_turn, now, language)


def header(**fields: Any) -> str:
    """Build a one-line control header (with its newline)."""
    fields.setdefault("status", "VERIFIED")
    return json.dumps(fields, separators=(",", ":"), ensure_ascii=False) + "\n"
