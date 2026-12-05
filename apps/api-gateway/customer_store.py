"""Tenant-scoped (arohha_app + RLS) customer SaaS store. Zero access to COGS or trunks."""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import secrets
import sys
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import asyncpg
from auth import hash_password, verify_password
from crm_connectors import CRM_PROVIDERS
from escalation_service import EscalationReplyRequest, EscalationService
from fact_builder import (
    CompiledFactBundle,
    FactGraphBuildError,
    build_manual_fact_graph,
    build_website_fact_graph,
    compute_golden_data_readiness,
    manual_form_source,
)
from lead_store import LeadRejectedError, LeadStore, normalise_phone
from website_ingestor import UnsafeIngestUrlError, ingest_website_url

from arohha_contracts.providers import KeyManagementProvider, PaymentOrderRequest, PaymentsProvider

logger = logging.getLogger("customer-store")

_DB_PKG = Path(__file__).resolve().parents[2] / "packages" / "database"


def _ensure_db_on_path() -> None:
    if _DB_PKG.is_dir() and str(_DB_PKG) not in sys.path:
        sys.path.insert(0, str(_DB_PKG))


async def _ledger_balance(conn: Any, tenant_id: uuid.UUID) -> int:
    _ensure_db_on_path()
    from billing.journal import ledger_balance_paise

    return int(await ledger_balance_paise(conn, tenant_id))


_DISALLOWED_AGENT_TOOLS: frozenset[str] = frozenset({"transfer_to_human", "request_human_transfer"})

VOICE_GENDER_PRESETS: Mapping[str, dict[str, Any]] = {
    "male": {
        "gender": "male",
        "voices": {
            "te-IN": "tarun_te_narration",
            "hi-IN": "aditya_hi_sales",
            "en-IN": "dev_en_conversational",
        },
    },
    "female": {
        "gender": "female",
        "voices": {
            "te-IN": "kavitha_te_conversation",
            "hi-IN": "simran_hi_conversation",
            "en-IN": "simran_en_conversation",
        },
    },
}

AMBIENT_SOUND_PRESETS: list[dict[str, str]] = [
    {"id": "NONE", "label": "Silent (No Background)", "description": "Pure studio voice pauses."},
    {
        "id": "OFFICE_AMBIENCE",
        "label": "Soft Office Room Tone",
        "description": "Subtle natural office room ambience.",
    },
    {
        "id": "OFFICE_TYPING",
        "label": "Office + Subtle Typing",
        "description": "Gentle office room tone with soft distant keyboard clicks.",
    },
    {
        "id": "CALL_CENTER_SOFT",
        "label": "Gentle Workspace Hum",
        "description": "Warm low-volume office murmur and soft workspace ambience.",
    },
]


def _v3(vid: str, name: str, gender: str, style: str) -> dict[str, Any]:
    return {
        "id": vid,
        "name": name,
        "gender": gender,
        "style": f"{style} · v3",
        "engine": "sarvam_v3",
        "multilingual": True,
    }


def _v4(vid: str, name: str, gender: str, style: str) -> dict[str, str]:
    return {"id": vid, "name": name, "gender": gender, "style": style, "engine": "sarvam"}


MULTILINGUAL_VOICES_V3: list[dict[str, Any]] = [
    _v3("priya", "Priya (Multilingual)", "female", "Natural Human"),
    _v3("kavitha", "Kavitha (Multilingual)", "female", "Warm Conversational"),
    _v3("pooja", "Pooja (Multilingual)", "female", "Friendly"),
    _v3("ritu", "Ritu (Multilingual)", "female", "Consultative"),
    _v3("simran", "Simran (Multilingual)", "female", "Sales & Support"),
    _v3("kavya", "Kavya (Multilingual)", "female", "Expressive"),
    _v3("ishita", "Ishita (Multilingual)", "female", "Clear"),
    _v3("shreya", "Shreya (Multilingual)", "female", "Crisp"),
    _v3("shubh", "Shubh (Multilingual)", "male", "Energetic Sales"),
    _v3("aditya", "Aditya (Multilingual)", "male", "Confident Sales"),
    _v3("rahul", "Rahul (Multilingual)", "male", "Natural Human"),
    _v3("rohan", "Rohan (Multilingual)", "male", "Calm Advisory"),
    _v3("tarun", "Tarun (Multilingual)", "male", "Clear Narration"),
    _v3("dev", "Dev (Multilingual)", "male", "Warm Conversational"),
    _v3("kabir", "Kabir (Multilingual)", "male", "Deep Steady"),
    _v3("aayan", "Aayan (Multilingual)", "male", "Modern Casual"),
]

SARVAM_V3_SPEAKER_IDS: frozenset[str] = frozenset(
    v["id"] for v in MULTILINGUAL_VOICES_V3
) | frozenset(
    {
        "neha", "roopa", "tanya", "shruti", "suhani", "amelia", "sophia", "rupali",
        "amit", "ratan", "varun", "manan", "sumit", "ashutosh", "advait", "anand",
        "sunny", "mani", "gokul", "vijay", "mohit", "rehan", "soham",
    }
)

CUSTOMER_VOICE_CATALOG: Mapping[str, list[dict[str, Any]]] = {
    "te-IN": [
        *MULTILINGUAL_VOICES_V3,
        _v4("tarun_te_narration", "Tarun (v4)", "male", "Clear Narration"),
        _v4("kavitha_te_conversation", "Kavitha (v4)", "female", "Conversational"),
        _v4("pooja_te_conversation", "Pooja (v4)", "female", "Conversational"),
        _v4("kavitha_te_narration", "Kavitha (v4)", "female", "Narration"),
    ],
    "hi-IN": [
        *MULTILINGUAL_VOICES_V3,
        _v4("aditya_hi_sales", "Aditya (v4)", "male", "Sales & Pitch"),
        _v4("aditya_hi_conversational", "Aditya (v4)", "male", "Conversational"),
        _v4("tarun_hi_sales", "Tarun (v4)", "male", "Sales"),
        _v4("sunny_hi_ads", "Sunny (v4)", "male", "Energetic"),
        _v4("rahul_hi_conversational", "Rahul (v4)", "male", "Conversational"),
        _v4("kabir_hi_conversational", "Kabir (v4)", "male", "Conversational"),
        _v4("simran_hi_conversation", "Simran (v4)", "female", "Conversational"),
        _v4("simran_hi_sales", "Simran (v4)", "female", "Sales"),
        _v4("ritu_hi_conversation", "Ritu (v4)", "female", "Warm Conversation"),
        _v4("kavya_hi_conversational", "Kavya (v4)", "female", "Conversational"),
        _v4("aarti_hi_customer", "Aarti (v4)", "female", "Customer Care"),
    ],
    "en-IN": [
        *MULTILINGUAL_VOICES_V3,
        _v4("dev_en_conversational", "Dev (v4)", "male", "Conversational"),
        _v4("deven_en_conversation", "Deven (v4)", "male", "Warm Conversation"),
        _v4("sunny_en_social", "Sunny (v4)", "male", "Friendly Social"),
        _v4("rohan_en_recovery", "Rohan (v4)", "male", "Calm Recovery"),
        _v4("shubh_en_ads", "Shubh (v4)", "male", "Energetic"),
        _v4("simran_en_conversation", "Simran (v4)", "female", "Conversational"),
        _v4("simran_en_sales", "Simran (v4)", "female", "Sales"),
        _v4("ishita_en_customer", "Ishita (v4)", "female", "Customer Care"),
        _v4("neha_en_customer", "Neha (v4)", "female", "Customer Care"),
        _v4("sophia_en_conversational", "Sophia (v4)", "female", "Conversational"),
    ],
}

_ROLE_PRESET_DEFAULTS: Mapping[str, dict[str, Any]] = {
    "OUTBOUND_SALES": {
        "name": "Outbound Sales Specialist",
        "role": "OUTBOUND_SALES",
        "vertical": "GENERAL",
        "persona_name": "Arjun",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Call prospect lists politely, introduce the business clearly in 15 seconds, "
            "share verified offerings and prices, handle questions strictly from facts, "
            "and book an appointment or callback."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "INBOUND_RECEPTIONIST": {
        "name": "24/7 Inbound Receptionist",
        "role": "INBOUND_RECEPTIONIST",
        "vertical": "GENERAL",
        "persona_name": "Divya",
        "primary_language": "te-IN",
        "supported_languages": ["te-IN", "hi-IN", "en-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Greet incoming callers warmly, answer timings, pricing, address, and policy questions "
            "from verified facts, and capture booking or callback details."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "SPEED_TO_LEAD": {
        "name": "Instant Speed-to-Lead Caller",
        "role": "SPEED_TO_LEAD",
        "vertical": "GENERAL",
        "persona_name": "Ananya",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Call new web or ad enquiries within seconds, confirm what they asked for, "
            "answer using verified business facts, and lock in a demo or visit slot."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "FOLLOW_UP": {
        "name": "Follow-Up & Quote Closer",
        "role": "FOLLOW_UP",
        "vertical": "GENERAL",
        "persona_name": "Vikram",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Follow up warmly with leads who previously enquired, address pending questions from "
            "facts, and confirm their preferred next step."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "APPOINTMENT_REMINDER": {
        "name": "Appointment Reminder Desk",
        "role": "APPOINTMENT_REMINDER",
        "vertical": "GENERAL",
        "persona_name": "Meera",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Confirm upcoming appointments cleanly, share address/timings if asked, and help "
            "reschedule when needed."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "FEEDBACK_RECOVERY": {
        "name": "Customer Feedback Caller",
        "role": "FEEDBACK_RECOVERY",
        "vertical": "GENERAL",
        "persona_name": "Rohan",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Thank recent customers, ask how their experience went, capture feedback cleanly, "
            "and schedule a follow-up if anything needs attention."
        ),
        "tools_enabled": ["capture_lead_details", "schedule_callback"],
    },
}

# The business types a tenant can sign up as. Keep this equal to the CHECK on tenant_agents.vertical
# (migration 004): Quick Setup copies the tenant's type onto its first agent, so any other value would
# be stored at sign-up and then fail there as a database error.
INDUSTRY_VERTICALS: tuple[str, ...] = (
    "REAL_ESTATE",
    "CLINICS_HOSPITALS",
    "EDTECH_COACHING",
    "AUTOMOTIVE_DEALERSHIPS",
    "SALONS_LOCAL_SERVICES",
    "B2B_SAAS_AGENCIES",
    "GENERAL",
)

_VERTICAL_PRESET_DEFAULTS: Mapping[str, dict[str, Any]] = {
    "REAL_ESTATE": {
        "name": "Site Visit & Lead Concierge",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Ananya",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Qualify property buyers warmly, check 2BHK/3BHK configuration, preferred budget, "
            "and book a weekend or weekday site visit slot."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "CLINICS_HOSPITALS": {
        "name": "Clinic Reception & Slot Coordinator",
        "role": "INBOUND_RECEPTIONIST",
        "persona_name": "Divya",
        "primary_language": "te-IN",
        "supported_languages": ["te-IN", "en-IN", "hi-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Help patients book or reschedule OP consultations, check doctor availability, "
            "and capture patient details cleanly."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "EDTECH_COACHING": {
        "name": "Admissions Counsellor",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Rohan",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Call prospective students within 30 seconds of inquiry, share batch timings & "
            "verified fee plans, and schedule a free demo session."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "AUTOMOTIVE_DEALERSHIPS": {
        "name": "Test Drive & Service Desk",
        "role": "FOLLOW_UP",
        "persona_name": "Vikram",
        "primary_language": "hi-IN",
        "supported_languages": ["hi-IN", "en-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Confirm test drive bookings, quote verified on-road showroom pricing, and remind customers "
            "about upcoming periodic car/bike service slots."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "SALONS_LOCAL_SERVICES": {
        "name": "Booking & Reminder Assistant",
        "role": "APPOINTMENT_REMINDER",
        "persona_name": "Meera",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN", "te-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["female"]),
        "system_instructions": (
            "Handle salon/spa bookings, confirm timings, remind repeat guests warmly, "
            "and answer service menu pricing from verified facts."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
    "B2B_SAAS_AGENCIES": {
        "name": "Discovery & Demo Qualifier",
        "role": "SPEED_TO_LEAD",
        "persona_name": "Arjun",
        "primary_language": "en-IN",
        "supported_languages": ["en-IN", "hi-IN"],
        "voice_config": dict(VOICE_GENDER_PRESETS["male"]),
        "system_instructions": (
            "Qualify inbound B2B leads on team size, current workflow pain points, and timeline, "
            "then book a 20-minute product walkthrough."
        ),
        "tools_enabled": ["capture_lead_details", "book_appointment", "schedule_callback"],
    },
}


_JSONB_LIST_COLUMNS: frozenset[str] = frozenset({"transcript_redacted"})
_JSONB_DICT_COLUMNS: frozenset[str] = frozenset(
    {
        "structured_extraction",
        "voice_config",
        "trigger_config",
        "objective_schema",
        "config",
        "dynamic_session_facts",
        "entity_price_map",
        "policy_claim_map",
        "hours_map",
        "fact_map",
        "item_lexicon",
        "canonical_json",
        "voice_profile",
        "features",
    }
)


def _agent_dict(row: asyncpg.Record) -> dict[str, Any]:
    out = _row_to_dict(row)
    if not isinstance(out.get("voice_config"), dict):
        out["voice_config"] = {}
    return out


def _row_to_dict(row: asyncpg.Record) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in row.items():
        if isinstance(value, uuid.UUID):
            out[key] = str(value)
        elif isinstance(value, dt.datetime | dt.date):
            out[key] = value.isoformat()
        elif isinstance(value, str) and key in _JSONB_LIST_COLUMNS:
            try:
                parsed = json.loads(value)
                out[key] = parsed if isinstance(parsed, list) else []
            except ValueError:
                out[key] = []
        elif isinstance(value, str) and key in _JSONB_DICT_COLUMNS:
            try:
                parsed = json.loads(value)
                out[key] = parsed if isinstance(parsed, dict) else {}
            except ValueError:
                out[key] = {}
        else:
            out[key] = value
    return out


def _enrich_lead_row(row: asyncpg.Record) -> dict[str, Any]:
    """Flatten structured_extraction fields onto lead rows for the Qualified Lead Sheet UI."""
    out = _row_to_dict(row)
    ext = out.get("structured_extraction")
    ext_map = ext if isinstance(ext, dict) else {}
    out["outcome"] = ext_map.get("outcome")
    out["qualification_score"] = ext_map.get("qualification_score")
    out["summary_en"] = ext_map.get("summary_en")
    out["next_action"] = ext_map.get("next_action")
    out["sentiment"] = ext_map.get("sentiment")
    slots = ext_map.get("captured_slots")
    out["captured_slots"] = slots if isinstance(slots, dict) else {}
    return out


class DuplicateAccountError(ValueError):
    """Raised when email or mobile number is already registered."""


class InvalidCredentialsError(ValueError):
    """Raised when email/password sign-in fails."""


def _slugify(name: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50]
    if len(stem) < 3:
        stem = f"biz-{stem}" if stem else f"biz-{secrets.token_hex(2)}"
    if not stem[0].isalpha():
        stem = f"b-{stem}"
    return stem


def _clean_tools(raw: Any) -> list[str]:
    return [str(t) for t in (raw or ()) if str(t) not in _DISALLOWED_AGENT_TOOLS]


class CustomerStore:
    """Business dashboard & API store executed exclusively under ``arohha_app`` RLS."""

    def __init__(
        self,
        database_url: str,
        max_size: int = 8,
        *,
        platform_database_url: str | None = None,
    ) -> None:
        self._database_url = database_url
        self._platform_database_url = platform_database_url
        self._max_size = max_size
        self._pool: asyncpg.Pool | None = None
        self._platform_pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=self._max_size)
        return self._pool

    async def _get_platform_pool(self) -> asyncpg.Pool:
        if not self._platform_database_url:
            raise RuntimeError("platform database URL is not configured for account registration/login")
        if self._platform_pool is None:
            self._platform_pool = await asyncpg.create_pool(
                self._platform_database_url, min_size=0, max_size=4
            )
        return self._platform_pool

    async def register_business(
        self,
        *,
        business_name: str,
        legal_name: str | None,
        owner_name: str,
        email: str,
        password: str,
        owner_mobile_e164: str,
        industry_vertical: str = "GENERAL",
        plan_slug: str = "pilot-payg",
        google_sub: str | None = None,
        lead_store: LeadStore | None = None,
        default_starter_credits_paise: int = 5000,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> dict[str, Any]:
        clean_email = email.strip().lower()
        clean_phone = normalise_phone(owner_mobile_e164)
        clean_brand = " ".join(business_name.split())[:120]
        clean_legal = " ".join((legal_name or business_name).split())[:200]
        clean_owner = " ".join(owner_name.split())[:120]
        clean_vertical = " ".join(industry_vertical.split()).upper()[:50] or "GENERAL"
        clean_google_sub = google_sub.strip()[:128] if google_sub and google_sub.strip() else None
        pw_hash = hash_password(password)

        pool = await self._get_platform_pool()
        bonus_paise = max(0, int(default_starter_credits_paise))
        event_id: uuid.UUID | None = None
        async with pool.acquire() as conn:
            async with conn.transaction():
                existing_user = await conn.fetchval(
                    "SELECT 1 FROM users_rbac WHERE LOWER(email) = $1 OR phone_e164 = $2 "
                    "OR ($3::text IS NOT NULL AND google_sub = $3) LIMIT 1",
                    clean_email,
                    clean_phone,
                    clean_google_sub,
                )
                if existing_user:
                    raise DuplicateAccountError(
                        "An account with this email, mobile number, or Google account already exists."
                    )
                existing_tenant = await conn.fetchval(
                    "SELECT 1 FROM tenants WHERE owner_mobile_e164 = $1 LIMIT 1",
                    clean_phone,
                )
                if existing_tenant:
                    raise DuplicateAccountError("A business with this owner mobile number already exists.")

                slug = _slugify(clean_brand)
                if await conn.fetchval("SELECT 1 FROM tenants WHERE slug = $1", slug):
                    slug = f"{slug[:45]}-{secrets.token_hex(2)}"

                tenant_row = await conn.fetchrow(
                    """
                    INSERT INTO tenants (
                        slug, legal_business_name, spoken_brand_name, industry_vertical,
                        owner_mobile_e164, fallback_human_e164, active_voice_model_id
                    )
                    VALUES ($1, $2, $3, $4, $5, $5, NULL)
                    RETURNING tenant_id, slug, spoken_brand_name
                    """,
                    slug,
                    clean_legal,
                    clean_brand,
                    clean_vertical,
                    clean_phone,
                )
                assert tenant_row is not None
                tenant_id = uuid.UUID(str(tenant_row["tenant_id"]))

                user_row = await conn.fetchrow(
                    """
                    INSERT INTO users_rbac (
                        tenant_id, email, phone_e164, full_name, role,
                        password_hash, password_updated_at, last_login_at, google_sub
                    )
                    VALUES ($1, $2, $3, $4, 'TENANT_OWNER', $5, NOW(), NOW(), $6)
                    RETURNING user_id, role
                    """,
                    tenant_id,
                    clean_email,
                    clean_phone,
                    clean_owner,
                    pw_hash,
                    clean_google_sub,
                )
                assert user_row is not None

                plan = await conn.fetchrow(
                    """
                    SELECT plan_id, slug, display_name, billing_mode, rate_per_minute_paise, features
                    FROM billing_plans
                    WHERE (slug = $1 OR is_active)
                    ORDER BY (slug = $1) DESC, rate_per_minute_paise DESC
                    LIMIT 1
                    """,
                    plan_slug,
                )
                if plan is not None:
                    await conn.execute(
                        """
                        INSERT INTO billing_accounts (tenant_id, plan_id, billing_mode, rate_per_minute_paise)
                        VALUES ($1, $2, $3, $4)
                        """,
                        tenant_id,
                        plan["plan_id"],
                        plan["billing_mode"],
                        plan["rate_per_minute_paise"],
                    )
                    raw_features = plan["features"]
                    parsed_features = (
                        json.loads(raw_features)
                        if isinstance(raw_features, str)
                        else (dict(raw_features) if isinstance(raw_features, Mapping) else {})
                    )
                    if "signup_bonus_paise" in parsed_features:
                        with suppress(TypeError, ValueError):
                            bonus_paise = max(0, int(parsed_features["signup_bonus_paise"]))
                else:
                    await conn.execute(
                        """
                        INSERT INTO billing_accounts (tenant_id, billing_mode, rate_per_minute_paise)
                        VALUES ($1, 'PREPAID_WALLET', 600)
                        """,
                        tenant_id,
                    )

                if bonus_paise > 0:
                    _ensure_db_on_path()
                    from billing.journal import post_manual_wallet_credit

                    event_id = await post_manual_wallet_credit(
                        conn,
                        tenant_id=tenant_id,
                        adjustment_id=uuid.uuid4(),
                        amount_paise=bonus_paise,
                        reason="signup_starter_credits",
                    )

            if event_id is not None and redis_cluster_url:
                try:
                    from billing.rebuild import rebuild_wallet
                    from billing.runtime import RuntimeConfig, create_redis_cluster
                    from billing.scripts import BillingScripts
                    from billing.wallet import credit_wallet

                    cfg = RuntimeConfig(
                        database_url=self._platform_database_url or self._database_url,
                        redis_url=redis_cluster_url,
                        remap_host=redis_remap_host,
                    )
                    client = create_redis_cluster(cfg)
                    try:
                        await client.initialize()
                        scripts = BillingScripts(client)
                        outcome = await credit_wallet(
                            scripts,
                            tenant_id=str(tenant_id),
                            event_id=str(event_id),
                            amount_paise=bonus_paise,
                        )
                        synced = outcome.code in ("CREDIT_APPLIED", "CREDIT_ALREADY_APPLIED")
                        if outcome.code == "WALLET_NOT_LOADED":
                            rebuilt = await rebuild_wallet(client, scripts, conn, tenant_id)
                            synced = rebuilt.status == "LOADED"
                        if synced:
                            await conn.execute(
                                "UPDATE outbox_events SET status = 'DELIVERED', delivered_at = NOW() "
                                "WHERE event_id = $1",
                                event_id,
                            )
                    finally:
                        await client.aclose()
                except Exception as err:
                    logger.warning(
                        "redis starter credit sync skipped for %s: %s",
                        tenant_id,
                        type(err).__name__,
                    )

        default_key: str | None = None
        if lead_store is not None:
            created_key = await lead_store.create_key(tenant_id, name="Business Portal Default")
            default_key = created_key.get("key")

        return {
            "tenant_id": str(tenant_id),
            "user_id": str(user_row["user_id"]),
            "role": str(user_row["role"]),
            "slug": str(tenant_row["slug"]),
            "brand_name": str(tenant_row["spoken_brand_name"]),
            "email": clean_email,
            "full_name": clean_owner,
            "plan_slug": str(plan["slug"]) if plan is not None else "pilot-payg",
            "starter_credits_paise": bonus_paise,
            "api_key": default_key,
        }

    async def login_user(self, *, email: str, password: str) -> dict[str, Any]:
        clean_email = email.strip().lower()
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT u.user_id, u.tenant_id, u.email, u.full_name, u.role, u.password_hash,
                       t.slug, t.spoken_brand_name
                FROM users_rbac AS u
                JOIN tenants AS t ON t.tenant_id = u.tenant_id
                WHERE LOWER(u.email) = $1
                  AND u.pii_erased_at IS NULL
                  AND t.account_status = 'ACTIVE'
                  AND t.pii_erased_at IS NULL
                """,
                clean_email,
            )
            if row is None or not verify_password(password, row["password_hash"]):
                raise InvalidCredentialsError("Invalid email or password.")
            await conn.execute(
                "UPDATE users_rbac SET last_login_at = NOW() WHERE user_id = $1",
                row["user_id"],
            )
        return {
            "tenant_id": str(row["tenant_id"]),
            "user_id": str(row["user_id"]),
            "role": str(row["role"]),
            "email": str(row["email"]),
            "full_name": str(row["full_name"] or ""),
            "slug": str(row["slug"]),
            "brand_name": str(row["spoken_brand_name"]),
        }

    async def find_user_by_google_sub(self, google_sub: str) -> dict[str, Any] | None:
        clean_sub = google_sub.strip()
        if not clean_sub:
            return None
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT u.user_id, u.tenant_id, u.email, u.full_name, u.role,
                       t.slug, t.spoken_brand_name
                FROM users_rbac AS u
                JOIN tenants AS t ON t.tenant_id = u.tenant_id
                WHERE u.google_sub = $1
                  AND u.pii_erased_at IS NULL
                  AND t.account_status = 'ACTIVE'
                  AND t.pii_erased_at IS NULL
                """,
                clean_sub,
            )
            if row is None:
                return None
            await conn.execute(
                "UPDATE users_rbac SET last_login_at = NOW() WHERE user_id = $1",
                row["user_id"],
            )
        return {
            "tenant_id": str(row["tenant_id"]),
            "user_id": str(row["user_id"]),
            "role": str(row["role"]),
            "email": str(row["email"]),
            "full_name": str(row["full_name"] or ""),
            "slug": str(row["slug"]),
            "brand_name": str(row["spoken_brand_name"]),
        }

    async def email_exists(self, email: str) -> bool:
        clean_email = email.strip().lower()
        if not clean_email:
            return False
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            found = await conn.fetchval(
                "SELECT 1 FROM users_rbac WHERE LOWER(email) = $1 AND pii_erased_at IS NULL LIMIT 1",
                clean_email,
            )
        return found is not None

    async def link_google_account(
        self,
        *,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
        google_sub: str,
        email: str,
    ) -> dict[str, Any]:
        clean_sub = google_sub.strip()[:128]
        clean_email = email.strip().lower()
        if not clean_sub or not clean_email:
            raise ValueError("Google account subject and email are required.")
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn, conn.transaction():
            existing_sub = await conn.fetchval(
                "SELECT user_id FROM users_rbac WHERE google_sub = $1 AND user_id <> $2 LIMIT 1",
                clean_sub,
                user_id,
            )
            if existing_sub is not None:
                raise DuplicateAccountError("This Google account is already linked to another user.")
            row = await conn.fetchrow(
                """
                UPDATE users_rbac
                SET google_sub = $3, last_login_at = NOW()
                WHERE user_id = $1
                  AND tenant_id = $2
                  AND LOWER(email) = $4
                  AND pii_erased_at IS NULL
                RETURNING user_id, tenant_id, email, full_name, role
                """,
                user_id,
                tenant_id,
                clean_sub,
                clean_email,
            )
            if row is None:
                raise ValueError("Signed-in account email does not match the Google account email.")
        return {
            "linked": True,
            "user_id": str(row["user_id"]),
            "tenant_id": str(row["tenant_id"]),
            "email": str(row["email"]),
        }

    async def find_user_by_email(self, email: str) -> dict[str, Any] | None:
        clean_email = email.strip().lower()
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT u.user_id, u.tenant_id, u.email, u.full_name, u.role,
                       t.slug, t.spoken_brand_name
                FROM users_rbac AS u
                JOIN tenants AS t ON t.tenant_id = u.tenant_id
                WHERE LOWER(u.email) = $1
                  AND u.pii_erased_at IS NULL
                  AND t.account_status = 'ACTIVE'
                  AND t.pii_erased_at IS NULL
                """,
                clean_email,
            )
            if row is None:
                return None
            await conn.execute(
                "UPDATE users_rbac SET last_login_at = NOW() WHERE user_id = $1",
                row["user_id"],
            )
        return {
            "tenant_id": str(row["tenant_id"]),
            "user_id": str(row["user_id"]),
            "role": str(row["role"]),
            "email": str(row["email"]),
            "full_name": str(row["full_name"] or ""),
            "slug": str(row["slug"]),
            "brand_name": str(row["spoken_brand_name"]),
        }

    async def get_session_profile(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            tenant_row = await conn.fetchrow(
                """
                SELECT tenant_id, slug, spoken_brand_name, legal_business_name,
                       industry_vertical, owner_mobile_e164, kyc_status, a2p_declaration_ref,
                       dlt_entity_id, forwarding_verified
                FROM tenants WHERE tenant_id = $1
                """,
                tenant_id,
            )
            if tenant_row is None:
                return None
            acct_row = await conn.fetchrow(
                """
                SELECT ba.billing_mode, ba.rate_per_minute_paise, ba.pulse_cost_paise,
                       bp.slug AS plan_slug, bp.display_name AS plan_name, bp.voice_profile
                FROM billing_accounts AS ba
                LEFT JOIN billing_plans AS bp ON bp.plan_id = ba.plan_id
                WHERE ba.tenant_id = $1
                """,
                tenant_id,
            )
            fg_version = await conn.fetchval(
                "SELECT version_number FROM tenant_fact_graphs WHERE tenant_id = $1 AND status = 'ACTIVE'",
                tenant_id,
            )
            kyc_audit = await conn.fetchval(
                "SELECT 1 FROM audit_logs WHERE tenant_id = $1 AND action = 'KYC_SUBMITTED' LIMIT 1",
                tenant_id,
            )
            user_row = None
            if user_id != tenant_id:
                user_row = await conn.fetchrow(
                    "SELECT email, full_name, role FROM users_rbac WHERE tenant_id = $1 AND user_id = $2",
                    tenant_id,
                    user_id,
                )
            balance_paise = await _ledger_balance(conn, tenant_id)
        voice_profile: Any = {}
        if acct_row is not None and acct_row["voice_profile"] is not None:
            raw_vp = acct_row["voice_profile"]
            voice_profile = json.loads(raw_vp) if isinstance(raw_vp, str) else dict(raw_vp)
        kyc_status = str(tenant_row["kyc_status"])
        dlt_id = tenant_row["dlt_entity_id"]
        return {
            "tenant_id": str(tenant_row["tenant_id"]),
            "slug": str(tenant_row["slug"]),
            "spoken_brand_name": str(tenant_row["spoken_brand_name"]),
            "legal_business_name": str(tenant_row["legal_business_name"]),
            "industry_vertical": str(tenant_row["industry_vertical"]),
            "owner_mobile_e164": str(tenant_row["owner_mobile_e164"] or ""),
            "kyc_status": kyc_status,
            "kyc_submitted": bool(kyc_status == "VERIFIED" or dlt_id or kyc_audit),
            "forwarding_verified": bool(tenant_row["forwarding_verified"]),
            "dlt_entity_id": dlt_id,
            "a2p_declaration_ref": tenant_row["a2p_declaration_ref"],
            "active_fact_version": fg_version,
            "wallet_balance_paise": balance_paise,
            "user": {
                "email": str(user_row["email"]) if user_row else None,
                "full_name": str(user_row["full_name"]) if user_row else None,
                "role": str(user_row["role"]) if user_row else "TENANT_OWNER",
            },
            "plan": {
                "slug": str(acct_row["plan_slug"]) if acct_row and acct_row["plan_slug"] else "pilot-payg",
                "display_name": (
                    str(acct_row["plan_name"])
                    if acct_row and acct_row["plan_name"]
                    else "Pilot Pay-As-You-Go"
                ),
                "billing_mode": str(acct_row["billing_mode"]) if acct_row else "PREPAID_WALLET",
                "rate_per_minute_paise": int(acct_row["rate_per_minute_paise"]) if acct_row else 600,
                "voice_profile": voice_profile,
            },
        }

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
            if row is None:
                return None
            out = _row_to_dict(row)
            if not isinstance(out.get("transcript_redacted"), list):
                out["transcript_redacted"] = []
            if not isinstance(out.get("structured_extraction"), dict):
                out["structured_extraction"] = {}
            langs = out.get("detected_languages")
            out["detected_languages"] = [str(lang) for lang in langs] if isinstance(langs, list) else []
            out["has_recording"] = bool(out.get("recording_s3_uri"))
            return out

    async def get_call_recording_uri(self, tenant_id: uuid.UUID, call_id: uuid.UUID) -> str | None:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT recording_s3_uri FROM call_sessions WHERE tenant_id = $1 AND call_id = $2",
                tenant_id,
                call_id,
            )
            if row is None or not row["recording_s3_uri"]:
                return None
            return str(row["recording_s3_uri"])

    async def list_agents(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at "
                "FROM tenant_agents WHERE tenant_id = $1 AND deleted_at IS NULL "
                "ORDER BY created_at ASC",
                tenant_id,
            )
            return [_agent_dict(r) for r in rows]

    async def get_agent(self, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at "
                "FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
                tenant_id,
                agent_id,
            )
            return _agent_dict(row) if row is not None else None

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
                _clean_tools(body.get("tools_enabled")),
                bool(body.get("is_active", True)),
            )
            assert row is not None
            return _agent_dict(row)

    async def create_preset_agent(self, tenant_id: uuid.UUID, preset_key: str) -> dict[str, Any]:
        upper = preset_key.strip().upper()
        if upper in _ROLE_PRESET_DEFAULTS:
            return await self.create_agent(tenant_id, dict(_ROLE_PRESET_DEFAULTS[upper]))
        preset = _VERTICAL_PRESET_DEFAULTS.get(upper)
        if preset is None:
            raise ValueError(f"unknown agent preset: {preset_key!r}")
        return await self.create_agent(tenant_id, {**preset, "vertical": upper})

    async def update_agent(
        self, tenant_id: uuid.UUID, agent_id: uuid.UUID, body: Mapping[str, Any]
    ) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            current = await conn.fetchrow(
                "SELECT * FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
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
                _clean_tools(body["tools_enabled"])
                if "tools_enabled" in body
                else _clean_tools(current["tools_enabled"]),
                bool(body.get("is_active", current["is_active"])),
            )
            return _agent_dict(row) if row is not None else None

    async def delete_agent(self, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any] | None:
        async with self._tenant_tx(tenant_id) as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
                tenant_id,
                agent_id,
            )
            if not exists:
                return None
            await conn.execute(
                "UPDATE campaigns SET agent_id = NULL WHERE tenant_id = $1 AND agent_id = $2",
                tenant_id,
                agent_id,
            )
            has_history = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM call_sessions WHERE tenant_id = $1 AND agent_id = $2
                ) OR EXISTS (
                    SELECT 1 FROM customer_memory WHERE tenant_id = $1 AND last_agent_id = $2
                )
                """,
                tenant_id,
                agent_id,
            )
            if has_history:
                await conn.execute(
                    "UPDATE tenant_agents SET is_active = FALSE, deleted_at = NOW() "
                    "WHERE tenant_id = $1 AND agent_id = $2",
                    tenant_id,
                    agent_id,
                )
                return {"agent_id": str(agent_id), "deleted": True, "mode": "soft"}
            await conn.execute(
                "DELETE FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2",
                tenant_id,
                agent_id,
            )
            return {"agent_id": str(agent_id), "deleted": True, "mode": "hard"}

    async def list_fact_graphs(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT fact_graph_id, version_number, status, entity_price_map, policy_claim_map, "
                "  hours_map, fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct, "
                "  created_at, canonical_json, compiled_prompt_prefix "
                "FROM tenant_fact_graphs WHERE tenant_id = $1 ORDER BY version_number DESC LIMIT 20",
                tenant_id,
            )
            versions = [_row_to_dict(r) for r in rows]
            for version in versions:
                # The form needs a few saved values back. The stored document and the prompt page
                # themselves stay on the server.
                version["form"] = manual_form_source(
                    version.pop("canonical_json", None),
                    version.pop("compiled_prompt_prefix", None),
                    version.get("fact_map"),
                )
            return versions

    async def get_knowledge_readiness(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                "SELECT fact_graph_id, version_number, status, entity_price_map, policy_claim_map, "
                "  hours_map, fact_map, canonical_json, compiled_prompt_prefix "
                "FROM tenant_fact_graphs WHERE tenant_id = $1 AND status = 'ACTIVE' "
                "ORDER BY version_number DESC LIMIT 1",
                tenant_id,
            )
            agents_count = int(
                await conn.fetchval(
                    "SELECT COUNT(*)::int FROM tenant_agents "
                    "WHERE tenant_id = $1 AND deleted_at IS NULL AND is_active = TRUE",
                    tenant_id,
                )
                or 0
            )
        fg = _row_to_dict(row) if row is not None else None
        return compute_golden_data_readiness(fg, agents_count=agents_count)

    async def create_manual_fact_graph(
        self, tenant_id: uuid.UUID, payload: Mapping[str, Any], *, activate: bool = True
    ) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            tenant_row = await conn.fetchrow(
                "SELECT legal_business_name, spoken_brand_name, industry_vertical, owner_mobile_e164 "
                "FROM tenants WHERE tenant_id = $1",
                tenant_id,
            )
            enriched = dict(payload)
            if tenant_row is not None:
                enriched.setdefault("legal_name", tenant_row["legal_business_name"])
                enriched.setdefault("brand_name", tenant_row["spoken_brand_name"])
                enriched.setdefault("industry_vertical", tenant_row["industry_vertical"])
                if not enriched.get("business_phone") and tenant_row["owner_mobile_e164"]:
                    enriched["business_phone"] = str(tenant_row["owner_mobile_e164"])
            bundle = build_manual_fact_graph(enriched)
            if activate:
                await conn.execute(
                    "UPDATE tenant_fact_graphs SET status = 'ARCHIVED' "
                    "WHERE tenant_id = $1 AND status = 'ACTIVE'",
                    tenant_id,
                )
            next_ver = await conn.fetchval(
                "SELECT COALESCE(MAX(version_number), 0) + 1 FROM tenant_fact_graphs WHERE tenant_id = $1",
                tenant_id,
            )
            status = "ACTIVE" if activate else "PREFLIGHT_VERIFIED"
            row = await conn.fetchrow(
                "INSERT INTO tenant_fact_graphs (tenant_id, version_number, status, canonical_json, "
                "  compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map, "
                "  fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct) "
                "VALUES ($1, $2, $3, $4::jsonb, $5, $6::jsonb, $7::jsonb, $8::jsonb, "
                "  $9::jsonb, $10::jsonb, $11, $12) "
                "RETURNING fact_graph_id, version_number, status, entity_price_map, "
                "  hours_map, fact_map, strict_bargaining_policy, max_discount_pct, created_at",
                tenant_id,
                int(next_ver),
                status,
                json.dumps(bundle.canonical_json),
                bundle.compiled_prompt_prefix,
                json.dumps(bundle.entity_price_map),
                json.dumps(bundle.policy_claim_map),
                json.dumps(bundle.hours_map),
                json.dumps(bundle.fact_map),
                json.dumps(bundle.item_lexicon),
                bundle.bargaining_policy,
                bundle.max_discount_pct,
            )
            assert row is not None
            return _row_to_dict(row)

    async def ingest_website_fact_graph(self, tenant_id: uuid.UUID, url: str) -> dict[str, Any]:
        async with self._tenant_tx(tenant_id) as conn:
            tenant_row = await conn.fetchrow(
                "SELECT legal_business_name, spoken_brand_name, industry_vertical, owner_mobile_e164 "
                "FROM tenants WHERE tenant_id = $1",
                tenant_id,
            )
            brand = str(tenant_row["spoken_brand_name"]) if tenant_row else "Business"
            legal = str(tenant_row["legal_business_name"]) if tenant_row else brand
            vertical = str(tenant_row["industry_vertical"]) if tenant_row else "GENERAL"
            owner_phone = (
                str(tenant_row["owner_mobile_e164"])
                if tenant_row and tenant_row["owner_mobile_e164"]
                else None
            )
        draft = await ingest_website_url(url, business_name=brand)
        bundle = build_website_fact_graph(
            draft,
            legal_name=legal,
            brand_name=brand,
            industry_vertical=vertical,
            owner_mobile_e164=owner_phone,
        )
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
                "  fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct) "
                "VALUES ($1, $2, 'PREFLIGHT_VERIFIED', $3::jsonb, $4, $5::jsonb, "
                "  $6::jsonb, $7::jsonb, $8::jsonb, $9::jsonb, $10, $11) "
                "RETURNING fact_graph_id, version_number, status, entity_price_map, "
                "  hours_map, fact_map, created_at",
                tenant_id,
                int(next_ver),
                json.dumps(bundle.canonical_json),
                bundle.compiled_prompt_prefix,
                json.dumps(bundle.entity_price_map),
                json.dumps(bundle.policy_claim_map),
                json.dumps(bundle.hours_map),
                json.dumps(bundle.fact_map),
                json.dumps(bundle.item_lexicon),
                bundle.bargaining_policy,
                bundle.max_discount_pct,
            )
            assert row is not None
            return {**_row_to_dict(row), "rendered_with": draft.rendered_with, "title": draft.title}

    async def list_leads(self, tenant_id: uuid.UUID, *, limit: int = 100) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT l.lead_id, l.phone_e164, l.customer_name, l.source, l.agent_id, "
                "  l.dynamic_session_facts, l.dynamic_session_facts->>'note' AS note, "
                "  l.status, l.attempts, l.last_attempt_at, l.next_attempt_at, l.call_id, l.created_at, "
                "  c.call_status, c.duration_seconds, c.direction, c.structured_extraction "
                "FROM campaign_leads AS l "
                "LEFT JOIN call_sessions AS c ON c.call_id = l.call_id "
                "WHERE l.tenant_id = $1 AND l.pii_erased_at IS NULL "
                "ORDER BY l.created_at DESC LIMIT $2",
                tenant_id,
                max(1, min(limit, 200)),
            )
            return [_enrich_lead_row(r) for r in rows]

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
        # The lead inbox is listed too, flagged: pausing it or choosing 24/7 for it happens here.
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT c.campaign_id, c.name, c.call_category, c.trai_route, c.status, c.agent_id, "
                "  c.calling_window, c.scheduled_at, c.created_at, c.is_lead_inbox, "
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
            declaration = body.get("a2p_declaration_ref")
            if not declaration:
                declaration = await conn.fetchval(
                    "SELECT a2p_declaration_ref FROM tenants WHERE tenant_id = $1",
                    tenant_id,
                )
            start_now = bool(body.get("start_immediately", False))
            if start_now and not declaration:
                raise ValueError(
                    "Outbound campaigns cannot start until A2P compliance is approved in Control Room."
                )
        if start_now:
            readiness = await self.get_knowledge_readiness(tenant_id)
            if not readiness["ready"]:
                missing = ", ".join(readiness["missing_required"])
                raise ValueError(
                    f"Complete your Business Knowledge before starting calls: missing {missing}."
                )
        async with self._tenant_tx(tenant_id) as conn:
            calling_window = str(body.get("calling_window") or "TRAI_09_21_IST").strip().upper()
            if calling_window not in {"TRAI_09_21_IST", "ANYTIME_24X7"}:
                calling_window = "TRAI_09_21_IST"
            initial_status = "RUNNING" if start_now else "DRAFT"
            row = await conn.fetchrow(
                "INSERT INTO campaigns (tenant_id, name, call_category, trai_route, "
                "  a2p_declaration_ref, fact_graph_id, agent_id, status, calling_window) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) "
                "RETURNING campaign_id, name, call_category, trai_route, status, calling_window, "
                "  agent_id, created_at",
                tenant_id,
                str(body["name"]),
                str(body.get("call_category", "SERVICE")),
                str(body.get("trai_route", "1600")),
                declaration,
                uuid.UUID(str(fg_id)),
                uuid.UUID(str(body["agent_id"])) if body.get("agent_id") else None,
                initial_status,
                calling_window,
            )
            assert row is not None
            return _row_to_dict(row)

    async def list_campaign_leads(
        self, tenant_id: uuid.UUID, campaign_id: uuid.UUID, *, limit: int = 100
    ) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            exists = await conn.fetchval(
                "SELECT 1 FROM campaigns WHERE tenant_id = $1 AND campaign_id = $2",
                tenant_id,
                campaign_id,
            )
            if not exists:
                raise LookupError("campaign not found")
            rows = await conn.fetch(
                "SELECT l.lead_id, l.phone_e164, l.customer_name, l.source, l.agent_id, "
                "  l.dynamic_session_facts, l.dynamic_session_facts->>'note' AS note, "
                "  l.status, l.attempts, l.last_attempt_at, l.next_attempt_at, l.call_id, l.created_at, "
                "  c.call_status, c.duration_seconds, c.direction, c.structured_extraction "
                "FROM campaign_leads AS l "
                "LEFT JOIN call_sessions AS c ON c.call_id = l.call_id "
                "WHERE l.tenant_id = $1 AND l.campaign_id = $2 AND l.pii_erased_at IS NULL "
                "ORDER BY l.created_at DESC LIMIT $3",
                tenant_id,
                campaign_id,
                max(1, min(limit, 500)),
            )
            return [_enrich_lead_row(r) for r in rows]

    async def add_campaign_leads_bulk(
        self,
        tenant_id: uuid.UUID,
        campaign_id: uuid.UUID,
        leads_input: Sequence[Mapping[str, Any]],
        *,
        lead_store: LeadStore | None = None,
    ) -> dict[str, Any]:
        if len(leads_input) > 1000:
            raise ValueError("upload at most 1,000 numbers per batch")
        added = 0
        updated = 0
        invalid: list[dict[str, Any]] = []
        campaign_status = "DRAFT"
        async with self._tenant_tx(tenant_id) as conn:
            camp = await conn.fetchrow(
                "SELECT campaign_id, status FROM campaigns WHERE tenant_id = $1 AND campaign_id = $2",
                tenant_id,
                campaign_id,
            )
            if camp is None:
                raise LookupError("campaign not found")
            campaign_status = str(camp["status"])
            for idx, item in enumerate(leads_input, start=1):
                raw_phone = item.get("phone")
                try:
                    phone = normalise_phone(raw_phone)
                except LeadRejectedError as err:
                    invalid.append({"row": idx, "phone": str(raw_phone or ""), "error": str(err)})
                    continue
                name_raw = item.get("name")
                name = " ".join(str(name_raw).split())[:120] if name_raw else None
                note_raw = item.get("note")
                note = " ".join(str(note_raw).split())[:500] if note_raw else None
                facts = json.dumps({"note": note} if note else {}, ensure_ascii=False)
                row = await conn.fetchrow(
                    """
                    INSERT INTO campaign_leads AS l (
                        tenant_id, campaign_id, phone_e164, customer_name,
                        dynamic_session_facts, source
                    )
                    VALUES ($1, $2, $3, $4, $5::jsonb, 'bulk-csv')
                    ON CONFLICT (campaign_id, phone_e164) DO UPDATE SET
                        customer_name = COALESCE(EXCLUDED.customer_name, l.customer_name),
                        dynamic_session_facts = EXCLUDED.dynamic_session_facts,
                        status = CASE WHEN l.status = 'DIALLED' THEN l.status ELSE 'PENDING' END,
                        attempts = CASE WHEN l.status = 'DIALLED' THEN l.attempts ELSE 0 END,
                        next_attempt_at = CASE
                            WHEN l.status = 'DIALLED' THEN l.next_attempt_at
                            ELSE NOW()
                        END
                    RETURNING (xmax = 0) AS created
                    """,
                    tenant_id,
                    campaign_id,
                    phone,
                    name,
                    facts,
                )
                if row is not None and row["created"]:
                    added += 1
                else:
                    updated += 1
        if campaign_status == "RUNNING" and lead_store is not None and (added + updated) > 0:
            await lead_store._notify_dialer(str(campaign_id), tenant_id)
        return {
            "campaign_id": str(campaign_id),
            "added": added,
            "updated": updated,
            "invalid": invalid,
        }

    async def update_campaign_status(
        self,
        tenant_id: uuid.UUID,
        campaign_id: uuid.UUID,
        status: str,
        *,
        calling_window: str | None = None,
        lead_store: LeadStore | None = None,
    ) -> dict[str, Any]:
        clean_status = status.strip().upper()
        if clean_status not in {"DRAFT", "RUNNING", "PAUSED"}:
            raise ValueError("status must be DRAFT, RUNNING, or PAUSED")
        clean_window: str | None = None
        if calling_window is not None:
            clean_window = calling_window.strip().upper()
            if clean_window not in {"TRAI_09_21_IST", "ANYTIME_24X7"}:
                raise ValueError("calling_window must be TRAI_09_21_IST or ANYTIME_24X7")
        if clean_status == "RUNNING":
            readiness = await self.get_knowledge_readiness(tenant_id)
            if not readiness["ready"]:
                missing = ", ".join(readiness["missing_required"])
                raise ValueError(
                    f"Complete your Business Knowledge before starting calls: missing {missing}."
                )
        async with self._tenant_tx(tenant_id) as conn:
            declaration: str | None = None
            if clean_status == "RUNNING":
                declaration = await conn.fetchval(
                    "SELECT a2p_declaration_ref FROM tenants WHERE tenant_id = $1",
                    tenant_id,
                )
                if not declaration:
                    raise ValueError(
                        "Approve Outbound A2P declaration in Control Room → Tenants before starting calls."
                    )
                fg_id = await conn.fetchval(
                    "SELECT fact_graph_id FROM tenant_fact_graphs "
                    "WHERE tenant_id = $1 AND status = 'ACTIVE' LIMIT 1",
                    tenant_id,
                )
                if fg_id is None:
                    raise ValueError("Activate a Business Fact-Graph first before starting calls.")
            row = await conn.fetchrow(
                """
                UPDATE campaigns
                SET status = $3,
                    a2p_declaration_ref = COALESCE(a2p_declaration_ref, $4),
                    calling_window = COALESCE($5, calling_window)
                WHERE tenant_id = $1 AND campaign_id = $2
                RETURNING campaign_id, name, status, calling_window, agent_id, created_at
                """,
                tenant_id,
                campaign_id,
                clean_status,
                declaration,
                clean_window,
            )
            if row is None:
                raise LookupError("campaign not found")
            result = _row_to_dict(row)
        if clean_status == "RUNNING" and lead_store is not None:
            await lead_store._notify_dialer(str(campaign_id), tenant_id)
        return result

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
                tenant_id=tenant_id,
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
        self, tenant_id: uuid.UUID, *, name: str, lead_store: LeadStore
    ) -> dict[str, Any]:
        # The scopes in the answer are the ones the key was stored with, never the ones asked for.
        return await lead_store.create_key(tenant_id, name=name)

    async def list_numbers(self, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT number_id, e164_number, number_type, telecom_circle, status, assigned_agent_id "
                "FROM telecom_number_inventory WHERE assigned_tenant_id = $1 ORDER BY e164_number",
                tenant_id,
            )
            return [_row_to_dict(r) for r in rows]

    async def get_telephony_overview(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        assigned = await self.list_numbers(tenant_id)
        async with self._tenant_tx(tenant_id) as conn:
            t_row = await conn.fetchrow(
                "SELECT owner_mobile_e164, carrier_operator, forwarding_setup_method, "
                "  forwarding_verified, forwarding_agent_id "
                "FROM tenants WHERE tenant_id = $1",
                tenant_id,
            )
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            pool_rows = await conn.fetch(
                "SELECT number_id, e164_number, number_type, telecom_circle, provider "
                "FROM telecom_number_inventory "
                "WHERE assigned_tenant_id IS NULL AND status = 'ACTIVE' "
                "  AND number_type IN ('DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN') "
                "ORDER BY number_type, telecom_circle, e164_number"
            )
            shared_did = await conn.fetchval(
                "SELECT e164_number FROM telecom_number_inventory "
                "WHERE number_type = 'SHARED_INGRESS_DID' AND status = 'ACTIVE' "
                "ORDER BY created_at ASC LIMIT 1"
            )
            byoc_rows = await conn.fetch(
                "SELECT trunk_id, name, provider, direction, sip_address, max_concurrent_channels, "
                "  health_status, is_active, created_at "
                "FROM sip_trunks WHERE tenant_id = $1 ORDER BY created_at DESC",
                tenant_id,
            )
        fwd = _row_to_dict(t_row) if t_row is not None else {}
        fwd["shared_ingress_did"] = str(shared_did) if shared_did else "+914047362900"
        return {
            "assigned_numbers": assigned,
            "available_pool": [_row_to_dict(r) for r in pool_rows],
            "forwarding": fwd,
            "byoc_trunks": [_row_to_dict(r) for r in byoc_rows],
        }

    async def _verify_tenant_agent(self, tenant_id: uuid.UUID, agent_id: uuid.UUID | None) -> None:
        if agent_id is None:
            return
        async with self._tenant_tx(tenant_id) as conn:
            found = await conn.fetchval(
                "SELECT 1 FROM tenant_agents WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
                tenant_id,
                agent_id,
            )
        if not found:
            raise ValueError("Selected AI agent was not found for this business.")

    async def claim_pool_number(
        self, tenant_id: uuid.UUID, number_id: uuid.UUID, *, agent_id: uuid.UUID | None = None
    ) -> dict[str, Any]:
        await self._verify_tenant_agent(tenant_id, agent_id)
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                UPDATE telecom_number_inventory
                SET assigned_tenant_id = $2,
                    assigned_agent_id = $3
                WHERE number_id = $1
                  AND assigned_tenant_id IS NULL
                  AND status = 'ACTIVE'
                  AND number_type IN ('DEDICATED_CITY_DID', 'DEDICATED_MOBILE_VMN')
                RETURNING number_id, e164_number, number_type, telecom_circle, provider,
                          status, assigned_agent_id
                """,
                number_id,
                tenant_id,
                agent_id,
            )
        if row is None:
            raise LookupError("That number is no longer available in the pool.")
        return _row_to_dict(row)

    async def update_number_agent(
        self, tenant_id: uuid.UUID, number_id: uuid.UUID, *, agent_id: uuid.UUID | None
    ) -> dict[str, Any] | None:
        await self._verify_tenant_agent(tenant_id, agent_id)
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                """
                UPDATE telecom_number_inventory
                SET assigned_agent_id = $3
                WHERE number_id = $1 AND assigned_tenant_id = $2
                RETURNING number_id, e164_number, number_type, telecom_circle, status, assigned_agent_id
                """,
                number_id,
                tenant_id,
                agent_id,
            )
            return _row_to_dict(row) if row is not None else None

    async def release_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> bool:
        pool = await self._get_platform_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT provider FROM telecom_number_inventory "
                "WHERE number_id = $1 AND assigned_tenant_id = $2",
                number_id,
                tenant_id,
            )
            if row is None:
                return False
            if str(row["provider"]) == "BYOT":
                await conn.execute(
                    "UPDATE telecom_number_inventory "
                    "SET assigned_tenant_id = NULL, assigned_agent_id = NULL, status = 'RETIRED' "
                    "WHERE number_id = $1 AND assigned_tenant_id = $2",
                    number_id,
                    tenant_id,
                )
            else:
                await conn.execute(
                    "UPDATE telecom_number_inventory "
                    "SET assigned_tenant_id = NULL, assigned_agent_id = NULL "
                    "WHERE number_id = $1 AND assigned_tenant_id = $2",
                    number_id,
                    tenant_id,
                )
            return True

    async def update_forwarding_config(
        self,
        tenant_id: uuid.UUID,
        *,
        carrier_operator: str,
        forwarding_setup_method: str,
        agent_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        carrier = carrier_operator.strip().upper()
        if carrier not in {"JIO", "AIRTEL", "VI", "BSNL", "SIP_BYOT"}:
            raise ValueError("Unsupported carrier operator.")
        method = forwarding_setup_method.strip().upper()
        if method not in {"NATIVE_OS_SETTINGS", "CARRIER_APP", "DEDICATED_DID", "LEGACY_USSD", "SIP_BYOT"}:
            raise ValueError("Unsupported forwarding setup method.")
        await self._verify_tenant_agent(tenant_id, agent_id)
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                """
                UPDATE tenants
                SET carrier_operator = $2,
                    forwarding_setup_method = $3,
                    forwarding_agent_id = $4
                WHERE tenant_id = $1
                RETURNING owner_mobile_e164, carrier_operator, forwarding_setup_method,
                          forwarding_verified, forwarding_agent_id
                """,
                tenant_id,
                carrier,
                method,
                agent_id,
            )
            assert row is not None
            return _row_to_dict(row)

    async def get_forwarding_diagnostics(self, tenant_id: uuid.UUID) -> dict[str, Any]:
        """Return live call-forwarding readiness and recent INBOUND_DIVERSION call metrics."""
        overview = await self.get_telephony_overview(tenant_id)
        fwd = dict(overview.get("forwarding") or {})
        agent_name: str | None = None
        fwd_agent_id = fwd.get("forwarding_agent_id")
        div_total = 0
        div_resolved = 0
        last_div_at: str | None = None
        async with self._tenant_tx(tenant_id) as conn:
            if fwd_agent_id:
                with suppress(ValueError):
                    name_val = await conn.fetchval(
                        "SELECT name FROM tenant_agents "
                        "WHERE tenant_id = $1 AND agent_id = $2 AND deleted_at IS NULL",
                        tenant_id,
                        uuid.UUID(str(fwd_agent_id)),
                    )
                    if isinstance(name_val, str) and name_val.strip():
                        agent_name = name_val.strip()
            stats_row = await conn.fetchrow(
                "SELECT COUNT(*) AS total, "
                "  COUNT(*) FILTER (WHERE call_status = 'COMPLETED_RESOLVED') AS resolved, "
                "  MAX(started_at) AS last_diverted_call_at "
                "FROM call_sessions "
                "WHERE tenant_id = $1 AND trai_series_route = 'INBOUND_DIVERSION'",
                tenant_id,
            )
            if stats_row is not None:
                div_total = int(stats_row["total"] or 0)
                div_resolved = int(stats_row["resolved"] or 0)
                last_dt = stats_row["last_diverted_call_at"]
                if isinstance(last_dt, dt.datetime | dt.date):
                    last_div_at = last_dt.isoformat()
        return {
            "owner_mobile_e164": fwd.get("owner_mobile_e164"),
            "carrier_operator": fwd.get("carrier_operator"),
            "forwarding_setup_method": fwd.get("forwarding_setup_method"),
            "forwarding_verified": bool(fwd.get("forwarding_verified")),
            "forwarding_agent_id": fwd_agent_id,
            "forwarding_agent_name": agent_name,
            "shared_ingress_did": fwd.get("shared_ingress_did"),
            "diverted_calls_total": div_total,
            "diverted_calls_resolved": div_resolved,
            "last_diverted_call_at": last_div_at,
            "ready_to_receive": bool(
                fwd.get("owner_mobile_e164")
                and fwd.get("carrier_operator")
                and fwd.get("shared_ingress_did")
            ),
        }

    async def register_byoc_number(
        self,
        tenant_id: uuid.UUID,
        *,
        e164_number: str,
        provider: str,
        telecom_circle: str,
        sip_address: str,
        auth_username: str | None = None,
        direction: str = "BOTH",
        agent_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        clean_phone = normalise_phone(e164_number)
        clean_provider = provider.strip().upper()
        if clean_provider not in {"PLIVO", "EXOTEL_VSIP", "VOBIZ", "TATA_TELE", "AIRTEL_IQ", "BYOT"}:
            raise ValueError("Provider must be one of PLIVO, EXOTEL_VSIP, VOBIZ, TATA_TELE, AIRTEL_IQ, BYOT.")
        clean_dir = direction.strip().upper()
        if clean_dir not in {"INBOUND", "OUTBOUND", "BOTH"}:
            clean_dir = "BOTH"
        clean_sip = sip_address.strip()
        if not clean_sip or len(clean_sip) < 4 or " " in clean_sip:
            raise ValueError("Valid SIP Trunk domain/IP (e.g. sip.exotel.com) is required.")
        lower_sip = clean_sip.lower()
        if any(bad in lower_sip for bad in ("127.0.0.1", "localhost", "169.254.")) or lower_sip.startswith(
            "0."
        ):
            raise ValueError("SIP address cannot point to a loopback or metadata address.")
        await self._verify_tenant_agent(tenant_id, agent_id)

        pool = await self._get_platform_pool()
        async with pool.acquire() as conn, conn.transaction():
            slug = await conn.fetchval("SELECT slug FROM tenants WHERE tenant_id = $1", tenant_id)
            trunk_name = f"byoc-{slug or str(tenant_id)[:8]}-{clean_phone[-4:]}"
            trunk_row = await conn.fetchrow(
                """
                INSERT INTO sip_trunks (
                    name, provider, direction, sip_address, auth_username,
                    max_concurrent_channels, max_cps, cost_per_minute_subpaise,
                    priority, tenant_id, is_active, health_status
                )
                VALUES ($1, $2, $3, $4, $5, 60, 10, 0, 50, $6, TRUE, 'HEALTHY')
                ON CONFLICT (name) DO UPDATE SET
                    provider = EXCLUDED.provider,
                    direction = EXCLUDED.direction,
                    sip_address = EXCLUDED.sip_address,
                    auth_username = EXCLUDED.auth_username,
                    tenant_id = EXCLUDED.tenant_id,
                    is_active = TRUE,
                    health_status = 'HEALTHY'
                RETURNING trunk_id, name, provider, direction, sip_address
                """,
                trunk_name,
                clean_provider,
                clean_dir,
                clean_sip,
                auth_username.strip() if auth_username and auth_username.strip() else None,
                tenant_id,
            )
            assert trunk_row is not None
            sip_uri = clean_sip if clean_sip.startswith("sip:") else f"sip:{clean_sip}"
            existing_num = await conn.fetchrow(
                "SELECT number_id, assigned_tenant_id FROM telecom_number_inventory WHERE e164_number = $1",
                clean_phone,
            )
            if existing_num is not None and existing_num["assigned_tenant_id"] not in (None, tenant_id):
                raise ValueError("This phone number is already registered to another account.")
            num_row = await conn.fetchrow(
                """
                INSERT INTO telecom_number_inventory (
                    e164_number, number_type, telecom_circle, provider, sip_trunk_uri,
                    max_concurrent_channels, monthly_rental_cost_paise, assigned_tenant_id,
                    assigned_agent_id, status
                )
                VALUES ($1, 'DEDICATED_MOBILE_VMN', $2, 'BYOT', $3, 60, 0, $4, $5, 'ACTIVE')
                ON CONFLICT (e164_number) DO UPDATE SET
                    telecom_circle = EXCLUDED.telecom_circle,
                    provider = 'BYOT',
                    sip_trunk_uri = EXCLUDED.sip_trunk_uri,
                    assigned_tenant_id = EXCLUDED.assigned_tenant_id,
                    assigned_agent_id = EXCLUDED.assigned_agent_id,
                    status = 'ACTIVE'
                RETURNING number_id, e164_number, number_type, telecom_circle, provider,
                          status, assigned_agent_id
                """,
                clean_phone,
                telecom_circle.strip()[:30] or "Pan-India BYOC",
                sip_uri[:255],
                tenant_id,
                agent_id,
            )
            assert num_row is not None
        return {"number": _row_to_dict(num_row), "trunk": _row_to_dict(trunk_row)}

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

    async def quick_setup_employee(self, tenant_id: uuid.UUID, payload: Mapping[str, Any]) -> dict[str, Any]:
        """One-screen employee setup: compiles verified facts if needed and creates the AI employee."""
        job_mode = str(payload.get("job_mode") or "INSTANT").strip().upper()
        role_map = {
            "INSTANT": "SPEED_TO_LEAD",
            "INBOUND": "INBOUND_RECEPTIONIST",
            "BULK": "OUTBOUND_SALES",
        }
        mapped_role = role_map.get(job_mode, "SPEED_TO_LEAD")
        employee_name = " ".join(str(payload.get("employee_name") or "Kavya").split())[:80] or "Kavya"
        role_title = (
            " ".join(str(payload.get("role_title") or "AI Voice Assistant").split())[:120]
            or "AI Voice Assistant"
        )
        primary_language = str(payload.get("primary_language") or "te-IN").strip()
        if primary_language not in ("te-IN", "hi-IN", "en-IN"):
            primary_language = "en-IN"
        gender = "male" if str(payload.get("gender") or "female").strip().lower() == "male" else "female"
        prompt_summary = str(payload.get("prompt_summary") or "").strip()
        website_url = str(payload.get("website_url") or "").strip()

        async with self._tenant_tx(tenant_id) as conn:
            tenant_row = await conn.fetchrow(
                "SELECT legal_business_name, spoken_brand_name, industry_vertical, owner_mobile_e164 "
                "FROM tenants WHERE tenant_id = $1",
                tenant_id,
            )
            active_fg = await conn.fetchrow(
                "SELECT fact_graph_id, version_number, status FROM tenant_fact_graphs "
                "WHERE tenant_id = $1 AND status = 'ACTIVE' LIMIT 1",
                tenant_id,
            )

        vertical = str(tenant_row["industry_vertical"]) if tenant_row else "GENERAL"
        brand_name = str(tenant_row["spoken_brand_name"]) if tenant_row else "Business"
        legal_name = str(tenant_row["legal_business_name"]) if tenant_row else brand_name
        owner_phone = (
            str(tenant_row["owner_mobile_e164"]) if tenant_row and tenant_row["owner_mobile_e164"] else None
        )

        fg_result: dict[str, Any] | None = _row_to_dict(active_fg) if active_fg is not None else None
        raw_items = list(payload.get("items") or ())
        clean_items = [
            dict(it) for it in raw_items if isinstance(it, Mapping) and str(it.get("name") or "").strip()
        ]
        update_facts = bool(payload.get("update_facts", True))

        raw_city = str(payload.get("city") or "").strip()
        raw_state = str(payload.get("state") or "").strip()
        raw_line1 = str(payload.get("address_line1") or "").strip()
        raw_pincode = str(payload.get("pincode") or "").strip()
        has_confirmed_address = bool(raw_city and re.match(r"^[1-9]\d{5}$", raw_pincode))
        address_arg: dict[str, Any] | None = (
            {
                "line1": raw_line1 or raw_city,
                "city": raw_city,
                "state": raw_state or "India",
                "pincode": raw_pincode,
            }
            if has_confirmed_address
            else None
        )

        raw_open = str(payload.get("open_time") or "").strip()
        raw_close = str(payload.get("close_time") or "").strip()
        clock_re = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
        schedule_arg: dict[str, Any] | None = None
        if clock_re.match(raw_open) and clock_re.match(raw_close) and raw_open < raw_close:
            day_win = [{"open": raw_open, "close": raw_close}]
            schedule_arg = {
                "mon": day_win,
                "tue": day_win,
                "wed": day_win,
                "thu": day_win,
                "fri": day_win,
                "sat": day_win,
                "sun": [],
            }

        about_lines = [line.strip() for line in prompt_summary.splitlines() if line.strip()][:6]
        pending_bundle: CompiledFactBundle | None = None
        source_upload_url: str | None = None

        if website_url:
            with suppress(UnsafeIngestUrlError, FactGraphBuildError):
                draft = await ingest_website_url(website_url, business_name=brand_name)
                pending_bundle = build_website_fact_graph(
                    draft,
                    legal_name=legal_name,
                    brand_name=brand_name,
                    industry_vertical=vertical,
                    owner_mobile_e164=owner_phone,
                    primary_language=primary_language,
                    extra_items=clean_items if update_facts else (),
                    extra_about=about_lines,
                    address=address_arg,
                    schedule=schedule_arg,
                )
                source_upload_url = draft.source_url

        if pending_bundle is None and clean_items and (update_facts or active_fg is None):
            manual_payload: dict[str, Any] = {
                "legal_name": legal_name,
                "brand_name": brand_name,
                "industry_vertical": vertical,
                "persona_name": employee_name,
                "primary_language": primary_language,
                "business_phone": owner_phone or "",
                "items": clean_items,
                "about_lines": about_lines
                or [f"{brand_name} assists callers politely and answers strictly from verified facts."],
            }
            if address_arg is not None:
                manual_payload["address"] = address_arg
            if schedule_arg is not None:
                manual_payload["schedule"] = schedule_arg
            pending_bundle = build_manual_fact_graph(manual_payload)

        preset_voices = dict(VOICE_GENDER_PRESETS[gender]["voices"])
        raw_mode = str(payload.get("language_mode") or "AUTO").strip().upper()
        lang_mode = "STRICT" if raw_mode == "STRICT" else "AUTO"
        extra_langs = [lang for lang in ("en-IN", "hi-IN", "te-IN") if lang != primary_language]
        supported = [primary_language] if lang_mode == "STRICT" else [primary_language, *extra_langs]
        default_instr = prompt_summary or (
            f"Represent {brand_name} warmly as {employee_name}, answer strictly from verified facts, "
            "and help callers book an appointment or callback."
        )
        voice_cfg = {
            "gender": gender,
            "voices": preset_voices,
            "language_mode": lang_mode,
            "asr_language": primary_language if lang_mode == "STRICT" else "auto",
            "emotion": "WARM_FRIENDLY",
            "pace": 1.0,
            "barge_in": True,
        }
        tools_list = ["capture_lead_details", "book_appointment", "schedule_callback"]

        async with self._tenant_tx(tenant_id) as conn:
            if pending_bundle is not None:
                if source_upload_url is not None:
                    await conn.execute(
                        "INSERT INTO uploads (tenant_id, upload_kind, source_url, status) "
                        "VALUES ($1, 'WEBSITE_URL', $2, 'EXTRACTED')",
                        tenant_id,
                        source_upload_url,
                    )
                await conn.execute(
                    "UPDATE tenant_fact_graphs SET status = 'ARCHIVED' "
                    "WHERE tenant_id = $1 AND status = 'ACTIVE'",
                    tenant_id,
                )
                next_ver = await conn.fetchval(
                    "SELECT COALESCE(MAX(version_number), 0) + 1 "
                    "FROM tenant_fact_graphs WHERE tenant_id = $1",
                    tenant_id,
                )
                fg_row = await conn.fetchrow(
                    "INSERT INTO tenant_fact_graphs (tenant_id, version_number, status, canonical_json, "
                    "  compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map, "
                    "  fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct) "
                    "VALUES ($1, $2, 'ACTIVE', $3::jsonb, $4, $5::jsonb, $6::jsonb, $7::jsonb, "
                    "  $8::jsonb, $9::jsonb, $10, $11) "
                    "RETURNING fact_graph_id, version_number, status, entity_price_map, "
                    "  hours_map, fact_map, strict_bargaining_policy, max_discount_pct, created_at",
                    tenant_id,
                    int(next_ver or 1),
                    json.dumps(pending_bundle.canonical_json),
                    pending_bundle.compiled_prompt_prefix,
                    json.dumps(pending_bundle.entity_price_map),
                    json.dumps(pending_bundle.policy_claim_map),
                    json.dumps(pending_bundle.hours_map),
                    json.dumps(pending_bundle.fact_map),
                    json.dumps(pending_bundle.item_lexicon),
                    pending_bundle.bargaining_policy,
                    pending_bundle.max_discount_pct,
                )
                assert fg_row is not None
                fg_result = _row_to_dict(fg_row)

            agent_row = await conn.fetchrow(
                "INSERT INTO tenant_agents (tenant_id, name, role, vertical, persona_name, "
                "  primary_language, supported_languages, voice_config, llm_model, "
                "  system_instructions, objective_schema, trigger_config, tools_enabled, is_active) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9, $10, $11::jsonb, $12::jsonb, $13, $14) "
                "RETURNING agent_id, name, role, vertical, persona_name, primary_language, "
                "  supported_languages, voice_config, llm_model, system_instructions, "
                "  objective_schema, trigger_config, tools_enabled, is_active, created_at, updated_at",
                tenant_id,
                role_title,
                mapped_role,
                vertical,
                employee_name,
                primary_language,
                supported,
                json.dumps(voice_cfg),
                "gemini-3.5-flash",
                default_instr,
                json.dumps({}),
                json.dumps({}),
                tools_list,
                True,
            )
            assert agent_row is not None
            agent = _agent_dict(agent_row)

        return {"agent": agent, "fact_graph": fg_result}

    async def submit_kyc_request(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        entity_type: str,
        legal_business_name: str,
        tax_id: str,
        dlt_entity_id: str | None = None,
    ) -> dict[str, Any]:
        clean_legal = " ".join(legal_business_name.split())[:200]
        clean_tax = tax_id.strip().upper()[:40]
        clean_dlt = dlt_entity_id.strip()[:64] if dlt_entity_id and dlt_entity_id.strip() else None
        clean_entity_type = entity_type.strip().upper()
        if clean_entity_type not in {"INDIVIDUAL", "BUSINESS"}:
            raise ValueError("entity_type must be INDIVIDUAL or BUSINESS.")
        if not clean_legal or not clean_tax:
            raise ValueError("Legal name and PAN/GSTIN are required.")

        pool = await self._get_platform_pool()
        async with pool.acquire() as conn, conn.transaction():
            updated = await conn.fetchrow(
                """
                UPDATE tenants
                SET legal_business_name = $2,
                    dlt_entity_id = COALESCE($3, dlt_entity_id)
                WHERE tenant_id = $1 AND pii_erased_at IS NULL
                RETURNING tenant_id
                """,
                tenant_id,
                clean_legal,
                clean_dlt,
            )
            if updated is None:
                raise LookupError("Business account not found or erased.")
            actor_id = None if user_id == tenant_id else user_id
            submission_id = await conn.fetchval(
                """
                INSERT INTO tenant_kyc_submissions (
                    tenant_id, submitted_by, entity_type, legal_business_name, tax_id, dlt_entity_id
                )
                VALUES ($1, $2, $3, $4, $5, $6)
                RETURNING submission_id
                """,
                tenant_id,
                actor_id,
                clean_entity_type,
                clean_legal,
                clean_tax,
                clean_dlt,
            )
            await conn.execute(
                """
                INSERT INTO audit_logs (
                    tenant_id, actor_user_id, actor_kind, action,
                    target_kind, target_id, reason, metadata
                )
                VALUES ($1, $2, 'USER', 'KYC_SUBMITTED', 'tenant_kyc_submission', $3, $4, $5::jsonb)
                """,
                tenant_id,
                actor_id,
                str(submission_id),
                "Customer submitted KYC & acceptable-use declaration",
                json.dumps(
                    {
                        "kyc_submission_id": str(submission_id),
                        "entity_type": clean_entity_type,
                        "has_dlt_entity_id": clean_dlt is not None,
                        "submitted_at": dt.datetime.now(dt.UTC).isoformat(),
                    }
                ),
            )
        return {
            "submitted": True,
            "submission_id": str(submission_id),
            "legal_business_name": clean_legal,
            "dlt_entity_id": clean_dlt,
        }

    async def aclose(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()
        plat, self._platform_pool = self._platform_pool, None
        if plat is not None:
            await plat.close()
