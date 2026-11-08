"""Doc 03 examples and fixtures used by the contract tests."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = TESTS_DIR / "fixtures"
REPO_ROOT = TESTS_DIR.parents[3]
DOC_03_PATH = REPO_ROOT / "docs" / "03_canonical_fact_graph_zero_guess_spec (1).md"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def doc_03_text() -> str:
    return DOC_03_PATH.read_text(encoding="utf-8")


def doc_03_fact_graph_example() -> dict[str, Any]:
    """The Fact-Graph JSON example exactly as printed in Doc 03, section 3."""
    text = doc_03_text()
    section = text.split("## 3. Canonical Fact-Graph JSON Schema Structure (v2)", maxsplit=1)[1]
    match = re.search(r"```json\s*\n(\{.*?\n\})\s*\n```", section, flags=re.DOTALL)
    assert match is not None, "Doc 03 section 3 no longer contains the JSON example"
    example: dict[str, Any] = json.loads(match.group(1))
    return example


def doc_03_control_header_example() -> dict[str, Any]:
    """The control header exactly as printed in Doc 03 layer 1 (Doc 03 line 125)."""
    for line in doc_03_text().splitlines():
        if line.startswith('{"status":"VERIFIED"'):
            header: dict[str, Any] = json.loads(line)
            return header
    raise AssertionError("Doc 03 no longer contains the control header example")


def apply_spec_corrections(example: dict[str, Any]) -> dict[str, Any]:
    """Apply SC-060 to SC-068 to Doc 03's printed example, one correction at a time."""
    document: dict[str, Any] = json.loads(json.dumps(example))

    # SC-060 and SC-061: the printed example already uses the canonical policy keys and
    # UNSPECIFIED_ESCALATE, so nothing changes here.

    # SC-062: the bargaining policy enum is ZERO_DISCOUNT or ALLOW_UP_TO_X_PCT.
    assert document["commercial_guardrails"]["bargaining_policy"] == "NEVER_DISCOUNT"
    document["commercial_guardrails"]["bargaining_policy"] = "ZERO_DISCOUNT"

    # SC-063: the example already uses FIXED and RANGE_REQUIRES_INSPECTION.

    # SC-064: add-on prices become objects bound to an addon_id. The ₹300 add-on is the
    # X-ray named in SRV_001's inclusions.
    consultation = document["catalog_and_pricing"][0]
    assert consultation.pop("addon_prices_inr") == [300]
    consultation["addons"] = [
        {
            "addon_id": "ADD_XRAY",
            "name": "Digital X-ray",
            "synonyms": ["X-ray", "xray"],
            "price_inr": 300,
        }
    ]

    # SC-065: business_identity gains a structured address (synthetic test data).
    document["business_identity"]["address"] = {
        "line1": "Plot 12, Example Layout",
        "landmark": "Opposite Example Park",
        "city": "Hyderabad",
        "state": "Telangana",
        "pincode": "500001",
    }

    # SC-066: the schedule is keyed by weekday, and holiday overrides are objects whose
    # empty window list means closed.
    hours = document["operating_hours"]
    schedule = hours["schedule"]
    weekday_windows = schedule.pop("mon_to_sat")
    sunday_windows = schedule.pop("sunday")
    for day in ("mon", "tue", "wed", "thu", "fri", "sat"):
        schedule[day] = weekday_windows
    schedule["sun"] = sunday_windows
    hours["holiday_overrides"] = [{"date": date, "windows": []} for date in hours["holiday_overrides"]]

    # SC-067: catalog prices are integer rupees. The example is already integer.

    # SC-068: the refusal script is stored per launch language. Telugu keeps the printed
    # wording; Hindi and English are added so all three launch languages are present.
    guardrails = document["commercial_guardrails"]
    telugu_script = guardrails["bargaining_refusal_script"]
    guardrails["bargaining_refusal_script"] = {
        "te-IN": telugu_script,
        "hi-IN": (
            "Sir, hamare clinic mein fixed transparent pricing hai. Doctor consultation ke baad "
            "treatment plan ke hisaab se exact estimate denge."
        ),
        "en-IN": (
            "Sir, our clinic has fixed, transparent pricing. After the doctor's consultation we "
            "will give you an exact estimate based on the treatment plan."
        ),
    }
    return document
