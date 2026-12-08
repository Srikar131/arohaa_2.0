"""The voices a business may choose for its AI employees: the voice list of its plan.

A plan names the voices its businesses can pick in ``voice_profile.voice_menu``. Each entry is
one voice of one voice engine, saved with the name, gender and languages the Control Room saw
when it was added. A plan without a list offers the India-hosted Sarvam voices the Business
Portal has always offered (``CUSTOMER_VOICE_CATALOG``).

The Business Portal shows these voices by name, gender and language only. When a business picks
one, the gateway sets the engine itself (``resolve_voice_choice``), so a business never chooses
an engine or a model, and never saves a voice its plan does not offer.

A call speaks with one engine. Every engine but Sarvam Bulbul v4 speaks all three languages in
any of its voices, so such a voice is used for the whole call. A Bulbul v4 voice speaks one
language; it is paired with v4 voices of the same gender for the others, from the plan's list
first.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final

VOICE_LANGS: Final = ("te-IN", "hi-IN", "en-IN")
# True where the engine keeps the text it speaks in India (apps/voice-orchestrator/engines.py).
ENGINE_IN_INDIA: Final[Mapping[str, bool]] = {
    "sarvam": True,
    "sarvam_v3": True,
    "sarvam_clone": True,
    "cartesia": False,
    "elevenlabs": False,
}
MENU_LIMIT: Final = 200
# The plan's default voices when it names none (finops_store._DEFAULT_VOICE_PROFILE).
DEFAULT_PLAN_VOICES: Final[Mapping[str, str]] = {
    "te-IN": "kavitha_te_conversation",
    "hi-IN": "simran_hi_conversation",
    "en-IN": "simran_en_conversation",
}
# The Sarvam Bulbul v4 voices a v4 voice is paired with when the plan lists none of a language.
_SARVAM_V4_PAIRS: Final[Mapping[str, Mapping[str, str]]] = {
    "female": DEFAULT_PLAN_VOICES,
    "male": {"te-IN": "tarun_te_narration", "hi-IN": "aditya_hi_sales", "en-IN": "dev_en_conversational"},
}
# A Bulbul v4 voice id names its language: kavitha_te_conversation speaks Telugu.
_V4_LANGUAGE = re.compile(r"_(te|hi|en)_")
_NAME_SUFFIX = re.compile(r"\s*\((?:v\d+|multilingual)\)\s*$", re.IGNORECASE)
# The keys of an employee's voice_config that only the gateway sets for a business: from the
# voice it picked on its plan's list, or left as the Control Room set them.
SERVER_VOICE_KEYS: Final = frozenset(
    {
        "tts_engine",
        "voices",
        "unified_voice",
        "voice_key",
        "voice_name",
        "call_mode",
        "gemini_live_model",
        "gemini_live_voice",
    }
)


class VoiceNotOnPlanError(ValueError):
    """The voice a business asked for is not on its plan's list."""


def voice_key(engine: str, voice_id: str) -> str:
    return f"{engine}:{voice_id}"


def _gender(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    if text.startswith(("female", "feminine", "woman")):
        return "female"
    if text.startswith(("male", "masculine", "man")):
        return "male"
    return ""


def _text(raw: Any, limit: int) -> str:
    return str(raw or "").strip()[:limit]


def _languages(engine: str, voice_id: str, raw: Any) -> list[str]:
    """The languages a voice speaks on a call: one for a Bulbul v4 voice, else all three."""
    if engine != "sarvam":
        return list(VOICE_LANGS)
    match = _V4_LANGUAGE.search(voice_id)
    if match:
        return [f"{match.group(1)}-IN"]
    listed = [lang for lang in VOICE_LANGS if isinstance(raw, list | tuple) and lang in raw]
    return listed or list(VOICE_LANGS)


def _v4_name(voice_id: str) -> str:
    return voice_id.split("_", 1)[0].capitalize() or voice_id


def normalize_voice_menu(raw: Any) -> list[dict[str, Any]]:
    """A plan's voice list as it is stored. Raises ValueError for a voice that cannot be used."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("voice_menu must be a list of voices")
    if len(raw) > MENU_LIMIT:
        raise ValueError(f"a plan can list at most {MENU_LIMIT} voices")
    menu: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise ValueError("each voice in voice_menu needs an engine and an id")
        engine = _text(item.get("engine"), 40)
        voice_id = _text(item.get("id"), 120)
        if engine not in ENGINE_IN_INDIA:
            raise ValueError(f"voice_menu names an unknown voice engine: {engine!r}")
        if not voice_id:
            raise ValueError("each voice in voice_menu needs an id")
        if (engine, voice_id) in seen:
            continue
        seen.add((engine, voice_id))
        menu.append(
            {
                "engine": engine,
                "id": voice_id,
                "name": _text(item.get("name"), 80) or voice_id,
                "style": _text(item.get("style"), 80),
                "gender": _gender(item.get("gender")),
                "languages": _languages(engine, voice_id, item.get("languages")),
                "clone": item.get("clone") is True,
            }
        )
    return menu


def catalog_menu(catalog: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The list a plan without its own offers: the Sarvam voices of the given catalogue."""
    entries: dict[tuple[str, str], dict[str, Any]] = {}
    for lang in VOICE_LANGS:
        for item in catalog.get(lang, ()):
            engine = str(item.get("engine") or "sarvam")
            voice_id = str(item.get("id") or "")
            if not voice_id or engine not in ENGINE_IN_INDIA:
                continue
            entry = entries.get((engine, voice_id))
            if entry is None:
                name = _NAME_SUFFIX.sub("", str(item.get("name") or voice_id)).strip()
                entry = {
                    "engine": engine,
                    "id": voice_id,
                    "name": name or voice_id,
                    "style": str(item.get("style") or "").replace("· v3", "").strip(" ·"),
                    "gender": _gender(item.get("gender")),
                    "languages": [],
                    "clone": False,
                }
                entries[(engine, voice_id)] = entry
            if lang not in entry["languages"]:
                entry["languages"].append(lang)
    return list(entries.values())


def plan_voice_menu(
    voice_profile: Mapping[str, Any] | None, catalog: Mapping[str, Sequence[Mapping[str, Any]]]
) -> list[dict[str, Any]]:
    """The voices a plan offers: its own list, or the default Sarvam list when it has none."""
    raw = (voice_profile or {}).get("voice_menu")
    try:
        menu = normalize_voice_menu(raw) if raw else []
    except ValueError:
        menu = []
    return menu or catalog_menu(catalog)


def _v4_partner(menu: Sequence[Mapping[str, Any]], gender: str, lang: str) -> tuple[str, str]:
    """The Bulbul v4 voice that speaks ``lang`` beside a v4 voice of ``gender``."""
    speaking = [entry for entry in menu if entry["engine"] == "sarvam" and lang in entry["languages"]]
    for entry in speaking:
        if entry["gender"] == gender or not gender:
            return str(entry["id"]), str(entry["name"])
    fallback = _SARVAM_V4_PAIRS[gender or "female"][lang]
    return fallback, _v4_name(fallback)


def voice_cards(
    menu: Sequence[Mapping[str, Any]], available_engines: set[str] | None = None
) -> list[dict[str, Any]]:
    """The voices to show a business, each with the voice it uses in every language.

    ``available_engines``, when known, drops the voices of an engine the voice worker cannot
    use right now, so a business is never offered a voice that would fail on a call.
    """
    cards: list[dict[str, Any]] = []
    for entry in menu:
        engine = str(entry["engine"])
        if available_engines is not None and engine not in available_engines:
            continue
        voices: dict[str, str] = {}
        names: dict[str, str] = {}
        for lang in VOICE_LANGS:
            if lang in entry["languages"]:
                voices[lang], names[lang] = str(entry["id"]), str(entry["name"])
            else:
                voices[lang], names[lang] = _v4_partner(menu, str(entry["gender"]), lang)
        cards.append(
            {
                "key": voice_key(engine, str(entry["id"])),
                "name": str(entry["name"]),
                "style": str(entry.get("style") or ""),
                "gender": str(entry["gender"]),
                "languages": list(entry["languages"]),
                "outside_india": not ENGINE_IN_INDIA[engine],
                "clone": bool(entry.get("clone")),
                "voices": voices,
                "voice_names": names,
            }
        )
    return cards


def resolve_voice_choice(cards: Sequence[Mapping[str, Any]], key: str) -> dict[str, Any] | None:
    """The voice settings to save for a voice on the list, or None if it is not on it."""
    card = next((card for card in cards if card["key"] == key), None)
    if card is None:
        return None
    voices = dict(card["voices"])
    choice: dict[str, Any] = {
        "voice_key": key,
        "voice_name": card["name"],
        "tts_engine": key.split(":", 1)[0],
        "voices": voices,
        "unified_voice": len(set(voices.values())) == 1,
    }
    if card["gender"]:
        choice["gender"] = card["gender"]
    return choice


def business_voice_config(
    asked: Mapping[str, Any], current: Mapping[str, Any], cards: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """The voice_config to save when a business saves its employee's settings.

    The engine, the voices, the call mode and the like stay as they are, or come from the voice
    the business picked (``voice_key``), which must be on its plan's list. The business's own
    choices (pace, tone, language mode, background sound) are kept as sent. Raises
    VoiceNotOnPlanError for a voice its plan does not offer.
    """
    saved = {key: value for key, value in asked.items() if key not in SERVER_VOICE_KEYS}
    for key in SERVER_VOICE_KEYS:
        if key in current:
            saved[key] = current[key]
    if saved.get("gender") not in {"male", "female"}:
        saved.pop("gender", None)
        if current.get("gender") in {"male", "female"}:
            saved["gender"] = current["gender"]
    asked_key = asked.get("voice_key")
    if isinstance(asked_key, str) and asked_key.strip() and asked_key.strip() != current.get("voice_key"):
        choice = resolve_voice_choice(cards, asked_key.strip())
        if choice is None:
            raise VoiceNotOnPlanError("that voice is not on your plan")
        saved.update(choice)
    return saved


def default_voice_choice(
    cards: Sequence[Mapping[str, Any]],
    voice_profile: Mapping[str, Any] | None,
    *,
    gender: str,
    primary_language: str,
) -> dict[str, Any] | None:
    """The voice a newly hired employee starts with: the plan's own voice when it suits the
    gender asked for, else the first voice on the list of that gender and language."""
    profile = voice_profile or {}
    plan_engine = str(profile.get("tts_engine") or "sarvam")
    raw_voices = profile.get("voices")
    plan_voices: Mapping[str, Any] = raw_voices if isinstance(raw_voices, Mapping) else {}
    plan_key = voice_key(
        plan_engine, str(plan_voices.get(primary_language) or DEFAULT_PLAN_VOICES.get(primary_language, ""))
    )
    speaking = [card for card in cards if primary_language in card["languages"]]
    rounds = (
        [card for card in speaking if card["key"] == plan_key and card["gender"] in {gender, ""}],
        [card for card in speaking if card["key"].startswith(f"{plan_engine}:") and card["gender"] == gender],
        [card for card in speaking if card["gender"] == gender],
        speaking,
    )
    for found in rounds:
        if found:
            return resolve_voice_choice(cards, str(found[0]["key"]))
    return None


def current_voice(
    voice_config: Any,
    voice_profile: Mapping[str, Any] | None,
    cards: Sequence[Mapping[str, Any]],
    *,
    primary_language: str,
    known_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The voice an employee speaks with now, and whether it is on its plan's list.

    ``known_names`` maps voice keys to names (from the voice worker's catalogue), for a voice
    the Control Room set that is not on the plan's list.
    """
    config: Mapping[str, Any] = voice_config if isinstance(voice_config, Mapping) else {}
    profile = voice_profile or {}
    engine = str(config.get("tts_engine") or profile.get("tts_engine") or "sarvam")
    raw_plan = profile.get("voices")
    plan_voices: Mapping[str, Any] = raw_plan if isinstance(raw_plan, Mapping) else {}
    raw_agent = config.get("voices")
    agent_voices: Mapping[str, Any] = raw_agent if isinstance(raw_agent, Mapping) else {}
    voices = {
        lang: str(agent_voices.get(lang) or plan_voices.get(lang) or DEFAULT_PLAN_VOICES[lang])
        for lang in VOICE_LANGS
    }
    by_key = {str(card["key"]): card for card in cards}
    card = by_key.get(str(config.get("voice_key") or ""))
    if card is None:
        lang = primary_language if primary_language in voices else "te-IN"
        card = by_key.get(voice_key(engine, voices[lang]))
    names: dict[str, str] = {}
    for lang in VOICE_LANGS:
        key = voice_key(engine, voices[lang])
        if key in by_key:
            names[lang] = str(by_key[key]["name"])
        elif known_names and key in known_names:
            names[lang] = known_names[key]
        elif engine == "sarvam":
            names[lang] = _v4_name(voices[lang])
        else:
            names[lang] = str(config.get("voice_name") or "Custom voice")
    gender = config.get("gender")
    return {
        "key": card["key"] if card is not None else None,
        "name": card["name"] if card is not None else names.get(primary_language, names["te-IN"]),
        "on_plan": card is not None,
        "outside_india": not ENGINE_IN_INDIA.get(engine, True),
        "voice_names": names,
        "gender": gender if gender in {"male", "female"} else "",
    }
