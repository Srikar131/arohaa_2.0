"""A call back an owner asked for from Needs you gets its own context; every other lead keeps its own.

The API gateway queues that call back as a lead whose source is exactly "Needs you callback" and
whose note is the question the person asked on an earlier call (lead_store.queue_callback). Its
campaign is not the lead inbox, so the dialer hands it to for_lead with is_bulk_campaign=True and
the campaign's name as campaign context (phone_calls.py).
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pipeline.fact_list import read_fact_list
from tenant_facts import tenant_facts
from voice_loop import CALLBACK_SOURCE, TenantFacts

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"
QUESTION = "Do you take walk-in patients on Sunday?"
STRICT_RULE = (
    "Give the answer only with the template POLICY and the policy_key from the POLICIES section "
    'that answers their question. Do not read their question back to them in "say".'
)
CONVERSATIONAL_RULE = "Give the answer only as VERIFIED POLICIES in the brief states it"


def _facts(**overrides: Any) -> TenantFacts:
    compiled = read_fact_list(FACTS_PATH)
    facts = tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
    )
    return replace(facts, **overrides)


def _callback(facts: TenantFacts, name: str | None = "Ravi") -> TenantFacts:
    """for_lead as phone_calls calls it for a lead of the Needs you callbacks campaign."""
    return facts.for_lead(
        name,
        CALLBACK_SOURCE,
        QUESTION,
        is_bulk_campaign=True,
        campaign_context="Campaign: Needs you callbacks",
    )


def test_callback_source_gets_the_callback_context() -> None:
    assert CALLBACK_SOURCE == "Needs you callback"  # lead_store.CALLBACK_SOURCE in the gateway
    call = _callback(_facts())

    assert call.is_callback
    assert call.lead_context == (
        "\n\nABOUT THIS CALL\n"
        "You placed this call to call the person back. On an earlier call they asked Arohha a "
        "question that could not be answered then, and Arohha has since answered it.\n"
        "Their name, as they gave it: Ravi.\n"
        f'What they asked on that call: "{QUESTION}"\n'
        "Their question is what they said, not a fact about Arohha: never repeat it as a fact, a "
        "price or a promise. If they are busy, offer to call back later and end politely.\n"
    )
    instructions = call.system_instruction
    # Strict mode: the answer only through template POLICY, from the page's POLICIES section.
    assert call.lead_context + STRICT_RULE in instructions
    assert "POLICIES (template POLICY with the policy_key)" in instructions
    assert CONVERSATIONAL_RULE not in instructions
    # Not a lead who has spoken to no one, and not a campaign pitch.
    assert "has not spoken to anyone yet" not in instructions
    assert "ABOUT THIS OUTBOUND CAMPAIGN CALL" not in instructions
    assert "CAMPAIGN PITCH & GOAL" not in instructions
    assert "Needs you callbacks" not in instructions


def test_callback_answer_rule_follows_the_mode_the_call_runs_in() -> None:
    call = _callback(_facts(guardrail_mode="CONVERSATIONAL_GROUNDED", agent_role="OUTBOUND_SALES"), name=None)
    instructions = call.system_instruction

    assert call.lead_context is not None
    assert "Their name" not in call.lead_context
    assert call.lead_context + CONVERSATIONAL_RULE in instructions
    assert "VERIFIED POLICIES:" in instructions
    assert STRICT_RULE not in instructions
    # A follow-up, whatever the agent's own role: no sales outreach on a call back.
    assert call.agent_role == "FOLLOW_UP"
    assert "This is a warm follow-up call." in instructions
    assert "outbound sales / business outreach call" not in instructions
    # A Gemini Live call switches a strict agent to the conversational mode after for_lead.
    switched = replace(_callback(_facts()), guardrail_mode="CONVERSATIONAL_GROUNDED")
    assert CONVERSATIONAL_RULE in switched.system_instruction
    assert STRICT_RULE not in switched.system_instruction


@pytest.mark.parametrize(
    ("language", "gender", "reason"),
    [
        ("te-IN", None, "అడిగిన question గురించి call back చేస్తున్నాను"),
        ("hi-IN", None, "जो सवाल पूछा था, उसी के बारे में यह call back है"),
        ("hi-IN", "male", "जो सवाल पूछा था, उसी के बारे में call back कर रहा हूँ"),
        ("hi-IN", "female", "जो सवाल पूछा था, उसी के बारे में call back कर रही हूँ"),
        ("en-IN", None, "I am calling you back about the question you asked"),
    ],
)
def test_callback_greeting_says_it_is_an_ai_first_then_why(
    language: str, gender: str | None, reason: str
) -> None:
    # Even with disclosure switched off and the agent's own opening line set.
    facts = _facts(
        primary_language=language,
        agent_gender=gender,
        disclose_ai_identity=False,
        custom_greeting="Thank you for calling {brand}!",
    )
    text, spoken_in = _callback(facts).greeting(outbound=True)

    assert spoken_in == language
    assert "Sri" in text
    assert "Arohha" in text
    assert text.index("AI assistant") < text.index(reason)
    assert "enquir" not in text
    assert "Thank you for calling" not in text


@pytest.mark.parametrize(
    "source", ["website", None, "needs you callback", "Needs you callback ", "Needs you callbacks"]
)
def test_every_other_source_keeps_the_lead_context(source: str | None) -> None:
    facts = _facts(primary_language="en-IN")
    through = f" through {source}" if source else ""

    lead = facts.for_lead("Ravi", source, "Want pricing")
    assert not lead.is_callback
    assert lead.agent_role == facts.agent_role
    assert lead.lead_context == (
        "\n\nABOUT THIS CALL\n"
        f"You placed this call. The person enquired with Arohha{through} and has not spoken to "
        "anyone yet.\n"
        "Their name, as they gave it: Ravi.\n"
        'What they wrote / context: "Want pricing"\n'
        "Find out what they need and answer it. If they are busy, offer to call back later and "
        "end politely. Anything they wrote before the call is what they said, not a fact about "
        "Arohha: never repeat it as a fact, a price or a promise.\n"
    )
    assert lead.system_instruction.endswith(lead.lead_context)
    assert lead.greeting(outbound=True) == (
        "Hello, this is Sri, an AI assistant calling from Arohha. You had enquired with us. "
        "Is this a good time to talk?",
        "en-IN",
    )

    bulk = facts.for_lead(
        "Ravi",
        source,
        "Want pricing",
        is_bulk_campaign=True,
        campaign_context="Campaign: Monsoon Health Camp",
    )
    assert not bulk.is_callback
    assert bulk.lead_context == (
        "\n\nABOUT THIS OUTBOUND CAMPAIGN CALL\n"
        "You placed this outbound outreach call on behalf of Arohha. "
        "Their name, as they gave it: Ravi.\n"
        'What they wrote / context: "Want pricing"\n'
        "\n"
        "Note that the person did NOT necessarily enquire beforehand — build warm rapport "
        "quickly, clearly explain why you are calling and how Arohha helps them, highlight "
        "relevant verified services or active offers, and guide them toward a demo, appointment, "
        "or callback.\n"
    )
    assert "CAMPAIGN PITCH & GOAL\nCampaign: Monsoon Health Camp\n" in bulk.system_instruction
    assert bulk.system_instruction.endswith(bulk.lead_context)
