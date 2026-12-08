"""The Voice Lab's test employee: set up from a free brief, changed on request, run as a Sandbox call."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest
from pipeline.employee_brief import frame_employee, sanitize_employee
from tenant_facts import build_playground_facts

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    DataResidency,
    LlmStreamEvent,
    LlmStreamRequest,
    LlmTextDelta,
)


class _Model:
    adapter_name = "vertex_fake"
    residency = DataResidency.INDIA

    def __init__(self, *answers: str) -> None:
        self._answers = list(answers)
        self.requests: list[LlmStreamRequest] = []

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        self.requests.append(request)
        yield LlmTextDelta(self._answers.pop(0))


# What a model might send back for "a dental clinic in Vizag, Ravi calls patients due for cleaning".
_ANSWER = {
    "brand_name": "Smile Dental",
    "business_type": "dental clinic",
    "persona_name": "Ravi",
    "gender": "Male",
    "agent_role": "appointment_reminder",
    "primary_language": "te-IN",
    "language_mode": "strict",
    "persona_description": "Ravi is calm and friendly.",
    "call_purpose": "Remind patients their cleaning is due and book a slot.",
    "system_instructions": "- Speak simple Telugu.\n\n- Keep sentences short.",
    "custom_greeting": "నమస్కారం అండి, నేను {brand} నుండి {persona}.",
    "about_lines": ["We also offer teeth whitening."],
    "items": [
        {
            "name": "Cleaning | scaling",
            "price_inr": 800,
            "duration_mins": 45,
            "synonyms": ["cleaning", "క్లీనింగ్"],
        },
        {"name": "Root canal", "price_inr": None, "min_price_inr": 4000, "max_price_inr": 6000},
        {"name": "Teeth whitening", "price_inr": None},
    ],
    "offers": ["20% off cleaning till 31 December"],
    "policies": [{"key": "UPI accepted", "value": "yes"}, {"key": "home visit", "value": False}],
    "address": "",
    "hours": [
        {"days": ["Monday", "tue", "wed", "thu", "fri", "sat"], "opens": "9:00", "closes": "13:00"},
        {"days": ["mon", "tue", "wed", "thu", "fri", "sat"], "opens": "17:00", "closes": "21:00"},
        {"days": ["sun"], "opens": "14:00", "closes": "10:00"},
        {"days": ["someday"], "opens": "10:00", "closes": "12:00"},
    ],
    "test_questions": ["Cleaning ki entha avutundi?"],
    "missing": ["Address"],
    "changes": "",
}


@pytest.mark.asyncio
async def test_a_brief_becomes_an_employee_with_only_the_facts_it_gives() -> None:
    model = _Model("not json at all", "```json\n" + json.dumps(_ANSWER, ensure_ascii=False) + "\n```")
    employee = await frame_employee(llm=model, model="gemini-3.5-flash", brief="Smile Dental, Vizag ...")

    request = model.requests[0]
    assert request.location == VERTEX_INDIA_LOCATION
    assert request.contents[0].text.startswith("BRIEF:\n")
    # The first answer was not JSON, so the model was asked once more.
    assert len(model.requests) == 2
    assert (employee["gender"], employee["agent_role"], employee["language_mode"]) == (
        "male",
        "APPOINTMENT_REMINDER",
        "STRICT",
    )
    cleaning, root_canal = employee["items"]
    # A "|" would split the page's "name | price | minutes | synonyms" line.
    assert cleaning["name"] == "Cleaning / scaling"
    assert (root_canal["min_price_inr"], root_canal["max_price_inr"], root_canal["price_inr"]) == (
        4000,
        6000,
        None,
    )
    # A service without a price is not a priced item: it is listed as missing instead.
    assert employee["missing"] == ["Address", "Price of Teeth whitening"]
    assert employee["policies"] == [
        {"key": "upi_accepted", "value": True},
        {"key": "home_visit", "value": False},
    ]
    # A lunch break is two ranges; one that closes before it opens, or names no day, is dropped.
    six_days = ["mon", "tue", "wed", "thu", "fri", "sat"]
    assert employee["hours"] == [
        {"days": six_days, "opens": "09:00", "closes": "13:00"},
        {"days": six_days, "opens": "17:00", "closes": "21:00"},
    ]
    assert employee["system_instructions"] == "- Speak simple Telugu.\n- Keep sentences short."
    # The model sometimes sends rules as a list, or a list as one string: neither shows up as code.
    reshaped = sanitize_employee(
        {"system_instructions": ["- Ask the day first.", " - Be brief. "], "offers": "A\nB"}
    )
    assert (reshaped["system_instructions"], reshaped["offers"]) == (
        "- Ask the day first.\n- Be brief.",
        ["A", "B"],
    )


@pytest.mark.asyncio
async def test_a_change_keeps_the_employee_and_reads_the_last_test() -> None:
    changed = {**_ANSWER, "changes": "Ravi now offers the 20% offer only once."}
    model = _Model(json.dumps(changed, ensure_ascii=False))
    employee = await frame_employee(
        llm=model,
        model="gemini-3.5-flash",
        brief="Smile Dental, Vizag ...",
        current=_ANSWER,
        change="He pushed the offer three times. Once is enough.",
        last_test="Employee: 20% off!\nCaller: OK.\nEmployee: Remember, 20% off!",
    )
    prompt = model.requests[0].contents[0].text
    assert prompt.index("ORIGINAL BRIEF:") < prompt.index("CURRENT EMPLOYEE:") < prompt.index("LAST TEST:")
    assert prompt.rstrip().endswith("He pushed the offer three times. Once is enough.")
    # The scratch fields of the last answer are not sent back as part of the employee.
    assert '"test_questions"' not in prompt
    assert employee["changes"] == "Ravi now offers the 20% offer only once."


def test_the_sandbox_call_uses_the_employee_and_invents_nothing() -> None:
    facts = build_playground_facts(
        {
            "brand_name": "Smile Dental",
            "persona_name": "Ravi",
            "gender": "male",
            "agent_role": "APPOINTMENT_REMINDER",
            "primary_language": "te-IN",
            "language_mode": "STRICT",
            "guardrail_mode": "CONVERSATIONAL_GROUNDED",
            "items_text": "Cleaning | 800 | 45 | cleaning\nRoot canal | 4000-6000 | | rct",
            "policies_text": "",
            "offers_text": "20% off cleaning till 31 December",
            "address": "",
            "hours": [
                {"days": ["mon", "sat"], "opens": "09:00", "closes": "20:00"},
                {"days": ["sun"], "opens": "10:00", "closes": "14:00"},
                {"days": ["mon"], "opens": "19:00", "closes": "21:30"},
            ],
        }
    )
    document = facts.data.document
    assert facts.agent_gender == "male"
    assert document["entity_price_map"]["ROOT_CANAL"] == {
        "price_type": "RANGE_REQUIRES_INSPECTION",
        "negotiable": False,
        "min": 4000,
        "max": 6000,
    }
    # No address and no policies were given, so the call has none: it does not borrow the sample's.
    assert "FACT.address" not in document["fact_map"]
    assert set(document["policy_claim_map"]) == {"max_discount_pct"}
    # Sunday keeps its own hours, overlapping ranges on Monday join, and an unnamed day is closed.
    weekly = document["hours_map"]["weekly"]
    assert (weekly["mon"], weekly["sat"], weekly["sun"]) == (
        [["09:00", "21:30"]],
        [["09:00", "20:00"]],
        [["10:00", "14:00"]],
    )
    assert weekly["tue"] == []
    # With no hours at all the sample week stands in, since an empty one would say "closed every day".
    sample = build_playground_facts({"brand_name": "Smile Dental", "hours": []}).data.document
    assert sample["hours_map"]["weekly"]["mon"] == [["09:30", "20:00"]]
    assert "20% off cleaning till 31 December" in facts.system_instruction
