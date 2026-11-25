"""Tenant-scoped (arohha_app + RLS) customer SaaS store. Zero access to COGS or trunks."""

from __future__ import annotations

import datetime as dt
import json
import sys
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import asyncpg
from crm_connectors import CRM_PROVIDERS
from escalation_service import EscalationReplyRequest, EscalationService
from lead_store import LeadStore
from website_ingestor import ingest_website_url

from arohha_contracts.providers import KeyManagementProvider, PaymentOrderRequest, PaymentsProvider

_DB_PKG = Path(__file__).resolve().parents[2] / "packages" / "database"


def _ensure_db_on_path() -> None:
    if _DB_PKG.is_dir() and str(_DB_PKG) not in sys.path:
        sys.path.insert(0, str(_DB_PKG))


async def _ledger_balance(conn: Any, tenant_id: uuid.UUID) -> int:
    _ensure_db_on_path()
    from billing.journal import ledger_balance_paise

    return int(await ledger_balance_paise(conn, tenant_id))

_VERTICAL_PRESET_DEFAULTS: Mapping[str, dict[str, Any]] = {
    "REAL_ESTATE": {
        "name": "Site Visit & Lead Concierge",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Ananya",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "system_instructions": (
            "Qualify property buyers warmly, check 2BHK/3BHK configuration, preferred budget, "
            "and book a weekend or weekday site visit slot."
        ),
        "tools_enabled": ["book_appointment", "transfer_to_human", "escalate_to_owner"],
    },
    "CLINICS_HOSPITALS": {
        "name": "Clinic Reception & Slot Coordinator",
        "role": "INBOUND_RECEPTIONIST",
        "persona_name": "Divya",
        "primary_language": "te-IN",
        "supported_languages": ["te-IN", "en-IN", "hi-IN"],
        "system_instructions": (
            "Help patients book or reschedule OP consultations, check doctor availability, "
            "and transfer urgent symptom calls immediately to the clinic nurse desk."
        ),
        "tools_enabled": ["book_appointment", "transfer_to_human", "escalate_to_owner"],
    },
    "EDTECH_COACHING": {
        "name": "Admissions Counsellor",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Rohan",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "system_instructions": (
            "Call prospective students within 30 seconds of inquiry, share batch timings & "
            "verified fee plans, and schedule a free demo session."
        ),
        "tools_enabled": ["book_appointment", "schedule_callback", "escalate_to_owner"],
    },
    "AUTOMOTIVE_DEALERSHIPS": {
        "name": "Test Drive & Service Desk",
        "role": "FOLLOW_UP",
        "persona_name": "Vikram",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "system_instructions": (
            "Confirm test drive bookings, quote verified on-road showroom pricing, and remind customers "
            "about upcoming periodic car/bike service slots."
        ),
        "tools_enabled": ["book_appointment", "schedule_callback", "escalate_to_owner"],
    },
    "SALONS_LOCAL_SERVICES": {
        "name": "Booking & Reminder Assistant",
        "role": "APPOINTMENT_REMINDER",
        "persona_name": "Meera",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "system_instructions": (
            "Handle salon/spa bookings, confirm timings, remind repeat guests warmly, "
            "and answer service menu pricing from verified facts."
        ),
        "tools_enabled": ["book_appointment", "schedule_callback", "escalate_to_owner"],
    },
    "B2B_SAAS_AGENCIES": {
        "name": "Discovery & Demo Qualifier",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Arjun",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN"],
        "system_instructions": (
            "Qualify inbound B2B leads on team size, current workflow pain points, and timeline, "
            "then book a 20-minute product walkthrough."
        ),
        "tools_enabled": ["book_appointment", "schedule_callback", "escalate_to_owner"],
    },
}


def _row_to_dict(row: asyncpg.Record) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, uuid.UUID):
            out[key] = str(value)
        elif isinstance(value, dt.datetime | dt.date):
            out[key] = value.isoformat()
        else:
            out[key] = value
    return out


class CustomerStore:
    """Business dashboard & API store executed exclusively under ``arohha_app`` RLS."""

    def __init__(self, database_url: str, max_size: int = 8) -> None:
        self._database_url = database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=self._max_size)
        return self._pool

    @asynccontextmanager
    async def _tenant_tx(self, tenant_id: uuid.UUID) -> AsyncIterator[Any]:
        pool = await self._get_pool()
        async with pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            yield conn

    async def get_roi_report(self, tenant_id: uuid.UUID, *, days: int = 30) -> dict[str, Any]:
        since = dt.datetime.now(dt.UTC) - dt.timedelta(days=max(1, min(days, 365)))
        async with self._tenant_tx(tenant_id) as conn:
            summary = await conn.fetchrow(
                "SELECT "
                "  COUNT(*)::int AS total_calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'COMPLETED_RESOLVED')::int AS resolved_calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'ESCALATED_NEEDS_YOU')::int AS escalated_calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'MISSED_1601_WA_SENT')::int "
                "    AS missed_recovered_calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'NO_ANSWER')::int AS no_answer_calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'BLOCKED_BY_COMPLIANCE')::int "
                "    AS compliance_blocked_calls, "
                "  COALESCE(AVG(duration_seconds), 0)::float AS avg_duration_seconds, "
                "  COALESCE(PERCENTILE_CONT(0.5) WITHIN GROUP "
                "    (ORDER BY p50_turn_latency_ms), 0)::int AS median_turn_latency_ms, "
                "  COALESCE(PERCENTILE_CONT(0.95) WITHIN GROUP "
                "    (ORDER BY p95_turn_latency_ms), 0)::int AS p95_turn_latency_ms, "
                "  COALESCE(SUM(charged_amount_paise), 0)::bigint AS total_spend_paise, "
                "  COALESCE(SUM(zero_guess_intercepts), 0)::int AS zero_guess_intercepts, "
                "  COUNT(*) FILTER (WHERE structured_extraction ? 'appointment_booked' "
                "    OR structured_extraction->>'outcome' IN "
                "    ('QUALIFIED', 'APPOINTMENT_BOOKED', 'CONVERTED'))::int AS converted_outcomes "
                "FROM call_sessions WHERE tenant_id = $1 AND started_at >= $2",
                tenant_id,
                since,
            )
            daily_rows = await conn.fetch(
                "SELECT DATE_TRUNC('day', started_at)::date AS day, "
                "  COUNT(*)::int AS calls, "
                "  COUNT(*) FILTER (WHERE call_status = 'COMPLETED_RESOLVED')::int AS resolved, "
                "  COALESCE(SUM(charged_amount_paise), 0)::bigint AS spend_paise "
                "FROM call_sessions WHERE tenant_id = $1 AND started_at >= $2 "
                "GROUP BY day ORDER BY day ASC",
                tenant_id,
                since,
            )
            esc_row = await conn.fetchrow(
                "SELECT "
                "  COUNT(*) FILTER (WHERE status = 'PENDING')::int AS pending_escalations, "
                "  COUNT(*) FILTER (WHERE status IN ('OWNER_REPLIED', 'AUTO_CALLBACK_COMPLETED'))::int "
                "    AS resolved_escalations "
                "FROM needs_you_escalations WHERE tenant_id = $1 AND created_at >= $2",
                tenant_id,
                since,
            )
            tenant_row = await conn.fetchrow(
                "SELECT spoken_brand_name, industry_vertical, kyc_status FROM tenants WHERE tenant_id = $1",
                tenant_id,
            )
            balance_paise = await _ledger_balance(conn, tenant_id)

        s: dict[str, Any] = dict(summary) if summary is not None else {}
        e_map: dict[str, Any] = dict(esc_row) if esc_row is not None else {}
        total_calls = int(s.get("total_calls", 0))
        resolved_calls = int(s.get("resolved_calls", 0))
        converted = int(s.get("converted_outcomes", 0))
        total_spend_paise = int(s.get("total_spend_paise", 0))
        # Retail-only ROI view (internal vendor COGS is never exposed to tenants).
        cost_per_conversion_paise = (total_spend_paise // converted) if converted > 0 else 0
        answer_rate_pct = (
            round(
                ((resolved_calls + int(s.get("escalated_calls", 0))) / total_calls) * 100.0,
                2,
            )
            if total_calls > 0
            else 0.0
        )
        return {
            "tenant_id": str(tenant_id),
            "brand_name": tenant_row["spoken_brand_name"] if tenant_row else "",
            "industry_vertical": tenant_row["industry_vertical"] if tenant_row else "GENERAL",
            "kyc_status": tenant_row["kyc_status"] if tenant_row else "PENDING",
            "wallet_balance_paise": balance_paise,
            "window_days": days,
            "kpis": {
                "total_calls": total_calls,
                "resolved_calls": resolved_calls,
                "escalated_calls": int(s.get("escalated_calls", 0)),
                "missed_recovered_calls": int(s.get("missed_recovered_calls", 0)),
                "no_answer_calls": int(s.get("no_answer_calls", 0)),
                "compliance_blocked_calls": int(s.get("compliance_blocked_calls", 0)),
                "converted_outcomes": converted,
                "answer_rate_pct": answer_rate_pct,
                "avg_duration_seconds": round(float(s.get("avg_duration_seconds", 0.0)), 1),
                "median_turn_latency_ms": int(s.get("median_turn_latency_ms", 0)),
                "p95_turn_latency_ms": int(s.get("p95_turn_latency_ms", 0)),
                "zero_guess_intercepts": int(s.get("zero_guess_intercepts", 0)),
                "total_spend_paise": total_spend_paise,
                "cost_per_conversion_paise": cost_per_conversion_paise,
                "pending_escalations": int(e_map.get("pending_escalations", 0)),
                "resolved_escalations": int(e_map.get("resolved_escalations", 0)),
            },
            "daily_series": [_row_to_dict(r) for r in daily_rows],
        }

    async def list_calls(
        self, tenant_id: uuid.UUID, *, status: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT call_id, agent_id, direction, caller_e164, call_status, duration_seconds, "
                "  charged_amount_paise, detected_languages, p50_turn_latency_ms, p95_turn_latency_ms, "
                "  structured_extraction, started_at, ended_at "
                "FROM call_sessions "
                "WHERE tenant_id = $1 AND ($2::text IS NULL OR call_status = $2) "
                "ORDER BY started_at DESC LIMIT $3",
                tenant_id,
                status,
                max(1, min(limit, 200)),
            )
            return [_row_to_dict(r) for r in rows]

    async def get_call_detail(self, tenant_id: uuid.UUID, call_id: uuid.UUID) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT call_id, tenant_id, agent_id, fact_graph_id, voice_model_id, direction, "
                "  caller_e164, did_or_trunk_e164, call_status, duration_seconds, charged_amount_paise, "
                "  detected_languages, p50_turn_latency_ms, p95_turn_latency_ms, barge_in_count, "
                "  zero_guess_intercepts, structured_extraction, transcript_redacted, recording_s3_uri, "
                "  call_objective, started_at, ended_at "
                "FROM call_sessions WHERE tenant_id = $1 AND call_id = $2",
                tenant_id,
                call_id,
            )
            return _row_to_dict(row) if row is not None else None

    async def list_agents(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at "
                "FROM tenant_agents WHERE tenant_id = $1 ORDER BY created_at ASC",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def create_agent(self, tenant_id: uuid.UUID, body: Mapping[str, Any]) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "INSERT INTO tenant_agents (tenant_id, name, role, vertical, persona_name, "
                "  primary_language, supported_languages, voice_config, llm_model, "
                "  system_instructions, objective_schema, trigger_config, tools_enabled, is_active) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10, $11::jsonb, $12::jsonb, $13, $14) "
                "RETURNING agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at",
                tenant_id,
                str(body["name"]),
                str(body.get("role", "SPEED_TO_LEAD")),
                str(body.get("vertical", "GENERAL")),
                str(body.get("persona_name", "Aarav")),
                str(body.get("primary_language", "en-IN")),
                list(body.get("supported_languages") or ["en-IN", "hi-IN", "te-IN"]),
                json.dumps(body.get("voice_config") or {}),
                str(body.get("llm_model", "gemini-3.5-flash")),
                str(body.get("system_instructions", "")),
                json.dumps(body.get("objective_schema") or {}),
                json.dumps(body.get("trigger_config") or {}),
                list(body.get("tools_enabled") or []),
                bool(body.get("is_active", True)),
            )
            assert row is not None
            return _row_to_dict(row)

    async def create_preset_agent(self, tenant_id: uuid.UUID, vertical: str) -> dict[str, Any]:
        upper = vertical.upper()
        preset = _VERTICAL_PRESET_DEFAULTS.get(upper)
        if preset is None:
            raise ValueError(f"unknown vertical preset: {vertical!r}")
        return await self.create_agent(tenant_id, {**preset, "vertical": upper})

    async def update_agent(
        self, tenant_id: uuid.UUID, agent_id: uuid.UUID, body: Mapping[str, Any]
    ) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            current = await conn.fetchrow(
                "SELECT * FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2",
                tenant_id,
                agent_id,
            )
            if current is None:
                return None
            row = await conn.fetchrow(
                "UPDATE tenant_agents SET "
                "  name = $3, role = $4, vertical = $5, persona_name = $6, "
                "  primary_language = $7, supported_languages = $8, voice_config = $9::jsonb, "
                "  llm_model = $10, system_instructions = $11, objective_schema = $12::jsonb, "
                "  trigger_config = $13::jsonb, tools_enabled = $14, is_active = $15 "
                "WHERE tenant_id = $1 AND agent_id = $2 "
                "RETURNING agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at",
                tenant_id,
                agent_id,
                str(body.get("name", current["name"])),
                str(body.get("role", current["role"])),
                str(body.get("vertical", current["vertical"])),
                str(body.get("persona_name", current["persona_name"])),
                str(body.get("primary_language", current["primary_language"])),
                list(body.get("supported_languages", current["supported_languages"])),
                json.dumps(body["voice_config"]) if "voice_config" in body else current["voice_config"],
                str(body.get("llm_model", current["llm_model"])),
                str(body.get("system_instructions", current["system_instructions"])),
                json.dumps(body["objective_schema"])
                if "objective_schema" in body
                else current["objective_schema"],
                json.dumps(body["trigger_config"]) if "trigger_config" in body else current["trigger_config"],
                list(body.get("tools_enabled", current["tools_enabled"])),
                bool(body.get("is_active", current["is_active"])),
            )
            return _row_to_dict(row) if row is not None else None

    async def list_fact_graphs(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT fact_graph_id, version_number, status, entity_price_map, policy_claim_map, "
                "  hours_map, fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct, created_at "
                "FROM tenant_fact_graphs WHERE tenant_id = $1 ORDER BY version_number DESC LIMIT 20",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def ingest_website_fact_graph(self, tenant_id: uuid.UUID, url: str) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            tenant_row = await conn.fetchrow(
                "SELECT spoken_brand_name FROM tenants WHERE tenant_id = $1", tenant_id
            )
            brand = str(tenant_row["spoken_brand_name"]) if tenant_row else "Business"
        draft = await ingest_website_url(url, business_name=brand)
        async with self._tenant_tx(tenant_id) as conn:
            await conn.execute(
                "INSERT INTO uploads (tenant_id, upload_kind, source_url, status) "
                "VALUES ($1, 'WEBSITE_URL', $2, 'EXTRACTED')",
                tenant_id,
                draft.source_url,
            )
            next_ver = await conn.fetchval(
                "SELECT COALESCE(MAX(version_number), 0) + 1 FROM tenant_fact_graphs WHERE tenant_id = $1",
                tenant_id,
            )
            row = await conn.fetchrow(
                "INSERT INTO tenant_fact_graphs (tenant_id, version_number, status, canonical_json, "
                "  compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map, "
                "  fact_map, item_lexicon) "
                "VALUES ($1, $2, 'PREFLIGHT_VERIFIED', $3::jsonb, $4, $5::jsonb, "
                "  $6::jsonb, $7::jsonb, $8::jsonb, $9::jsonb) "
                "RETURNING fact_graph_id, version_number, status, entity_price_map, "
                "  hours_map, fact_map, created_at",
                tenant_id,
                int(next_ver),
                json.dumps(draft.canonical_json),
                draft.compiled_prompt_prefix,
                json.dumps(draft.entity_price_map),
                json.dumps(draft.policy_claim_map),
                json.dumps(draft.hours_map),
                json.dumps(draft.fact_map),
                json.dumps(draft.item_lexicon),
            )
            assert row is not None
            return {**_row_to_dict(row), "rendered_with": draft.rendered_with, "title": draft.title}

    async def activate_fact_graph(
        self, tenant_id: uuid.UUID, fact_graph_id: uuid.UUID
    ) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            await conn.execute(
                "UPDATE tenant_fact_graphs SET status = 'ARCHIVED' "
                "WHERE tenant_id = $1 AND status = 'ACTIVE'",
                tenant_id,
            )
            row = await conn.fetchrow(
                "UPDATE tenant_fact_graphs SET status = 'ACTIVE' "
                "WHERE tenant_id = $1 AND fact_graph_id = $2 "
                "RETURNING fact_graph_id, version_number, status",
                tenant_id,
                fact_graph_id,
            )
            return _row_to_dict(row) if row is not None else None

    async def list_campaigns(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT c.campaign_id, c.name, c.call_category, c.trai_route, c.status, c.agent_id, "
                "  c.scheduled_at, c.created_at, "
                "  COUNT(l.lead_id)::int AS lead_count, "
                "  COUNT(l.lead_id) FILTER (WHERE l.status = 'ANSWERED')::int AS answered_count "
                "FROM campaigns c LEFT JOIN campaign_leads l ON l.campaign_id = c.campaign_id "
                "WHERE c.tenant_id = $1 GROUP BY c.campaign_id ORDER BY c.created_at DESC LIMIT 50",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def create_campaign(self, tenant_id: uuid.UUID, body: Mapping[str, Any]) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            fg_id = body.get("fact_graph_id")
            if fg_id is None:
                fg_id = await conn.fetchval(
                    "SELECT fact_graph_id FROM tenant_fact_graphs "
                    "WHERE tenant_id = $1 AND status = 'ACTIVE' LIMIT 1",
                    tenant_id,
                )
            if fg_id is None:
                raise ValueError("tenant has no ACTIVE fact_graph_id")
            row = await conn.fetchrow(
                "INSERT INTO campaigns (tenant_id, name, call_category, trai_route, "
                "  a2p_declaration_ref, fact_graph_id, agent_id, status) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, 'DRAFT') "
                "RETURNING campaign_id, name, call_category, trai_route, status, agent_id, created_at",
                tenant_id,
                str(body["name"]),
                str(body.get("call_category", "SERVICE")),
                str(body.get("trai_route", "1600")),
                body.get("a2p_declaration_ref"),
                uuid.UUID(str(fg_id)),
                uuid.UUID(str(body["agent_id"])) if body.get("agent_id") else None,
            )
            assert row is not None
            return _row_to_dict(row)

    async def list_escalations(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT escalation_id, call_id, caller_phone, caller_language, "
                "  unverified_question_summary, intent_category, status, owner_response_text, "
                "  promoted_to_fact_graph, created_at, resolved_at "
                "FROM needs_you_escalations WHERE tenant_id = $1 ORDER BY created_at DESC LIMIT 50",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def reply_escalation(
        self,
        tenant_id: uuid.UUID,
        escalation_id: uuid.UUID,
        *,
        owner_response_text: str,
        promote_to_fact_graph: bool,
        escalation_service: EscalationService | None,
    ) -> dict[str, Any]:
        if escalation_service is not None:
            result = await escalation_service.reply_to_escalation(
                escalation_id,
                EscalationReplyRequest(
                    reply_text=owner_response_text,
                    save_to_fact_graph=promote_to_fact_graph,
                ),
            )
            if result is None:
                raise LookupError("escalation not found or already resolved")
            return result
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "UPDATE needs_you_escalations SET status = 'OWNER_REPLIED', "
                "  owner_response_text = $3, promoted_to_fact_graph = $4, resolved_at = NOW() "
                "WHERE tenant_id = $1 AND escalation_id = $2 RETURNING escalation_id, status",
                tenant_id,
                escalation_id,
                owner_response_text,
                promote_to_fact_graph,
            )
            if row is None:
                raise LookupError("escalation not found")
            return _row_to_dict(row)

    async def list_integrations(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT integration_id, provider, status, config, created_at, updated_at "
                "FROM integrations WHERE tenant_id = $1 ORDER BY provider ASC",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def upsert_integration(
        self,
        tenant_id: uuid.UUID,
        *,
        provider: str,
        webhook_secret: str | None,
        config: Mapping[str, Any],
        kms: KeyManagementProvider | None = None,
        kms_key_id: str | None = None,
    ) -> dict[str, Any]:
        upper = provider.upper()
        if upper not in CRM_PROVIDERS:
            raise ValueError(f"unsupported CRM provider: {provider!r}")
        cred_bytes: bytes | None = None
        if webhook_secret:
            raw_json = json.dumps({"webhook_secret": webhook_secret}, separators=(",", ":")).encode("utf-8")
            if kms is not None and kms_key_id:
                cred_bytes = await kms.encrypt(
                    kms_key_id,
                    raw_json,
                    encryption_context={
                        "tenant_id": str(tenant_id),
                        "purpose": "crm_webhook_secret",
                        "provider": upper,
                    },
                )
            else:
                cred_bytes = raw_json
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "INSERT INTO integrations (tenant_id, provider, status, credentials_encrypted, config) "
                "VALUES ($1, $2, 'CONNECTED', $3, $4::jsonb) "
                "ON CONFLICT (tenant_id, provider) DO UPDATE SET "
                "  status = 'CONNECTED', "
                "  credentials_encrypted = COALESCE("
                "    EXCLUDED.credentials_encrypted, integrations.credentials_encrypted"
                "  ), "
                "  config = EXCLUDED.config "
                "RETURNING integration_id, provider, status, config, created_at, updated_at",
                tenant_id,
                upper,
                cred_bytes,
                json.dumps(dict(config)),
            )
            assert row is not None
            return _row_to_dict(row)

    async def list_webhooks(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT webhook_endpoint_id, url, events, is_active, created_at, disabled_at "
                "FROM webhook_endpoints WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def create_webhook(
        self, tenant_id: uuid.UUID, *, url: str, events: list[str], secret: str
    ) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "INSERT INTO webhook_endpoints (tenant_id, url, events, signing_secret_encrypted) "
                "VALUES ($1, $2, $3, $4) "
                "RETURNING webhook_endpoint_id, url, events, is_active, created_at",
                tenant_id,
                url,
                events,
                secret.encode("utf-8"),
            )
            assert row is not None
            return _row_to_dict(row)

    async def disable_webhook(self, tenant_id: uuid.UUID, endpoint_id: uuid.UUID) -> bool:
        async with self._tenant_tx(tenant_id) as conn:
            res = await conn.execute(
                "UPDATE webhook_endpoints SET is_active = FALSE, disabled_at = NOW() "
                "WHERE tenant_id = $1 AND webhook_endpoint_id = $2",
                tenant_id,
                endpoint_id,
            )
            return bool(str(res).endswith("1"))

    async def list_api_keys(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT key_id, name, key_prefix, scopes, last_used_at, expires_at, revoked_at, created_at "
                "FROM api_keys WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def revoke_api_key(self, tenant_id: uuid.UUID, key_id: uuid.UUID) -> bool:
        async with self._tenant_tx(tenant_id) as conn:
            res = await conn.execute(
                "UPDATE api_keys SET revoked_at = NOW() "
                "WHERE tenant_id = $1 AND key_id = $2 AND revoked_at IS NULL",
                tenant_id,
                key_id,
            )
            return bool(str(res).endswith("1"))

    async def create_api_key(
        self, tenant_id: uuid.UUID, *, name: str, scopes: list[str], lead_store: LeadStore
    ) -> dict[str, Any]:
        created = await lead_store.create_key(tenant_id, name=name)
        return {**created, "scopes": scopes}

    async def list_numbers(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT number_id, e164_number, number_type, telecom_circle, status "
                "FROM telecom_number_inventory WHERE assigned_tenant_id = $1 ORDER BY e164_number",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def get_billing_summary(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            acct = await conn.fetchrow(
                "SELECT account_id, billing_mode, rate_per_minute_paise, pulse_cost_paise, "
                "  credit_limit_paise, auto_recharge_enabled, auto_recharge_threshold_paise, "
                "  auto_recharge_amount_paise, gstin, plan_id "
                "FROM billing_accounts WHERE tenant_id = $1",
                tenant_id,
            )
            plans = await conn.fetch(
                "SELECT plan_id, slug, display_name, billing_mode, monthly_base_fee_paise, "
                "  rate_per_minute_paise, pulse_cost_paise, included_minutes, max_concurrent_calls, "
                "  max_agents, features FROM billing_plans "
                "WHERE is_active = TRUE ORDER BY rate_per_minute_paise DESC"
            )
            payments = await conn.fetch(
                "SELECT payment_id, provider_order_id, amount_paise, purpose, status, "
                "  captured_at, created_at "
                "FROM payments WHERE tenant_id = $1 ORDER BY created_at DESC LIMIT 20",
                tenant_id,
            )
            invoices = await conn.fetch(
                "SELECT invoice_id, invoice_number, period_start, period_end, total_paise, status, issued_at "
                "FROM gst_invoices WHERE tenant_id = $1 ORDER BY period_start DESC LIMIT 12",
                tenant_id,
            )
            balance = await _ledger_balance(conn, tenant_id)
        return {
            "wallet_balance_paise": balance,
            "account": _row_to_dict(acct) if acct is not None else None,
            "available_plans": [_row_to_dict(p) for p in plans],
            "recent_payments": [_row_to_dict(p) for p in payments],
            "gst_invoices": [_row_to_dict(i) for i in invoices],
        }

    async def create_topup_order(
        self, tenant_id: uuid.UUID, *, amount_paise: int, payments: PaymentsProvider
    ) -> dict[str, Any]:
        payment_id = uuid.uuid4()
        receipt = f"rcpt_{payment_id.hex[:24]}"
        order = await payments.create_order(
            PaymentOrderRequest(
                amount_paise=amount_paise,
                receipt=receipt,
                notes={"tenant_id": str(tenant_id), "payment_id": str(payment_id)},
            )
        )
        return {
            "payment_id": str(payment_id),
            "order_id": order.order_id,
            "amount_paise": order.amount_paise,
            "currency": order.currency,
            "receipt": order.receipt,
            "status": order.status,
        }

    async def aclose(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()
