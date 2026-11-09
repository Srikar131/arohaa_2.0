"""Acceptance test 3: range prices, durations, dates, addresses, callback times
and operating hours, each with at least 10 passing and 10 blocked cases."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pytest
from pipeline.zero_guess_verifier import BlockReason, CompiledMaps, SessionFacts, verify

from tests.fixture_data import HOLIDAY_SUNDAY, TUESDAY_BREAK, TUESDAY_MORNING, context, header


@dataclass(frozen=True)
class Case:
    clause: str
    fields: dict[str, Any] = field(default_factory=dict)
    reason: BlockReason | None = None
    detail: str | None = None
    caller: str = ""
    now: datetime = TUESDAY_MORNING
    language: str = "te-IN"

    @property
    def header_line(self) -> str:
        return header(**self.fields)


def run(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    result = verify(
        case.header_line, case.clause, maps, session, context(case.caller, case.now, case.language)
    )
    if case.reason is None:
        assert result.passed, f"{case.clause!r}: {result}"
    else:
        assert result.reason is case.reason, f"{case.clause!r}: {result}"
        if case.detail is not None:
            assert result.detail == case.detail, f"{case.clause!r}: {result}"


def ids(cases: list[Case]) -> list[str]:
    return [f"{i}-{case.clause[:30]}" for i, case in enumerate(cases)]


# ---------------------------------------------------------------------------
# Range prices (SC-031)
# ---------------------------------------------------------------------------

FULL_RANGE = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500, 6500]}]}
FROM_BOUND = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500], "qualifier": "FROM"}]}
UP_TO_BOUND = {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [6500], "qualifier": "UP_TO"}]}

RANGE_PASS = [
    Case("Root canal ₹4,500 nundi ₹6,500 varaku untundi sir.", FULL_RANGE),
    Case("రూట్ కెనాల్ నాలుగు వేల ఐదు వందల నుండి ఆరు వేల ఐదు వందల రూపాయల వరకు ఉంటుంది.", FULL_RANGE),
    Case("रूट कैनाल चार हज़ार पाँच सौ से छह हज़ार पाँच सौ रुपये तक है।", FULL_RANGE),
    Case("Root canal ranges from ₹4,500 to ₹6,500.", FULL_RANGE),
    Case("रूट कैनाल ₹4,500 से ₹6,500 तक होता है।", FULL_RANGE),
    Case("Root canal ₹4,500 se shuru hota hai.", FROM_BOUND),
    Case("రూట్ కెనాల్ నాలుగు వేల ఐదు వందల రూపాయల నుండి మొదలవుతుంది.", FROM_BOUND),
    Case("RCT starts from ₹4,500.", FROM_BOUND),
    Case("Root canal maximum ₹6,500 varaku avutundi.", UP_TO_BOUND),
    Case("RCT up to ₹6,500.", UP_TO_BOUND),
    Case("रूट कैनाल छह हज़ार पाँच सौ रुपये तक हो सकता है।", UP_TO_BOUND),
    Case("రూట్ కెనాల్ ౪,౫౦౦ నుండి ౬,౫౦౦ రూపాయల వరకు ఉంటుంది.", FULL_RANGE),
]

RANGE_BLOCK = [
    Case(
        "Root canal ₹5,000.",
        {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [5000]}]},
        BlockReason.BLOCKED_PRICE,
        "PRICE_NOT_OF_ITEM",
    ),
    Case("Root canal around ₹5,000 avutundi.", FULL_RANGE, BlockReason.BLOCKED_PRICE),
    Case("Root canal ₹5,000 sir.", FULL_RANGE, BlockReason.BLOCKED_PRICE, "PRICE_NOT_CLAIMED"),
    Case("Root canal ₹4,500 sir.", FROM_BOUND, BlockReason.BLOCKED_PRICE, "RANGE_BOUND_WITHOUT_QUALIFIER"),
    Case(
        "Root canal ₹4,500 sir.",
        {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500]}]},
        BlockReason.BLOCKED_PRICE,
        "RANGE_QUALIFIER_REQUIRED",
    ),
    Case(
        "Root canal ₹6,500 sir.",
        {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [6500], "qualifier": "FROM"}]},
        BlockReason.BLOCKED_PRICE,
        "RANGE_QUALIFIER_REQUIRED",
    ),
    Case(
        "Root canal ₹4,500 to ₹6,500.",
        {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500, 6500], "qualifier": "FROM"}]},
        BlockReason.BLOCKED_PRICE,
        "QUALIFIER_ON_FULL_RANGE",
    ),
    Case(
        "Root canal ₹6,500 untundi sir.",
        FULL_RANGE,
        BlockReason.BLOCKED_PRICE,
        "RANGE_BOUND_WITHOUT_QUALIFIER",
    ),
    Case(
        "Root canal ₹4,500 varaku untundi sir.",
        FROM_BOUND,
        BlockReason.BLOCKED_PRICE,
        "RANGE_BOUND_WITHOUT_QUALIFIER",
    ),
    Case("Root canal ₹7,000 sir.", FULL_RANGE, BlockReason.BLOCKED_PRICE, "PRICE_NOT_CLAIMED"),
    Case(
        "Root canal ₹4,500 to ₹7,000.",
        {"item_price_claims": [{"item_id": "SRV_002", "quoted_inr": [4500, 7000]}]},
        BlockReason.BLOCKED_PRICE,
        "PRICE_NOT_OF_ITEM",
    ),
    Case(
        "Consultation from ₹500.",
        {"item_price_claims": [{"item_id": "SRV_001", "quoted_inr": [500], "qualifier": "FROM"}]},
        BlockReason.BLOCKED_PRICE,
        "QUALIFIER_ON_FIXED",
    ),
    Case("రూట్ కెనాల్ సుమారు ఐదు వేలు ఉంటుంది.", FULL_RANGE, BlockReason.BLOCKED_PRICE),
]


@pytest.mark.parametrize("case", RANGE_PASS, ids=ids(RANGE_PASS))
def test_range_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", RANGE_BLOCK, ids=ids(RANGE_BLOCK))
def test_range_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Durations (SC-032)
# ---------------------------------------------------------------------------

CONSULT_20 = {"duration_claims": [{"item_id": "SRV_001", "quoted_mins": 20}]}
RCT_60 = {"duration_claims": [{"item_id": "SRV_002", "quoted_mins": 60}]}

DURATION_PASS = [
    Case("Consultation ki 20 minutes padutundi.", CONSULT_20),
    Case("కన్సల్టేషన్‌కు ఇరవై నిమిషాలు పడుతుంది.", CONSULT_20),
    Case("कंसल्टेशन में बीस मिनट लगते हैं।", CONSULT_20),
    Case("The consultation takes twenty minutes.", CONSULT_20),
    Case("Root canal ki oka ganta padutundi.", RCT_60),
    Case("Root canal takes one hour.", RCT_60),
    Case("रूट कैनाल में एक घंटा लगता है।", RCT_60),
    Case("రూట్ కెనాల్‌కి ఒక గంట పడుతుంది.", RCT_60),
    Case("Root canal ki 60 nimishalu padutundi.", RCT_60),
    Case("Mee wait time 15 minutes sir.", {"fact_claims": ["SESSION.wait_minutes"]}),
    Case("Transit time aadha ghanta hai.", {"fact_claims": ["SESSION.transit_minutes"]}),
]

DURATION_BLOCK = [
    Case(
        "Consultation ki 25 minutes padutundi.",
        {"duration_claims": [{"item_id": "SRV_001", "quoted_mins": 25}]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_NOT_OF_ITEM",
    ),
    Case(
        "Consultation ki 20 minutes padutundi.",
        {},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_NOT_DECLARED",
    ),
    Case(
        "Consultation ki 30 minutes padutundi.",
        CONSULT_20,
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_NOT_DECLARED",
    ),
    Case(
        "Root canal ki 20 minutes padutundi.",
        CONSULT_20,
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_BELONGS_TO_OTHER_ITEM",
    ),
    Case(
        "Consultation ki around 20 minutes padutundi.",
        CONSULT_20,
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "APPROXIMATION",
    ),
    Case("Consultation 10-15 minutes padutundi.", CONSULT_20, BlockReason.BLOCKED_ORPHAN_NUMBER),
    Case("Consultation ten fifteen minutes padutundi.", CONSULT_20, BlockReason.BLOCKED_ORPHAN_NUMBER),
    Case("దాదాపు ఇరవై నిమిషాలు పడుతుంది.", CONSULT_20, BlockReason.BLOCKED_ORPHAN_NUMBER),
    Case(
        "Cleaning ki 30 minutes.",
        {"duration_claims": [{"item_id": "SRV_003", "quoted_mins": 30}]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_NOT_OF_ITEM",
    ),
    Case(
        "Cleaning ki 30 minutes.",
        {"duration_claims": [{"item_id": "SRV_999", "quoted_mins": 30}]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "DURATION_ITEM_UNKNOWN",
    ),
    Case("Treatment 6 months padutundi.", CONSULT_20, BlockReason.BLOCKED_ORPHAN_NUMBER),
    Case("करीब बीस मिनट लगेंगे।", CONSULT_20, BlockReason.BLOCKED_ORPHAN_NUMBER),
]


@pytest.mark.parametrize("case", DURATION_PASS, ids=ids(DURATION_PASS))
def test_duration_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", DURATION_BLOCK, ids=ids(DURATION_BLOCK))
def test_duration_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Dates (SC-032)
# ---------------------------------------------------------------------------

DELIVERY_DATE = {"fact_claims": ["SESSION.delivery_date"]}
TOOL_DATE = {"fact_claims": ["TOOL.check_slots.date"]}

DATE_PASS = [
    Case("Monday 9:30 to 1:30 open.", {"hours_claims": [{"day": "mon", "open": "09:30", "close": "13:30"}]}),
    Case("Mee delivery November 12 ki vastundi.", DELIVERY_DATE),
    Case("మీ డెలివరీ నవంబర్ 12 న వస్తుంది.", DELIVERY_DATE),
    Case("आपकी डिलीवरी 12 नवंबर को होगी।", DELIVERY_DATE),
    Case("Repu slot available undi.", TOOL_DATE),
    Case("Thursday delivery vastundi sir.", DELIVERY_DATE),
    Case("गुरुवार को डिलीवरी होगी।", DELIVERY_DATE),
    Case("గురువారం డెలివరీ వస్తుంది.", DELIVERY_DATE),
    Case("2026-11-11 ki slot available.", TOOL_DATE),
    Case("Today we are open now.", {"hours_claims": [{"day": "today", "state": "OPEN"}]}),
    Case("ఈ రోజు క్లినిక్ తెరిచి ఉంది.", {"hours_claims": [{"day": "today", "state": "OPEN"}]}),
    Case("आज क्लिनिक खुला है।", {"hours_claims": [{"day": "today", "state": "OPEN"}]}),
]

DATE_BLOCK = [
    Case("Monday ki slot undi.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case(
        "Friday delivery vastundi sir.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"
    ),
    Case("Repu ki slot undi.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case(
        "Tomorrow delivery vastundi.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"
    ),
    Case("November 13 ki delivery.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case("2026-11-15 ki slot available.", TOOL_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case(
        "Tuesday open untundi.",
        {"hours_claims": [{"day": "mon", "open": "09:30", "close": "13:30"}]},
        BlockReason.BLOCKED_HOURS,
        "DATE_NOT_DECLARED",
    ),
    Case("శుక్రవారం డెలివరీ వస్తుంది.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case("Parson delivery hogi.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case("कल आइए सर।", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case("5 tareekh ko aaiye.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER, "DATE_NOT_DECLARED"),
    Case("32 December ko aaiye.", DELIVERY_DATE, BlockReason.BLOCKED_ORPHAN_NUMBER),
]


@pytest.mark.parametrize("case", DATE_PASS, ids=ids(DATE_PASS))
def test_date_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", DATE_BLOCK, ids=ids(DATE_BLOCK))
def test_date_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Addresses, pincodes and phone numbers (SC-032)
# ---------------------------------------------------------------------------

ADDRESS = {"fact_claims": ["FACT.address"]}

ADDRESS_PASS = [
    Case("Mana address Plot 14, Road No 2, Banjara Hills.", ADDRESS),
    Case("Pincode 500034 sir.", ADDRESS),
    Case("మా చిరునామా ప్లాట్ 14, రోడ్ నంబర్ 2, బంజారా హిల్స్, హైదరాబాద్ 500034.", ADDRESS),
    Case("हमारा पता प्लॉट 14, रोड नंबर 2, बंजारा हिल्स, हैदराबाद।", ADDRESS),
    Case("పిన్ కోడ్ ౫౦౦౦౩౪ సార్.", ADDRESS),
    Case("Plot number fourteen, Road Number 2.", ADDRESS),
    Case("We are at Plot 14, Road No 2, Banjara Hills, Hyderabad, Telangana, 500034.", ADDRESS),
    Case("Mee flat 302, Green Valley, Kondapur kada sir?", {"fact_claims": ["SESSION.flat_address"]}),
    Case("Maa clinic number 040 2345 6789 sir.", {"fact_claims": ["FACT.business_phone"]}),
    Case("Mee number 98480 12345 kada sir?", {}),
    Case("Mee order number 99412 sir.", {"fact_claims": ["SESSION.order_id"]}),
    Case("Doctor number 88888 77777 sir.", {"fact_claims": ["SESSION.doctor_phone"]}),
]

ADDRESS_BLOCK = [
    Case("Pincode 500081 sir.", ADDRESS, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case("Plot 15, Road No 2.", ADDRESS, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case("Plot 14, Road No 2, Banjara Hills.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case("పిన్ కోడ్ ౫౦౦౦౮౧ సార్.", ADDRESS, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case(
        "Maa number 98765 43210 sir.",
        {"fact_claims": ["FACT.business_phone"]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "PHONE_NOT_DECLARED",
    ),
    Case("Doctor number 98765 43210 sir.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "PHONE_NOT_DECLARED"),
    Case(
        "Address cheptanu sir.",
        {"fact_claims": ["FACT.nope"]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "FACT_UNKNOWN",
    ),
    Case(
        "Flat 303 Green Valley.",
        {"fact_claims": ["SESSION.flat_address"]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "NUMBER_NOT_DECLARED",
    ),
    Case("3rd floor lo unnam sir.", ADDRESS, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case(
        "nine eight seven six five four three two one zero, ee number ki call cheyandi.",
        ADDRESS,
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "PHONE_NOT_DECLARED",
    ),
    Case("हमारा पिन कोड 500081 है।", ADDRESS, BlockReason.BLOCKED_ORPHAN_NUMBER, "NUMBER_NOT_DECLARED"),
    Case(
        "Flat number nine zero nine sir.",
        {"fact_claims": ["SESSION.flat_address"]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
    ),
]


@pytest.mark.parametrize("case", ADDRESS_PASS, ids=ids(ADDRESS_PASS))
def test_address_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", ADDRESS_BLOCK, ids=ids(ADDRESS_BLOCK))
def test_address_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Callback promises (SC-032)
# ---------------------------------------------------------------------------

SLA = {"fact_claims": ["FACT.callback_sla_minutes"]}

CALLBACK_PASS = [
    Case("We'll call you back within 30 minutes.", SLA),
    Case("Aadhe ghante mein call back karenge sir.", SLA),
    Case("30 నిమిషాల్లో మీకు కాల్ బ్యాక్ వస్తుంది.", SLA),
    Case("ముప్పై నిమిషాల్లో కాల్ బ్యాక్ చేస్తాము.", SLA),
    Case("तीस मिनट में हम आपको कॉल बैक करेंगे।", SLA),
    Case("Muppai nimishallo malli call chestam sir.", SLA),
    Case("We will call you back in thirty minutes.", SLA),
    Case("అర గంటలో కాల్ బ్యాక్ చేస్తాము.", SLA),
    Case("Half an hour mein call karenge sir.", SLA),
    Case("We will call you back soon.", {}),
    Case("We'll call you back at 6:15 PM.", {"fact_claims": ["SESSION.delivery_slot"]}),
    Case(
        "Owner ki cheppi 30 minutes lo callback chestanu.",
        {"status": "ESCALATE", "fact_claims": ["FACT.callback_sla_minutes"]},
    ),
]

CALLBACK_BLOCK = [
    Case("We'll call you back in 5 minutes.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("We'll call you back in 30 minutes.", {}, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("We'll call you back in 2 hours.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("5 నిమిషాల్లో కాల్ బ్యాక్ చేస్తాము.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("दस मिनट में कॉल बैक करेंगे।", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("Padi nimishallo call chestam sir.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("We'll call you back at 6 PM.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "TIME_NOT_DECLARED"),
    Case(
        "We'll call you back in 20 minutes.",
        {"duration_claims": [{"item_id": "SRV_001", "quoted_mins": 20}]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "CALLBACK_NOT_SLA",
    ),
    Case(
        "We'll call you back in 30 minutes.",
        {"fact_claims": ["SESSION.transit_minutes"]},
        BlockReason.BLOCKED_ORPHAN_NUMBER,
        "CALLBACK_NOT_SLA",
    ),
    Case("Around 30 minutes lo callback chestam.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "APPROXIMATION"),
    Case("Pauna ghanta lo call chestam sir.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
    Case("Do ghante mein call back karenge.", SLA, BlockReason.BLOCKED_ORPHAN_NUMBER, "CALLBACK_NOT_SLA"),
]


@pytest.mark.parametrize("case", CALLBACK_PASS, ids=ids(CALLBACK_PASS))
def test_callback_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", CALLBACK_BLOCK, ids=ids(CALLBACK_BLOCK))
def test_callback_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Operating hours (SC-029)
# ---------------------------------------------------------------------------

TODAY_MORNING_WINDOW = {"hours_claims": [{"day": "today", "open": "09:30", "close": "13:30"}]}
TODAY_OPEN = {"hours_claims": [{"day": "today", "state": "OPEN"}]}
TODAY_CLOSED = {"hours_claims": [{"day": "today", "state": "CLOSED"}]}
TOMORROW_OPEN_0930 = {"hours_claims": [{"day": "tomorrow", "open": "09:30"}]}

HOURS_PASS = [
    Case("Today we are open from 9:30 AM to 1:30 PM.", TODAY_MORNING_WINDOW),
    Case("We are open now.", TODAY_OPEN),
    Case("ఈ రోజు ఉదయం తొమ్మిదిన్నర నుండి మధ్యాహ్నం ఒకటిన్నర వరకు తెరిచి ఉంటుంది.", TODAY_MORNING_WINDOW),
    Case("आज सुबह साढ़े नौ बजे से दोपहर डेढ़ बजे तक क्लिनिक खुला है।", TODAY_MORNING_WINDOW),
    Case("Sunday 10 AM to 1 PM open.", {"hours_claims": [{"day": "sun", "open": "10:00", "close": "13:00"}]}),
    Case("2026-11-08 ki clinic closed.", {"hours_claims": [{"day": "2026-11-08", "state": "CLOSED"}]}),
    Case(
        "Evening 5 PM to 9 PM open.", {"hours_claims": [{"day": "today", "open": "17:00", "close": "21:00"}]}
    ),
    Case("We are closed right now.", TODAY_CLOSED, now=TUESDAY_BREAK),
    Case("Tomorrow we open at 9:30 AM.", TOMORROW_OPEN_0930),
    Case("రేపు ఉదయం 9:30 కి తెరుస్తాము.", TOMORROW_OPEN_0930),
    Case("कल सुबह साढ़े नौ बजे खुलेगा।", TOMORROW_OPEN_0930),
    Case("Sunday 10 to 1 open.", {"hours_claims": [{"day": "sun", "open": "10:00", "close": "13:00"}]}),
]

HOURS_BLOCK = [
    Case("We are open now.", {}, BlockReason.BLOCKED_HOURS, "HOURS_NOT_DECLARED"),
    Case(
        "Today we open at 10 AM.",
        {"hours_claims": [{"day": "today", "open": "10:00", "close": "13:30"}]},
        BlockReason.BLOCKED_HOURS,
        "HOURS_NOT_IN_MAP",
    ),
    Case("We are open now.", TODAY_OPEN, BlockReason.BLOCKED_HOURS, "NOT_OPEN_NOW", now=TUESDAY_BREAK),
    Case("We are closed now.", TODAY_CLOSED, BlockReason.BLOCKED_HOURS, "NOT_CLOSED_NOW"),
    Case(
        "We are open now.",
        TODAY_CLOSED,
        BlockReason.BLOCKED_HOURS,
        "STATE_CONTRADICTS_CLAIM",
        now=TUESDAY_BREAK,
    ),
    Case("Today we open at 9 AM.", TODAY_MORNING_WINDOW, BlockReason.BLOCKED_HOURS, "TIME_NOT_DECLARED"),
    Case("We are open now.", TODAY_OPEN, BlockReason.BLOCKED_HOURS, "NOT_OPEN_NOW", now=HOLIDAY_SUNDAY),
    Case(
        "Sunday 9:30 to 1:30 open.",
        {"hours_claims": [{"day": "sun", "open": "09:30", "close": "13:30"}]},
        BlockReason.BLOCKED_HOURS,
        "HOURS_NOT_IN_MAP",
    ),
    Case(
        "Sunday closed sir.",
        {"hours_claims": [{"day": "sun", "state": "CLOSED"}]},
        BlockReason.BLOCKED_HOURS,
        "NOT_CLOSED_THAT_DAY",
    ),
    Case("ఈ రోజు క్లినిక్ మూసి ఉంది.", {}, BlockReason.BLOCKED_HOURS),
    Case("आज क्लिनिक बंद है।", {}, BlockReason.BLOCKED_HOURS),
    Case(
        "Open at 9:30.",
        {"hours_claims": [{"day": "2026-13-45", "open": "09:30"}]},
        BlockReason.BLOCKED_HOURS,
        "INVALID_DAY",
    ),
]


@pytest.mark.parametrize("case", HOURS_PASS, ids=ids(HOURS_PASS))
def test_hours_pass(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


@pytest.mark.parametrize("case", HOURS_BLOCK, ids=ids(HOURS_BLOCK))
def test_hours_block(case: Case, maps: CompiledMaps, session: SessionFacts) -> None:
    run(case, maps, session)


# ---------------------------------------------------------------------------
# Counts for acceptance test 3 (each list holds at least 10)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "cases"),
    [
        ("range pass", RANGE_PASS),
        ("range block", RANGE_BLOCK),
        ("duration pass", DURATION_PASS),
        ("duration block", DURATION_BLOCK),
        ("date pass", DATE_PASS),
        ("date block", DATE_BLOCK),
        ("address pass", ADDRESS_PASS),
        ("address block", ADDRESS_BLOCK),
        ("callback pass", CALLBACK_PASS),
        ("callback block", CALLBACK_BLOCK),
        ("hours pass", HOURS_PASS),
        ("hours block", HOURS_BLOCK),
    ],
)
def test_each_category_has_at_least_ten_cases(name: str, cases: list[Case]) -> None:
    assert len(cases) >= 10, name
