"""Reads a tenant's active fact list from the database at the start of a call."""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any

import asyncpg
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


def _parse_agent_voice_config(raw_vc: Any) -> tuple[dict[str, str], str | None]:
    if isinstance(raw_vc, str):
        try:
            raw_vc = json.loads(raw_vc)
        except ValueError:
            raw_vc = None
    if not isinstance(raw_vc, Mapping):
        return {}, None
    gender_raw = raw_vc.get("gender")
    gender = (
        str(gender_raw).strip().lower()
        if isinstance(gender_raw, str) and str(gender_raw).strip().lower() in {"male", "female"}
        else None
    )
    voices: dict[str, str] = {}
    raw_voices = raw_vc.get("voices")
    if isinstance(raw_voices, Mapping):
        for lang in VOICES:
            cand = raw_voices.get(lang)
            if isinstance(cand, str) and cand.strip():
                voices[lang] = cand.strip()
    return voices, gender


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
) -> TenantFacts:
    """Build the call's view of a fact list from its stored columns."""
    identity = canonical_json["business_identity"]
    safe_tools = tuple(t for t in tools_enabled if t not in _DISALLOWED_TOOLS)
    return TenantFacts(
        slug=slug,
        tenant_id=tenant_id,
        data=TemplateData.from_document(maps_document),
        prompt_prefix=prompt_prefix,
        brand=str(identity["spoken_brand_name"]),
        persona=str(identity["ai_persona_name"]),
        primary_language=str(identity["primary_language"]),
        fact_graph_id=uuid.UUID(str(maps_document["fact_graph_id"])) if tenant_id is not None else None,
        industry_vertical=str(identity.get("category") or industry_vertical),
        phoneme_lexicon=phoneme_lexicon,
        agent_id=agent_id,
        agent_instructions=agent_instructions,
        agent_voices=dict(agent_voices or {}),
        agent_gender=agent_gender,
        tools_enabled=safe_tools,
    )


async def load_tenant_facts(
    slug: str,
    database_url: str,
    billing_database_url: str,
    *,
    agent_id: uuid.UUID | None = None,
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
                        SELECT agent_id, persona_name, primary_language, voice_config,
                               system_instructions, tools_enabled
                        FROM tenant_agents
                        WHERE agent_id = $1 AND is_active AND deleted_at IS NULL
                        LIMIT 1
                        """,
                        agent_id,
                    )
                if agent_row is None:
                    agent_row = await connection.fetchrow(
                        """
                        SELECT agent_id, persona_name, primary_language, voice_config,
                               system_instructions, tools_enabled
                        FROM tenant_agents
                        WHERE is_active AND deleted_at IS NULL
                        ORDER BY created_at ASC
                        LIMIT 1
                        """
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
    if agent_row is not None:
        identity = canonical.get("business_identity")
        if isinstance(identity, dict):
            if agent_row["persona_name"]:
                identity["ai_persona_name"] = str(agent_row["persona_name"])
            if agent_row["primary_language"] in LANGUAGES:
                identity["primary_language"] = str(agent_row["primary_language"])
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
    if agent_row is not None:
        agent_voices, agent_gender = _parse_agent_voice_config(agent_row["voice_config"])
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
    )


def engine_options_from_profile(
    profile: Mapping[str, Any] | None,
    *,
    default_llm_model: str,
    default_asr_model: str = ASR_MODEL,
    voice_overrides: Mapping[str, str] | None = None,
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
    try:
        silence_ms = max(200, min(2000, int(raw.get("silence_ms", 500))))
    except (TypeError, ValueError):
        silence_ms = 500
    barge_in = raw.get("barge_in", True) is not False
    try:
        pace = max(PACE_MIN, min(PACE_MAX, round(float(raw.get("pace", 1.0)), 2)))
    except (TypeError, ValueError):
        pace = 1.0
    emotion = str(raw.get("emotion") or "WARM_FRIENDLY")
    if emotion not in EMOTION_STYLES:
        emotion = "WARM_FRIENDLY"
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
    )
