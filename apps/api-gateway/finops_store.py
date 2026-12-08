"""Superadmin-only (arohha_platform) FinOps COGS, dynamic plans, SIP trunks & DID inventory store."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

import asyncpg
from plan_voices import normalize_voice_menu

_SUBPAISE_PER_PAISA = 10_000
_BIGINT_MAX = 9_223_372_036_854_775_807
_JSON_DECODE_KEYS = frozenset(
    {
        "voice_profile",
        "features",
        "telco_rates_subpaise",
        "asr_rates_subpaise_per_sec",
        "llm_rates_subpaise_per_1m",
        "tts_rates_subpaise_per_char",
        "whatsapp_rates_subpaise",
    }
)
_INDIA_TTS_ENGINES = frozenset({"sarvam", "sarvam_v3", "sarvam_clone"})
_EMOTIONS = frozenset({"WARM_FRIENDLY", "ENERGETIC_SALES", "CALM_PROFESSIONAL", "EMPATHETIC_SUPPORT"})
_VOICE_LANGS = ("te-IN", "hi-IN", "en-IN")
_DEFAULT_VOICE_PROFILE: dict[str, Any] = {
    "tts_engine": "sarvam",
    "voices": {
        "te-IN": "kavitha_te_conversation",
        "hi-IN": "simran_hi_conversation",
        "en-IN": "simran_en_conversation",
    },
    "pace": 1.0,
    "emotion": "WARM_FRIENDLY",
    "llm_model": "gemini-3.5-flash",
    "asr_model": "saaras:v3-realtime",
    "asr_language": "auto",
    "redetect_language": True,
    "silence_ms": 500,
    "barge_in": True,
}


def _normalize_voice_profile(raw: Any) -> dict[str, Any]:
    base = {
        **_DEFAULT_VOICE_PROFILE,
        "voices": dict(_DEFAULT_VOICE_PROFILE["voices"]),
    }
    if not isinstance(raw, dict):
        return base
    tts_engine = str(raw.get("tts_engine") or base["tts_engine"]).strip()
    if tts_engine not in _INDIA_TTS_ENGINES:
        raise ValueError(
            "tts_engine for plans must be an India-hosted engine (sarvam, sarvam_v3 or sarvam_clone)"
        )
    base["tts_engine"] = tts_engine
    if raw.get("llm_model"):
        base["llm_model"] = str(raw["llm_model"]).strip()
    if raw.get("asr_model"):
        base["asr_model"] = str(raw["asr_model"]).strip()
    if raw.get("asr_language"):
        base["asr_language"] = str(raw["asr_language"]).strip()
    base["redetect_language"] = raw.get("redetect_language", True) is not False
    base["barge_in"] = raw.get("barge_in", True) is not False
    if raw.get("silence_ms") is not None:
        silence = int(raw["silence_ms"])
        if not 200 <= silence <= 2000:
            raise ValueError("silence_ms must be between 200 and 2000")
        base["silence_ms"] = silence
    if raw.get("pace") is not None:
        pace = round(float(raw["pace"]), 2)
        if not 0.75 <= pace <= 1.35:
            raise ValueError("pace must be between 0.75 and 1.35")
        base["pace"] = pace
    if raw.get("emotion"):
        emotion = str(raw["emotion"]).strip().upper()
        if emotion not in _EMOTIONS:
            raise ValueError(f"emotion must be one of {', '.join(sorted(_EMOTIONS))}")
        base["emotion"] = emotion
    raw_voices = raw.get("voices")
    if isinstance(raw_voices, dict):
        for lang in _VOICE_LANGS:
            val = raw_voices.get(lang)
            if isinstance(val, str) and val.strip():
                base["voices"][lang] = val.strip()
    # The voices a business on this plan may pick (plan_voices.py). Empty: the default list.
    menu = normalize_voice_menu(raw.get("voice_menu"))
    if menu:
        base["voice_menu"] = menu
    return base


def _to_json(row: asyncpg.Record) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif isinstance(v, dt.datetime | dt.date):
            out[k] = v.isoformat()
        elif hasattr(v, "quantize"):
            out[k] = float(v)
        elif k in _JSON_DECODE_KEYS and isinstance(v, str):
            out[k] = json.loads(v)
        else:
            out[k] = v
    return out


class FinOpsStore:
    """Internal unit-economics, vendor rate card, dynamic plan & carrier fleet store."""

    def __init__(self, platform_database_url: str, max_size: int = 6) -> None:
        self._database_url = platform_database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=self._max_size)
        return self._pool

    async def get_pnl_summary(self, *, days: int = 30) -> dict[str, Any]:
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=max(1, min(days, 365)))
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            agg = await conn.fetchrow(
                "SELECT "
                "  COUNT(*)::int AS total_calls, "
                "  COALESCE(SUM(call_duration_seconds), 0)::bigint AS total_seconds, "
                "  COALESCE(SUM(billed_pulses), 0)::bigint AS total_pulses, "
                "  COALESCE(SUM(retail_revenue_paise), 0)::bigint AS total_revenue_paise, "
                "  COALESCE(SUM(telco_cost_subpaise), 0)::bigint AS telco_subpaise, "
                "  COALESCE(SUM(asr_cost_subpaise), 0)::bigint AS asr_subpaise, "
                "  COALESCE(SUM(llm_cost_subpaise), 0)::bigint AS llm_subpaise, "
                "  COALESCE(SUM(tts_cost_subpaise), 0)::bigint AS tts_subpaise, "
                "  COALESCE(SUM(infra_cost_subpaise), 0)::bigint AS infra_subpaise, "
                "  COALESCE(SUM(whatsapp_cost_subpaise), 0)::bigint AS whatsapp_subpaise, "
                "  COALESCE(SUM(total_cogs_subpaise), 0)::bigint AS total_cogs_subpaise "
                "FROM call_cogs_audit WHERE created_at >= $1",
                since,
            )
            by_tenant = await conn.fetch(
                "SELECT c.tenant_id, t.legal_business_name, t.spoken_brand_name, "
                "  p.slug AS plan_slug, ba.rate_per_minute_paise, "
                "  COUNT(c.call_id)::int AS calls, "
                "  COALESCE(SUM(c.call_duration_seconds), 0)::bigint AS total_seconds, "
                "  COALESCE(SUM(c.retail_revenue_paise), 0)::bigint AS revenue_paise, "
                "  COALESCE(SUM(c.total_cogs_subpaise), 0)::bigint AS cogs_subpaise "
                "FROM call_cogs_audit c "
                "JOIN tenants t ON t.tenant_id = c.tenant_id "
                "LEFT JOIN billing_accounts ba ON ba.tenant_id = c.tenant_id "
                "LEFT JOIN billing_plans p ON p.plan_id = ba.plan_id "
                "WHERE c.created_at >= $1 "
                "GROUP BY c.tenant_id, t.legal_business_name, t.spoken_brand_name, "
                "  p.slug, ba.rate_per_minute_paise "
                "ORDER BY revenue_paise DESC LIMIT 100",
                since,
            )
            by_llm = await conn.fetch(
                "SELECT llm_model_id, COUNT(*)::int AS calls, "
                "  COALESCE(SUM(llm_cost_subpaise), 0)::bigint AS llm_cost_subpaise "
                "FROM call_cogs_audit WHERE created_at >= $1 "
                "GROUP BY llm_model_id ORDER BY llm_cost_subpaise DESC",
                since,
            )

        a = dict(agg or {})
        rev_paise = int(a.get("total_revenue_paise", 0))
        cogs_subpaise = int(a.get("total_cogs_subpaise", 0))
        rev_subpaise = rev_paise * _SUBPAISE_PER_PAISA
        gross_profit_subpaise = rev_subpaise - cogs_subpaise
        margin_pct = round((gross_profit_subpaise / rev_subpaise) * 100.0, 2) if rev_subpaise > 0 else 0.0

        tenant_rows = []
        for row in by_tenant:
            item = _to_json(row)
            t_rev_sub = int(item["revenue_paise"]) * _SUBPAISE_PER_PAISA
            t_cogs_sub = int(item["cogs_subpaise"])
            item["gross_profit_paise"] = round((t_rev_sub - t_cogs_sub) / _SUBPAISE_PER_PAISA, 4)
            item["gross_margin_pct"] = (
                round(((t_rev_sub - t_cogs_sub) / t_rev_sub) * 100.0, 2) if t_rev_sub > 0 else 0.0
            )
            tenant_rows.append(item)

        return {
            "window_days": days,
            "summary": {
                "total_calls": int(a.get("total_calls", 0)),
                "total_seconds": int(a.get("total_seconds", 0)),
                "total_pulses": int(a.get("total_pulses", 0)),
                "total_revenue_paise": rev_paise,
                "total_cogs_subpaise": cogs_subpaise,
                "total_cogs_paise_approx": round(cogs_subpaise / _SUBPAISE_PER_PAISA, 4),
                "gross_profit_paise_approx": round(gross_profit_subpaise / _SUBPAISE_PER_PAISA, 4),
                "gross_margin_pct": margin_pct,
                "layers_subpaise": {
                    "telco": int(a.get("telco_subpaise", 0)),
                    "asr": int(a.get("asr_subpaise", 0)),
                    "llm": int(a.get("llm_subpaise", 0)),
                    "tts": int(a.get("tts_subpaise", 0)),
                    "infra": int(a.get("infra_subpaise", 0)),
                    "whatsapp": int(a.get("whatsapp_subpaise", 0)),
                },
            },
            "by_tenant": tenant_rows,
            "by_llm_model": [_to_json(r) for r in by_llm],
        }

    async def list_call_cogs(
        self, *, tenant_id: uuid.UUID | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT call_id, tenant_id, call_duration_seconds, billed_pulses, retail_revenue_paise, "
                "  telco_cost_subpaise, asr_cost_subpaise, llm_cost_subpaise, tts_cost_subpaise, "
                "  infra_cost_subpaise, whatsapp_cost_subpaise, total_cogs_subpaise, "
                "  llm_model_id, tts_provider, rate_card_version, gross_margin_percentage, created_at "
                "FROM call_cogs_audit "
                "WHERE ($1::uuid IS NULL OR tenant_id = $1) "
                "ORDER BY created_at DESC LIMIT $2",
                tenant_id,
                max(1, min(limit, 200)),
            )
            return [_to_json(r) for r in rows]

    async def list_margin_alerts(self, *, threshold_pct: float = 20.0) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT c.call_id, c.tenant_id, t.spoken_brand_name, c.call_duration_seconds, "
                "  c.retail_revenue_paise, c.total_cogs_subpaise, c.gross_margin_percentage, "
                "  c.llm_model_id, c.tts_provider, c.created_at "
                "FROM call_cogs_audit c JOIN tenants t ON t.tenant_id = c.tenant_id "
                "WHERE c.gross_margin_percentage < $1 "
                "   OR c.total_cogs_subpaise > (c.retail_revenue_paise * 10000) "
                "ORDER BY c.created_at DESC LIMIT 100",
                threshold_pct,
            )
            return [_to_json(r) for r in rows]

    async def list_rate_cards(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT rate_card_version, effective_from, is_active, telco_rates_subpaise, "
                "  asr_rates_subpaise_per_sec, llm_rates_subpaise_per_1m, tts_rates_subpaise_per_char, "
                "  infra_worker_subpaise_per_sec, livekit_subpaise_per_min, whatsapp_rates_subpaise, "
                "  storage_subpaise_per_mb_month, notes, created_at "
                "FROM vendor_rate_cards ORDER BY effective_from DESC"
            )
            return [_to_json(r) for r in rows]

    async def create_and_activate_rate_card(self, body: dict[str, Any]) -> dict[str, Any]:
        pool = await self._get_pool()
        activate = bool(body.get("activate", True))
        async with pool.acquire() as conn, conn.transaction():
            if activate:
                await conn.execute("UPDATE vendor_rate_cards SET is_active = FALSE WHERE is_active = TRUE")
            row = await conn.fetchrow(
                "INSERT INTO vendor_rate_cards ("
                "  rate_card_version, is_active, telco_rates_subpaise, asr_rates_subpaise_per_sec, "
                "  llm_rates_subpaise_per_1m, tts_rates_subpaise_per_char, "
                "  infra_worker_subpaise_per_sec, livekit_subpaise_per_min, "
                "  whatsapp_rates_subpaise, storage_subpaise_per_mb_month, notes"
                ") VALUES ($1, $2, $3::jsonb, $4::jsonb, $5::jsonb, $6::jsonb, $7, $8, $9::jsonb, $10, $11) "
                "RETURNING rate_card_version, effective_from, is_active, created_at",
                str(body["rate_card_version"]),
                activate,
                json.dumps(body["telco_rates_subpaise"]),
                json.dumps(body["asr_rates_subpaise_per_sec"]),
                json.dumps(body["llm_rates_subpaise_per_1m"]),
                json.dumps(body["tts_rates_subpaise_per_char"]),
                int(body["infra_worker_subpaise_per_sec"]),
                int(body.get("livekit_subpaise_per_min", 0)),
                json.dumps(body["whatsapp_rates_subpaise"]),
                int(body.get("storage_subpaise_per_mb_month", 0)),
                body.get("notes"),
            )
            assert row is not None
            return _to_json(row)

    async def list_billing_plans(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT plan_id, slug, display_name, billing_mode, monthly_base_fee_paise, "
                "  rate_per_minute_paise, pulse_cost_paise, included_minutes, "
                "  max_concurrent_calls, max_agents, features, voice_profile, "
                "  is_active, created_at, updated_at "
                "FROM billing_plans ORDER BY rate_per_minute_paise DESC"
            )
            return [_to_json(r) for r in rows]

    async def upsert_billing_plan(self, body: dict[str, Any]) -> dict[str, Any]:
        rate = int(body["rate_per_minute_paise"])
        if rate <= 0 or rate % 2 != 0:
            raise ValueError(
                "rate_per_minute_paise must be a positive even integer (whole paise per 30s pulse)"
            )
        voice_profile = _normalize_voice_profile(body.get("voice_profile"))
        raw_features = body.get("features")
        incoming_features: dict[str, Any] = dict(raw_features) if isinstance(raw_features, dict) else {}
        if "signup_bonus_paise" in incoming_features:
            raw_bonus = incoming_features["signup_bonus_paise"]
            if (
                raw_bonus is None
                or isinstance(raw_bonus, bool)
                or not isinstance(raw_bonus, int)
                or raw_bonus < 0
                or raw_bonus > _BIGINT_MAX
            ):
                raise ValueError(
                    "signup_bonus_paise must be a whole integer between 0 and 9223372036854775807"
                )
            incoming_features["signup_bonus_paise"] = raw_bonus
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO billing_plans ("
                "  slug, display_name, billing_mode, monthly_base_fee_paise, rate_per_minute_paise, "
                "  included_minutes, max_concurrent_calls, max_agents, features, voice_profile, is_active"
                ") VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10::jsonb, $11) "
                "ON CONFLICT (slug) DO UPDATE SET "
                "  display_name = EXCLUDED.display_name, "
                "  billing_mode = EXCLUDED.billing_mode, "
                "  monthly_base_fee_paise = EXCLUDED.monthly_base_fee_paise, "
                "  rate_per_minute_paise = EXCLUDED.rate_per_minute_paise, "
                "  included_minutes = EXCLUDED.included_minutes, "
                "  max_concurrent_calls = EXCLUDED.max_concurrent_calls, "
                "  max_agents = EXCLUDED.max_agents, "
                "  features = COALESCE(billing_plans.features, '{}'::jsonb) || EXCLUDED.features, "
                "  voice_profile = COALESCE($12::jsonb, billing_plans.voice_profile), "
                "  is_active = EXCLUDED.is_active "
                "RETURNING plan_id, slug, display_name, billing_mode, monthly_base_fee_paise, "
                "  rate_per_minute_paise, pulse_cost_paise, included_minutes, "
                "  max_concurrent_calls, max_agents, features, voice_profile, is_active",
                str(body["slug"]),
                str(body["display_name"]),
                str(body["billing_mode"]),
                int(body.get("monthly_base_fee_paise", 0)),
                rate,
                int(body.get("included_minutes", 0)),
                int(body.get("max_concurrent_calls", 5)),
                int(body.get("max_agents", 3)),
                json.dumps(incoming_features),
                json.dumps(voice_profile),
                bool(body.get("is_active", True)),
                json.dumps(voice_profile) if body.get("voice_profile") is not None else None,
            )
            assert row is not None
            return _to_json(row)

    async def assign_tenant_plan(self, tenant_id: uuid.UUID, plan_slug: str) -> dict[str, Any]:
        pool = await self._get_pool()
        async with pool.acquire() as conn, conn.transaction():
            plan = await conn.fetchrow(
                "SELECT plan_id, slug, billing_mode, rate_per_minute_paise "
                "FROM billing_plans WHERE slug = $1",
                plan_slug,
            )
            if plan is None:
                raise LookupError(f"billing plan not found: {plan_slug}")
            updated = await conn.fetchrow(
                "UPDATE billing_accounts SET plan_id = $2, billing_mode = $3, rate_per_minute_paise = $4 "
                "WHERE tenant_id = $1 "
                "RETURNING tenant_id, plan_id, billing_mode, rate_per_minute_paise, pulse_cost_paise",
                tenant_id,
                plan["plan_id"],
                plan["billing_mode"],
                plan["rate_per_minute_paise"],
            )
            if updated is None:
                raise LookupError(f"billing account not found for tenant {tenant_id}")
            return {**_to_json(updated), "plan_slug": plan["slug"]}

    async def list_sip_trunks(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT trunk_id, name, provider, direction, sip_address, livekit_trunk_id, "
                "  max_concurrent_channels, max_cps, cost_per_minute_subpaise, priority, "
                "  tenant_id, is_active, health_status, created_at, updated_at "
                "FROM sip_trunks ORDER BY priority ASC, cost_per_minute_subpaise ASC"
            )
            return [_to_json(r) for r in rows]

    async def upsert_sip_trunk(self, body: dict[str, Any]) -> dict[str, Any]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO sip_trunks ("
                "  name, provider, direction, sip_address, livekit_trunk_id, auth_username, "
                "  max_concurrent_channels, max_cps, cost_per_minute_subpaise, priority, "
                "  tenant_id, is_active, health_status"
                ") VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13) "
                "ON CONFLICT (name) DO UPDATE SET "
                "  provider = EXCLUDED.provider, direction = EXCLUDED.direction, "
                "  sip_address = EXCLUDED.sip_address, livekit_trunk_id = EXCLUDED.livekit_trunk_id, "
                "  max_concurrent_channels = EXCLUDED.max_concurrent_channels, "
                "  max_cps = EXCLUDED.max_cps, "
                "  cost_per_minute_subpaise = EXCLUDED.cost_per_minute_subpaise, "
                "  priority = EXCLUDED.priority, "
                "  is_active = EXCLUDED.is_active, health_status = EXCLUDED.health_status "
                "RETURNING trunk_id, name, provider, direction, sip_address, max_concurrent_channels, "
                "  max_cps, cost_per_minute_subpaise, priority, is_active, health_status",
                str(body["name"]),
                str(body["provider"]),
                str(body.get("direction", "BOTH")),
                str(body["sip_address"]),
                body.get("livekit_trunk_id"),
                body.get("auth_username"),
                int(body.get("max_concurrent_channels", 60)),
                int(body.get("max_cps", 10)),
                int(body.get("cost_per_minute_subpaise", 420000)),
                int(body.get("priority", 100)),
                uuid.UUID(str(body["tenant_id"])) if body.get("tenant_id") else None,
                bool(body.get("is_active", True)),
                str(body.get("health_status", "HEALTHY")),
            )
            assert row is not None
            return _to_json(row)

    async def list_did_numbers(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT n.number_id, n.e164_number, n.number_type, n.telecom_circle, n.provider, "
                "  n.sip_trunk_uri, n.max_concurrent_channels, n.monthly_rental_cost_paise, "
                "  n.assigned_tenant_id, t.spoken_brand_name AS assigned_tenant_name, "
                "  n.status, n.a2p_declaration_ref, n.created_at "
                "FROM telecom_number_inventory n "
                "LEFT JOIN tenants t ON t.tenant_id = n.assigned_tenant_id "
                "ORDER BY n.created_at DESC"
            )
            return [_to_json(r) for r in rows]

    async def upsert_did_number(self, body: dict[str, Any]) -> dict[str, Any]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "INSERT INTO telecom_number_inventory ("
                "  e164_number, number_type, telecom_circle, provider, sip_trunk_uri, "
                "  max_concurrent_channels, monthly_rental_cost_paise, assigned_tenant_id, "
                "  status, a2p_declaration_ref"
                ") VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) "
                "ON CONFLICT (e164_number) DO UPDATE SET "
                "  assigned_tenant_id = COALESCE("
                "    EXCLUDED.assigned_tenant_id, telecom_number_inventory.assigned_tenant_id"
                "  ), "
                "  sip_trunk_uri = EXCLUDED.sip_trunk_uri, "
                "  monthly_rental_cost_paise = EXCLUDED.monthly_rental_cost_paise, "
                "  status = EXCLUDED.status "
                "RETURNING number_id, e164_number, number_type, telecom_circle, provider, "
                "  monthly_rental_cost_paise, assigned_tenant_id, status",
                str(body["e164_number"]),
                str(body["number_type"]),
                str(body["telecom_circle"]),
                str(body["provider"]),
                str(body["sip_trunk_uri"]),
                int(body.get("max_concurrent_channels", 60)),
                int(body.get("monthly_rental_cost_paise", 0)),
                uuid.UUID(str(body["assigned_tenant_id"])) if body.get("assigned_tenant_id") else None,
                str(body.get("status", "ACTIVE")),
                body.get("a2p_declaration_ref"),
            )
            assert row is not None
            return _to_json(row)

    async def seed_default_did_pool(self) -> list[dict[str, Any]]:
        pool = await self._get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                INSERT INTO telecom_number_inventory (
                    e164_number, number_type, telecom_circle, provider, sip_trunk_uri,
                    max_concurrent_channels, monthly_rental_cost_paise, assigned_tenant_id, status
                ) VALUES
                    ('+914047362900', 'SHARED_INGRESS_DID', 'Telangana',
                     'PLIVO', 'sip:plivo-mum', 240, 0, NULL, 'ACTIVE'),
                    ('+914048501101', 'DEDICATED_CITY_DID', 'Telangana (Hyderabad 040)',
                     'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
                    ('+918048502202', 'DEDICATED_CITY_DID', 'Karnataka (Bengaluru 080)',
                     'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
                    ('+912248503303', 'DEDICATED_CITY_DID', 'Maharashtra (Mumbai 022)',
                     'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
                    ('+911148504404', 'DEDICATED_CITY_DID', 'Delhi NCR (011)',
                     'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE'),
                    ('+919849099101', 'DEDICATED_MOBILE_VMN', 'Pan-India Virtual Mobile',
                     'PLIVO', 'sip:plivo-mum', 60, 19900, NULL, 'ACTIVE')
                ON CONFLICT (e164_number) DO NOTHING
                RETURNING number_id, e164_number, number_type, telecom_circle, provider, status
                """
            )
        return [_to_json(r) for r in rows]

    async def aclose(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()
