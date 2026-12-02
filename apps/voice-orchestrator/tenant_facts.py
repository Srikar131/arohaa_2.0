"""Reads a tenant's active fact list from the database at the start of a call."""

from __future__ import annotations

import contextlib
import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

import asyncpg
from agents.tools import LiveToolSpec, parse_live_tools
from call_session import (
    ASR_LANGUAGES,
    ASR_MODEL,
    EMOTION_STYLES,
    PACE_MAX,
    PACE_MIN,
    VOICES,
    EngineOptions,
)
from engines import LLM_MODELS
from pipeline.answer_templates import LANGUAGES, TemplateData
from voice_loop import TenantFacts

from arohha_contracts.providers import SARVAM_REALTIME_ASR_MODELS

logger = logging.getLogger("tenant-facts")
_DISALLOWED_TOOLS = frozenset({"request_human_transfer", "transfer_to_human"})
_INDIA_TTS_ENGINES = frozenset({"sarvam", "sarvam_clone"})


class TenantFactsError(RuntimeError):
    """The tenant cannot take a call: it does not exist or has no active fact list."""


def _parse_agent_voice_config(raw_vc: Any) -> tuple[dict[str, str], str | None, str | None]:
    if isinstance(raw_vc, str):
        try:
            raw_vc = json.loads(raw_vc)
        except ValueError:
            raw_vc = None
    if not isinstance(raw_vc, Mapping):
        return {}, None, None
    gender_raw = raw_vc.get("gender")
    gender = (
        str(gender_raw).strip().lower()
        if isinstance(gender_raw, str) and str(gender_raw).strip().lower() in {"male", "female"}
        else None
    )
    mode_raw = raw_vc.get("language_mode")
    language_mode = (
        str(mode_raw).strip().upper()
        if isinstance(mode_raw, str) and str(mode_raw).strip().upper() in {"STRICT", "AUTO"}
        else None
    )
    voices: dict[str, str] = {}
    raw_voices = raw_vc.get("voices")
    if isinstance(raw_voices, Mapping):
        for lang in VOICES:
            cand = raw_voices.get(lang)
            if isinstance(cand, str) and cand.strip():
                voices[lang] = cand.strip()
    return voices, gender, language_mode


def _parse_agent_voice_extras(raw_vc: Any) -> dict[str, Any]:
    if isinstance(raw_vc, str):
        try:
            raw_vc = json.loads(raw_vc)
        except ValueError:
            return {}
    if not isinstance(raw_vc, Mapping):
        return {}
    extras: dict[str, Any] = {}
    if raw_vc.get("pace") is not None:
        with contextlib.suppress(TypeError, ValueError):
            extras["pace"] = max(PACE_MIN, min(PACE_MAX, round(float(raw_vc["pace"]), 2)))
    if raw_vc.get("emotion"):
        emo = str(raw_vc["emotion"]).strip().upper()
        if emo in EMOTION_STYLES:
            extras["emotion"] = emo
    if "barge_in" in raw_vc and raw_vc["barge_in"] is not None:
        extras["barge_in"] = raw_vc["barge_in"] is not False
    if raw_vc.get("silence_ms") is not None:
        with contextlib.suppress(TypeError, ValueError):
            extras["silence_ms"] = max(200, min(2000, int(raw_vc["silence_ms"])))
    return extras


def tenant_facts(
    slug: str,
    tenant_id: uuid.UUID | None,
    maps_document: Mapping[str, Any],
    canonical_json: Mapping[str, Any],
    prompt_prefix: str,
    *,
    industry_vertical: str = "GENERAL",
    phoneme_lexicon: tuple[tuple[str, str, str], ...] = (),
    agent_id: uuid.UUID | None = None,
    agent_instructions: str | None = None,
    agent_voices: Mapping[str, str] | None = None,
    agent_gender: str | None = None,
    tools_enabled: tuple[str, ...] = (),
    live_tools: tuple[LiveToolSpec, ...] = (),
    supported_languages: Sequence[str] | None = None,
    language_mode: str = "AUTO",
    agent_pace: float | None = None,
    agent_emotion: str | None = None,
    agent_barge_in: bool | None = None,
    agent_silence_ms: int | None = None,
) -> TenantFacts:
    """Build the call's view of a fact list from its stored columns."""
    identity = canonical_json["business_identity"]
    safe_tools = tuple(t for t in tools_enabled if t not in _DISALLOWED_TOOLS)
    primary = str(identity["primary_language"])
    if primary not in LANGUAGES:
        primary = "en-IN"
    raw_supported = tuple(lang for lang in (supported_languages or LANGUAGES) if lang in LANGUAGES)
    if language_mode == "STRICT":
        resolved_supported: tuple[str, ...] = (primary,)
    elif raw_supported:
        resolved_supported = (primary, *(lang for lang in raw_supported if lang != primary))
    else:
        resolved_supported = tuple(LANGUAGES)
    resolved_mode = "STRICT" if (language_mode == "STRICT" or len(resolved_supported) == 1) else "AUTO"
    return TenantFacts(
        slug=slug,
        tenant_id=tenant_id,
        data=TemplateData.from_document(maps_document),
        prompt_prefix=prompt_prefix,
        brand=str(identity["spoken_brand_name"]),
        persona=str(identity["ai_persona_name"]),
        primary_language=primary,
        supported_languages=resolved_supported,
        language_mode=resolved_mode,
        fact_graph_id=uuid.UUID(str(maps_document["fact_graph_id"])) if tenant_id is not None else None,
        industry_vertical=str(identity.get("category") or industry_vertical),
        phoneme_lexicon=phoneme_lexicon,
        agent_id=agent_id,
        agent_instructions=agent_instructions,
        agent_voices=dict(agent_voices or {}),
        agent_gender=agent_gender,
        tools_enabled=safe_tools,
        live_tools=live_tools,
        agent_pace=agent_pace,
        agent_emotion=agent_emotion,
        agent_barge_in=agent_barge_in,
        agent_silence_ms=agent_silence_ms,
    )


async def load_tenant_facts(
    slug: str,
    database_url: str,
    billing_database_url: str,
    *,
    agent_id: uuid.UUID | None = None,
    prefer_role: str | None = None,
) -> TenantFacts:
    """The active version for ``slug``.

    Only the platform role can look a tenant up by its slug. The fact list itself is read as
    the application role, inside the tenant's row-level-security scope.
    """
    platform = await asyncpg.connect(billing_database_url, timeout=10)
    try:
        tenant_row = await platform.fetchrow(
            "SELECT tenant_id, industry_vertical FROM tenants WHERE slug = $1 AND pii_erased_at IS NULL",
            slug,
        )
    finally:
        await platform.close()
    if tenant_row is None:
        raise TenantFactsError(f"there is no tenant {slug!r}")
    tenant_id = uuid.UUID(str(tenant_row["tenant_id"]))
    vertical = str(tenant_row["industry_vertical"] or "GENERAL")

    connection = await asyncpg.connect(database_url, timeout=10)
    try:
        async with connection.transaction():
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            row = await connection.fetchrow(
                """
                SELECT fact_graph_id, version_number, strict_bargaining_policy, canonical_json,
                       compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map,
                       fact_map, item_lexicon
                FROM tenant_fact_graphs WHERE status = 'ACTIVE'
                """
            )
            lexicon_rows = await connection.fetch(
                """
                SELECT raw_word_or_phrase, language_code, ipa_or_phonetic_override
                FROM tenant_phoneme_lexicons
                WHERE is_active
                """
            )
            agent_row = None
            try:
                if agent_id is not None:
                    agent_row = await connection.fetchrow(
                        """
                        SELECT agent_id, persona_name, primary_language, supported_languages,
                               voice_config, system_instructions, tools_enabled, trigger_config
                        FROM tenant_agents
                        WHERE agent_id = $1 AND is_active AND deleted_at IS NULL
                        LIMIT 1
                        """,
                        agent_id,
                    )
                if agent_row is None:
                    agent_row = await connection.fetchrow(
                        """
                        SELECT agent_id, persona_name, primary_language, supported_languages,
                               voice_config, system_instructions, tools_enabled, trigger_config
                        FROM tenant_agents
                        WHERE is_active AND deleted_at IS NULL
                        ORDER BY ($1::text IS NOT NULL AND role = $1) DESC, updated_at DESC, created_at DESC
                        LIMIT 1
                        """,
                        prefer_role,
                    )
            except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
                agent_row = None
    finally:
        await connection.close()
    if row is None:
        raise TenantFactsError(f"tenant {slug!r} has no active fact list")
    phoneme_lexicon = tuple(
        (
            str(item["raw_word_or_phrase"]),
            str(item["language_code"]),
            str(item["ipa_or_phonetic_override"]),
        )
        for item in lexicon_rows
    )
    canonical = json.loads(row["canonical_json"])
    supported_langs: Sequence[str] | None = None
    if agent_row is not None:
        identity = canonical.get("business_identity")
        if isinstance(identity, dict):
            if agent_row["persona_name"]:
                identity["ai_persona_name"] = str(agent_row["persona_name"])
            if agent_row["primary_language"] in LANGUAGES:
                identity["primary_language"] = str(agent_row["primary_language"])
        raw_supp = agent_row["supported_languages"]
        if isinstance(raw_supp, Sequence) and not isinstance(raw_supp, (str, bytes)):
            supported_langs = [str(x) for x in raw_supp if str(x) in LANGUAGES]
    document = {
        "fact_graph_id": str(row["fact_graph_id"]),
        "version_number": row["version_number"],
        "bargaining_policy": row["strict_bargaining_policy"],
        "entity_price_map": json.loads(row["entity_price_map"]),
        "policy_claim_map": json.loads(row["policy_claim_map"]),
        "hours_map": json.loads(row["hours_map"]),
        "fact_map": json.loads(row["fact_map"]),
        "item_lexicon": json.loads(row["item_lexicon"]),
    }
    agent_voices: dict[str, str] = {}
    agent_gender: str | None = None
    language_mode = "AUTO"
    voice_extras: dict[str, Any] = {}
    live_tools: tuple[LiveToolSpec, ...] = ()
    if agent_row is not None:
        agent_voices, agent_gender, parsed_mode = _parse_agent_voice_config(agent_row["voice_config"])
        voice_extras = _parse_agent_voice_extras(agent_row["voice_config"])
        live_tools = parse_live_tools(agent_row["trigger_config"])
        if parsed_mode is not None:
            language_mode = parsed_mode
        elif supported_langs is not None and len(supported_langs) == 1:
            language_mode = "STRICT"
    return tenant_facts(
        slug,
        tenant_id,
        document,
        canonical,
        str(row["compiled_prompt_prefix"]),
        industry_vertical=vertical,
        phoneme_lexicon=phoneme_lexicon,
        agent_id=uuid.UUID(str(agent_row["agent_id"])) if agent_row is not None else None,
        agent_instructions=(
            str(agent_row["system_instructions"]).strip()
            if agent_row is not None and agent_row["system_instructions"]
            else None
        ),
        agent_voices=agent_voices,
        agent_gender=agent_gender,
        tools_enabled=tuple(agent_row["tools_enabled"] or ()) if agent_row is not None else (),
        live_tools=live_tools,
        supported_languages=supported_langs,
        language_mode=language_mode,
        agent_pace=voice_extras.get("pace"),
        agent_emotion=voice_extras.get("emotion"),
        agent_barge_in=voice_extras.get("barge_in"),
        agent_silence_ms=voice_extras.get("silence_ms"),
    )


def build_playground_facts(payload: Mapping[str, Any]) -> TenantFacts:
    """Compile an in-memory ``TenantFacts`` for Control Room Sandbox Playground (no DB required)."""
    brand = " ".join(str(payload.get("brand_name") or "Arohha Sandbox").split())[:120] or "Arohha Sandbox"
    persona = " ".join(str(payload.get("persona_name") or "Sri").split())[:40] or "Sri"
    primary_language = str(payload.get("primary_language") or "te-IN").strip()
    if primary_language not in LANGUAGES:
        primary_language = "en-IN"
    raw_mode = str(payload.get("language_mode") or "STRICT").strip().upper()
    language_mode = "STRICT" if raw_mode == "STRICT" else "AUTO"
    instructions = str(payload.get("system_instructions") or "").strip() or None
    about_raw = str(payload.get("about") or "").strip()
    about_lines = [
        re.sub(r"\d+", "", line).strip()
        for line in (about_raw.splitlines() if about_raw else [])
        if re.sub(r"\d+", "", line).strip()
    ]
    if not about_lines:
        about_lines = [f"{brand} helps callers with enquiries, pricing, timings, and appointments."]

    entity_price_map: dict[str, Any] = {}
    item_lexicon: dict[str, list[str]] = {}
    raw_items = payload.get("items_text")
    item_lines = (
        str(raw_items).splitlines()
        if isinstance(raw_items, str) and raw_items.strip()
        else [
            "General Consultation | 500 | 30 | consultation, checkup",
        ]
    )
    for idx, line in enumerate(item_lines, start=1):
        parts = [p.strip() for p in line.split("|")]
        name = parts[0] if parts else ""
        if not name:
            continue
        item_id = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:36] or f"ITEM_{idx}"
        digits = re.sub(r"[^0-9]", "", parts[1] if len(parts) > 1 else "0")
        price = int(digits) if digits else 0
        syns = [s.strip() for s in (parts[3].split(",") if len(parts) > 3 else []) if s.strip()]
        entry: dict[str, Any] = {"price_type": "FIXED", "negotiable": False, "exact": price}
        if len(parts) > 2 and parts[2]:
            dur = re.sub(r"[^0-9]", "", parts[2])
            if dur:
                entry["duration_mins"] = int(dur)
        entity_price_map[item_id] = entry
        item_lexicon[item_id] = [name, *syns]

    policy_claim_map: dict[str, Any] = {"max_discount_pct": 0}
    fact_map: dict[str, Any] = {
        "FACT.address": {"fact_type": "ADDRESS", "value": "Road No 12, Banjara Hills, Hyderabad 500034"},
        "FACT.callback_sla_minutes": {"fact_type": "DURATION_MINUTES", "value": 30},
        "FACT.say_discount_refusal_en": {
            "fact_type": "TEXT",
            "value": "Our price is fixed for everyone, so I cannot offer a discount.",
        },
        "FACT.say_discount_refusal_te": {
            "fact_type": "TEXT",
            "value": "మా price అందరికీ fixed అండి, discount ఇవ్వలేము.",
        },
        "FACT.say_discount_refusal_hi": {
            "fact_type": "TEXT",
            "value": "हमारा price सबके लिए fixed है, discount नहीं मिल सकता।",
        },
    }
    raw_policies = payload.get("policies_text")
    policy_lines = (
        str(raw_policies).splitlines()
        if isinstance(raw_policies, str) and raw_policies.strip()
        else ["parking_available | yes", "upi_accepted | yes"]
    )
    for line in policy_lines:
        parts = [p.strip() for p in line.split("|")]
        raw_k = parts[0] if parts else ""
        if not raw_k:
            continue
        pkey = re.sub(r"[^a-z0-9]+", "_", raw_k.lower()).strip("_")[:50]
        if not pkey:
            continue
        val_raw = (parts[1] if len(parts) > 1 else "yes").lower()
        val = val_raw in {"yes", "true", "1"}
        policy_claim_map[pkey] = val
        topic = pkey.replace("_", " ")
        fact_map[f"FACT.say_{pkey}_en"] = {
            "fact_type": "TEXT",
            "value": f"Yes, {topic} is available." if val else f"No, {topic} is not available.",
        }
        fact_map[f"FACT.say_{pkey}_te"] = {
            "fact_type": "TEXT",
            "value": f"అవును అండి, {topic} ఉంది." if val else f"లేదు అండి, {topic} లేదు.",
        }
        fact_map[f"FACT.say_{pkey}_hi"] = {
            "fact_type": "TEXT",
            "value": f"जी हाँ, {topic} उपलब्ध है।" if val else f"जी नहीं, {topic} नहीं है।",
        }

    schedule = {d: [["09:30", "20:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat")}
    schedule["sun"] = []
    maps_doc = {
        "fact_graph_id": str(uuid.uuid4()),
        "version_number": 1,
        "bargaining_policy": "ZERO_DISCOUNT",
        "entity_price_map": entity_price_map,
        "policy_claim_map": policy_claim_map,
        "hours_map": {"timezone": "Asia/Kolkata", "weekly": schedule, "overrides": {}},
        "fact_map": fact_map,
        "item_lexicon": item_lexicon,
    }
    canonical = {
        "business_identity": {
            "spoken_brand_name": brand,
            "ai_persona_name": persona,
            "primary_language": primary_language,
            "category": "SANDBOX",
        }
    }
    prefix_lines = [
        "BUSINESS",
        f"name: {brand}",
        f"assistant_name: {persona}",
        f"languages: {', '.join(LANGUAGES)} (primary {primary_language})",
        "",
        "ABOUT (say these in your own words, without numbers)",
        *(f"- {line}" for line in about_lines),
        "",
        "ITEMS (template PRICE with the item_id, or DURATION where the item has one)",
        *(f"- {iid}: {' | '.join(phrases)}" for iid, phrases in item_lexicon.items()),
        "",
        "POLICIES (template POLICY with the policy_key)",
        *(f"- {k}: {'yes' if v else 'no'}" for k, v in policy_claim_map.items() if isinstance(v, bool)),
        "",
        "OTHER TEMPLATES",
        "- HOURS_DAY with day (today, tomorrow, mon to sun, or a date) and OPEN_NOW: opening hours",
        "- ADDRESS: where the business is",
        "- DISCOUNT_REFUSAL: when the caller asks for a lower price",
        "- ESCALATION: anything you cannot answer from this page",
    ]
    return tenant_facts(
        "sandbox",
        None,
        maps_doc,
        canonical,
        "\n".join(prefix_lines) + "\n",
        agent_instructions=instructions,
        supported_languages=(primary_language,) if language_mode == "STRICT" else LANGUAGES,
        language_mode=language_mode,
    )


def engine_options_from_profile(
    profile: Mapping[str, Any] | None,
    *,
    default_llm_model: str,
    default_asr_model: str = ASR_MODEL,
    voice_overrides: Mapping[str, str] | None = None,
    primary_language: str | None = None,
    supported_languages: Sequence[str] | None = None,
    language_mode: str = "AUTO",
    agent_pace: float | None = None,
    agent_emotion: str | None = None,
    agent_barge_in: bool | None = None,
    agent_silence_ms: int | None = None,
) -> EngineOptions:
    """Build India-compliant ``EngineOptions`` from a commercial plan's ``voice_profile`` JSON."""
    raw = dict(profile or {})
    llm_model = str(raw.get("llm_model") or default_llm_model)
    if llm_model not in LLM_MODELS:
        llm_model = default_llm_model
    tts_engine = str(raw.get("tts_engine") or "sarvam")
    if tts_engine not in _INDIA_TTS_ENGINES:
        tts_engine = "sarvam"
    asr_model = str(raw.get("asr_model") or default_asr_model)
    if asr_model not in SARVAM_REALTIME_ASR_MODELS:
        asr_model = default_asr_model
    asr_language = str(raw.get("asr_language") or "auto")
    if asr_language not in ASR_LANGUAGES:
        asr_language = "auto"
    redetect_language = raw.get("redetect_language", True) is not False
    strict_single = language_mode == "STRICT" or (
        supported_languages is not None and len(supported_languages) == 1
    )
    if strict_single and primary_language in LANGUAGES:
        asr_language = primary_language
        redetect_language = False
    try:
        silence_ms = max(200, min(2000, int(raw.get("silence_ms", 500))))
    except (TypeError, ValueError):
        silence_ms = 500
    if agent_silence_ms is not None:
        silence_ms = max(200, min(2000, int(agent_silence_ms)))
    adaptive_turns = raw.get("adaptive_turns") is True
    barge_in = raw.get("barge_in", True) is not False
    if agent_barge_in is not None:
        barge_in = bool(agent_barge_in)
    try:
        pace = max(PACE_MIN, min(PACE_MAX, round(float(raw.get("pace", 1.0)), 2)))
    except (TypeError, ValueError):
        pace = 1.0
    if agent_pace is not None:
        pace = max(PACE_MIN, min(PACE_MAX, round(float(agent_pace), 2)))
    emotion = str(raw.get("emotion") or "WARM_FRIENDLY")
    if emotion not in EMOTION_STYLES:
        emotion = "WARM_FRIENDLY"
    if agent_emotion and agent_emotion in EMOTION_STYLES:
        emotion = agent_emotion
    voices = dict(VOICES)
    raw_voices = raw.get("voices")
    if isinstance(raw_voices, Mapping):
        for lang in VOICES:
            candidate = raw_voices.get(lang)
            if isinstance(candidate, str) and candidate.strip():
                voices[lang] = candidate.strip()
    if voice_overrides:
        for lang in VOICES:
            override = voice_overrides.get(lang)
            if isinstance(override, str) and override.strip():
                voices[lang] = override.strip()
    return EngineOptions(
        llm_model=llm_model,
        tts_engine=tts_engine,
        asr_model=asr_model,
        asr_language=asr_language,
        redetect_language=redetect_language,
        silence_ms=silence_ms,
        adaptive_turns=adaptive_turns,
        barge_in=barge_in,
        pace=pace,
        emotion=emotion,
        voices=voices,
    )


async def load_plan_voice_profile(
    slug: str,
    billing_database_url: str,
    *,
    default_llm_model: str,
    default_asr_model: str = ASR_MODEL,
    voice_overrides: Mapping[str, str] | None = None,
    primary_language: str | None = None,
    supported_languages: Sequence[str] | None = None,
    language_mode: str = "AUTO",
    agent_pace: float | None = None,
    agent_emotion: str | None = None,
    agent_barge_in: bool | None = None,
    agent_silence_ms: int | None = None,
) -> EngineOptions:
    """Resolve the tenant's global plan-level voice & model settings (v1 single-setting-per-plan)."""
    try:
        conn = await asyncpg.connect(billing_database_url, timeout=10)
        try:
            row = await conn.fetchrow(
                """
                SELECT bp.voice_profile
                FROM tenants AS t
                LEFT JOIN billing_accounts AS ba ON ba.tenant_id = t.tenant_id
                LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
                WHERE t.slug = $1 AND t.pii_erased_at IS NULL
                """,
                slug,
            )
            profile_raw = row["voice_profile"] if row is not None else None
            if profile_raw is None:
                fallback_row = await conn.fetchrow(
                    "SELECT voice_profile FROM billing_plans WHERE slug = 'pilot-payg' AND is_active LIMIT 1"
                )
                profile_raw = fallback_row["voice_profile"] if fallback_row is not None else None
        finally:
            await conn.close()
    except (asyncpg.PostgresError, OSError, TimeoutError) as error:
        logger.warning("using default voice profile; plan lookup failed: %s", type(error).__name__)
        profile_raw = None

    parsed: Mapping[str, Any] | None = None
    if isinstance(profile_raw, str):
        parsed = json.loads(profile_raw)
    elif isinstance(profile_raw, Mapping):
        parsed = profile_raw
    return engine_options_from_profile(
        parsed,
        default_llm_model=default_llm_model,
        default_asr_model=default_asr_model,
        voice_overrides=voice_overrides,
        primary_language=primary_language,
        supported_languages=supported_languages,
        language_mode=language_mode,
        agent_pace=agent_pace,
        agent_emotion=agent_emotion,
        agent_barge_in=agent_barge_in,
        agent_silence_ms=agent_silence_ms,
    )
