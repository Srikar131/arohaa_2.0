"""A business picks its employee's voice from its plan's list; the engine is set by the gateway."""

from __future__ import annotations

import pytest
from customer_store import CUSTOMER_VOICE_CATALOG
from finops_store import _normalize_voice_profile
from plan_voices import (
    VoiceNotOnPlanError,
    business_voice_config,
    current_voice,
    default_voice_choice,
    plan_voice_menu,
    voice_cards,
)
from routes.customer import _preview_problem

FOUNDER_MENU = [
    {"engine": "cartesia", "id": "c-1", "name": "Arushi", "gender": "feminine", "languages": ["hi-IN"]},
    {"engine": "cartesia", "id": "c-2", "name": "Ravi", "gender": "male", "languages": ["en-IN"]},
    {"engine": "sarvam", "id": "tarun_te_narration", "name": "Tarun", "gender": "male"},
]


def test_a_plan_offers_its_own_list_and_pairs_each_voice_within_one_engine() -> None:
    profile = _normalize_voice_profile({"voice_menu": FOUNDER_MENU})
    cards = {card["key"]: card for card in voice_cards(plan_voice_menu(profile, CUSTOMER_VOICE_CATALOG))}
    assert list(cards) == ["cartesia:c-1", "cartesia:c-2", "sarvam:tarun_te_narration"]
    arushi = cards["cartesia:c-1"]
    assert (arushi["gender"], arushi["outside_india"]) == ("female", True)
    # Cartesia speaks all three languages in her one voice.
    assert arushi["voices"] == {"te-IN": "c-1", "hi-IN": "c-1", "en-IN": "c-1"}
    assert arushi["languages"] == ["te-IN", "hi-IN", "en-IN"]
    tarun = cards["sarvam:tarun_te_narration"]
    assert tarun["languages"] == ["te-IN"]
    assert tarun["voices"] == {
        "te-IN": "tarun_te_narration",
        "hi-IN": "aditya_hi_sales",
        "en-IN": "dev_en_conversational",
    }
    # A plan without a list offers the India-hosted Sarvam voices, named without model labels.
    default = {card["key"]: card for card in voice_cards(plan_voice_menu({}, CUSTOMER_VOICE_CATALOG))}
    assert default["sarvam_v3:priya"]["name"] == "Priya"
    assert not any(card["outside_india"] for card in default.values())
    with pytest.raises(ValueError, match="unknown voice engine"):
        _normalize_voice_profile({"voice_menu": [{"engine": "openai", "id": "alloy"}]})


def test_a_business_saves_only_a_voice_on_its_plan_and_never_an_engine() -> None:
    cards = voice_cards(plan_voice_menu({"voice_menu": FOUNDER_MENU}, CUSTOMER_VOICE_CATALOG))
    current = {
        "tts_engine": "sarvam",
        "voices": {"te-IN": "kavitha_te_conversation"},
        "call_mode": "PIPELINE",
    }
    # Engine and voices sent by the browser are ignored; the business's own choices are kept.
    kept = business_voice_config(
        {"tts_engine": "elevenlabs", "voices": {"te-IN": "x"}, "pace": 1.08}, current, cards
    )
    assert (kept["tts_engine"], kept["voices"], kept["pace"]) == ("sarvam", current["voices"], 1.08)
    chosen = business_voice_config({"voice_key": "cartesia:c-1", "gender": "male"}, current, cards)
    assert chosen["tts_engine"] == "cartesia"
    assert chosen["voices"]["hi-IN"] == "c-1"
    assert (chosen["gender"], chosen["voice_name"], chosen["unified_voice"]) == ("female", "Arushi", True)
    with pytest.raises(VoiceNotOnPlanError):
        business_voice_config({"voice_key": "elevenlabs:someone-else"}, current, cards)
    # A new hire gets the plan's list voice of the gender asked for, in its first language.
    hire = default_voice_choice(cards, {}, gender="male", primary_language="te-IN")
    assert hire is not None
    assert hire["voice_key"] == "sarvam:tarun_te_narration"
    # A voice the Control Room set that is not on the list is reported as such, by name.
    now = current_voice(
        {"tts_engine": "cartesia", "voices": {"te-IN": "clone-9"}},
        {},
        cards,
        primary_language="te-IN",
        known_names={"cartesia:clone-9": "Srikar"},
    )
    assert (now["key"], now["on_plan"], now["name"]) == (None, False, "Srikar")


def test_a_business_reads_what_to_do_when_a_voice_cannot_be_played() -> None:
    message = _preview_problem(
        "Sarvam, your cloned voices closed the session: 400: ref_audio exceeds the 15 second limit (17.9s sent)"
    )
    assert "Choose another voice" in message
    assert not any(word in message for word in ("Sarvam", "400", "ref_audio"))
    deleted = _preview_problem("Sarvam, your cloned voices closed the session: 400: Voice not found.")
    assert deleted.startswith("This voice no longer exists")
    assert "Try again" in _preview_problem("Cartesia Sonic sent no audio in time.")
