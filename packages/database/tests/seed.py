"""Builds a complete, valid row for every tenant-owned table, for tests.

All data is synthetic. Building rows from one table of factories lets a test insert a tenant's
whole data set in dependency order and create extra valid rows when it needs them.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import asyncpg

_counter = itertools.count(1)

ZERO_SIGNATURE = "0" * 64
GA_VOICE_MODEL_ID = "vm_test_ga"
CANARY_VOICE_MODEL_ID = "vm_test_canary"
LAB_VOICE_MODEL_ID = "vm_test_lab"


def unique() -> int:
    return next(_counter)


def phone(number: int) -> str:
    return f"+9198{number:08d}"


def hex64(number: int) -> str:
    return f"{number:064x}"


def json_text(value: Any) -> str:
    return json.dumps(value, sort_keys=True)


@dataclass
class World:
    """One tenant's rows, keyed by table name."""

    tenant_id: uuid.UUID
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)

    def pk(self, table: str) -> uuid.UUID:
        key: uuid.UUID = self.rows[table][TABLES[table].primary_key]
        return key


@dataclass(frozen=True)
class TableSpec:
    primary_key: str
    build: Callable[[World, int], dict[str, Any]]


def _tenant(world: World, n: int) -> dict[str, Any]:
    return {
        "tenant_id": world.tenant_id,
        "slug": f"synthetic-clinic-{n}",
        "legal_business_name": f"Synthetic Clinic {n} Private Limited",
        "spoken_brand_name": f"Synthetic Clinic {n}",
        "industry_vertical": "HEALTHCARE_CLINIC",
        "owner_mobile_e164": phone(n * 4 + 1),
        "fallback_human_e164": phone(n * 4 + 2),
    }


def _user(world: World, n: int) -> dict[str, Any]:
    return {
        "user_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "email": f"owner{n}@example.invalid",
        "phone_e164": phone(n * 4 + 3),
        "full_name": f"Synthetic Owner {n}",
        "role": "TENANT_OWNER",
    }


def _lexicon(world: World, n: int) -> dict[str, Any]:
    return {
        "lexicon_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "raw_word_or_phrase": f"Madhapur{n}",
        "ipa_or_phonetic_override": "మాధాపూర్",
    }


def _fact_graph(world: World, n: int) -> dict[str, Any]:
    return {
        "fact_graph_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "version_number": n,
        "status": "DRAFT",
        "canonical_json": json_text({"business_identity": {"legal_name": f"Synthetic {n}"}}),
    }


def _upload(world: World, n: int) -> dict[str, Any]:
    return {
        "upload_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "upload_kind": "BROCHURE_PDF",
        "original_file_name": f"rate-card-{n}.pdf",
        "s3_uri": f"s3://arohha-test-uploads/{n}.pdf",
    }


def _campaign(world: World, n: int) -> dict[str, Any]:
    return {
        "campaign_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "name": f"Reminder campaign {n}",
        "call_category": "SERVICE",
        "trai_route": "A2P_DECLARED_NUMBER",
        "fact_graph_id": world.pk("tenant_fact_graphs"),
    }


def _call(world: World, n: int) -> dict[str, Any]:
    return {
        "call_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "fact_graph_id": world.pk("tenant_fact_graphs"),
        "voice_model_id": GA_VOICE_MODEL_ID,
        "direction": "INBOUND",
        "caller_e164": phone(n * 4 + 4),
        "did_or_trunk_e164": "+914047362900",
        "trai_series_route": "INBOUND_DEDICATED_DID",
        "call_status": "IN_PROGRESS",
    }


def _lead(world: World, n: int) -> dict[str, Any]:
    return {
        "lead_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "campaign_id": world.pk("campaigns"),
        "phone_e164": phone(n * 4 + 5),
    }


def _escalation(world: World, n: int) -> dict[str, Any]:
    return {
        "escalation_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "call_id": world.pk("call_sessions"),
        "caller_phone": phone(n * 4 + 6),
        "caller_language": "te-IN",
        "unverified_question_transcript": "Do you accept cashless insurance?",
        "unverified_question_summary": "Asked about cashless insurance",
        "intent_category": "INSURANCE",
    }


def _prosody(world: World, n: int) -> dict[str, Any]:
    return {
        "sample_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "source_call_id": world.pk("call_sessions"),
        "language_pair": "te-IN/en-IN",
        "issue_category": "PRONUNCIATION",
        "original_ai_text": f"sample text {n}",
        "corrected_prosody_markup": f"<corrected>{n}</corrected>",
    }


def _billing_account(world: World, _n: int) -> dict[str, Any]:
    return {"account_id": uuid.uuid4(), "tenant_id": world.tenant_id}


def _ledger(world: World, _n: int) -> dict[str, Any]:
    return {
        "entry_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "reference_type": "WALLET_TOPUP",
        "reference_id": uuid.uuid4(),
        "debit_account": "PAYMENT_GATEWAY_CLEARING",
        "credit_account": "CUSTOMER_WALLET",
        "amount_paise": 60000,
        "balance_after_paise": 60000,
    }


def _cogs(world: World, _n: int) -> dict[str, Any]:
    return {
        "call_id": world.pk("call_sessions"),
        "tenant_id": world.tenant_id,
        "call_duration_seconds": 48,
        "billed_pulses": 2,
        "retail_revenue_paise": 600,
        "telco_cost_subpaise": 200000,
        "asr_cost_subpaise": 200000,
        "llm_cost_subpaise": 100000,
        "tts_cost_subpaise": 150000,
        "infra_cost_subpaise": 90000,
        "whatsapp_cost_subpaise": 50000,
        "total_cogs_subpaise": 790000,
        "telco_pulses": 2,
        "asr_audio_seconds": 48,
        "asr_speech_seconds": 20,
        "llm_input_tokens_uncached": 1000,
        "llm_input_tokens_cached": 7000,
        "llm_output_tokens": 300,
        "llm_model_id": "gemini-3.5-flash",
        "tts_characters": 640,
        "tts_provider": "SARVAM_BULBUL_V4_FLASH",
        "infra_worker_seconds": 50,
        "whatsapp_templates_sent": 1,
        "rate_card_version": "2026-11",
        "gross_margin_percentage": 73,
    }


def _payment(world: World, n: int) -> dict[str, Any]:
    return {
        "payment_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "provider": "MOCK_PROVIDER_NOT_FOR_PROD",
        "provider_payment_id": f"pay_test_{n}",
        "amount_paise": 60000,
        "purpose": "WALLET_TOPUP",
    }


def _invoice(world: World, n: int) -> dict[str, Any]:
    return {
        "invoice_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "invoice_number": f"ARH-TEST-{n}",
        "period_start": dt.date(2026, 10, 1),
        "period_end": dt.date(2026, 10, 31),
        "place_of_supply": "Telangana",
        "taxable_value_paise": 60000,
        "cgst_paise": 5400,
        "sgst_paise": 5400,
        "total_paise": 70800,
    }


def _principal_key(world: World, n: int) -> dict[str, Any]:
    return {
        "data_principal_key_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "phone_lookup_hash": hex64(n * 8 + 1),
        "wrapped_key": b"wrapped-key-bytes",
        "kms_key_ref": "arn:aws:kms:ap-south-1:000000000000:key/test",
    }


def _consent(world: World, n: int) -> dict[str, Any]:
    return {
        "consent_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "data_principal_phone_hash": hex64(n * 8 + 7),
        "data_principal_phone_encrypted": b"ciphertext",
        "data_principal_key_id": world.pk("data_principal_keys"),
        "call_id": world.pk("call_sessions"),
        "direction": "INBOUND",
        "trai_series_used": "INBOUND_DEDICATED_DID",
        "ai_disclosure_played": True,
        "disclosure_timestamp_ms": 2500,
        "consent_purpose": "APPOINTMENT_BOOKING",
        "chain_seq": 1 if n == 0 else n + 1,
        "prev_signature": ZERO_SIGNATURE if n == 0 else hex64(n * 8 + 2),
        "chain_key_version": 1,
        "consent_artifact_signature": hex64(n * 8 + 3),
        "retention_expires_at": dt.datetime(2027, 11, 8, tzinfo=dt.UTC),
    }


def _erasure(world: World, _n: int) -> dict[str, Any]:
    return {
        "request_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "data_principal_key_id": world.pk("data_principal_keys"),
        "request_source": "DATA_PRINCIPAL",
    }


def _loopback(world: World, n: int) -> dict[str, Any]:
    return {
        "verification_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "owner_e164": phone(n * 4 + 7),
        "ingress_e164": "+914047362900",
    }


def _recipient_preference(world: World, n: int) -> dict[str, Any]:
    return {
        "preference_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "phone_lookup_hash": hex64(n * 8 + 4),
        "promotional_bands_on": ["BAND_10_12", "BAND_12_14"],
        "promotional_opt_out": False,
        "service_opt_out": False,
        "whatsapp_opt_out": False,
        "consent_source": "EXPLICIT_CONSENT_REGISTERED",
        "consent_reference": f"CONSENT-REG-{n}",
        "consent_recorded_at": dt.datetime(2026, 11, 1, tzinfo=dt.UTC),
    }


def _tool(world: World, n: int) -> dict[str, Any]:
    return {
        "tool_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "tool_name": f"check_slots_{n}",
        "description": "Checks appointment slots",
        "endpoint_url": "https://hms.example.invalid/slots",
        "hmac_secret_encrypted": b"encrypted-secret",
        "parameters_schema": json_text({"type": "object"}),
        "response_mapping": json_text({"available_slots": {"path": "$.slots", "fact_type": "TEXT"}}),
    }


def _invocation(world: World, _n: int) -> dict[str, Any]:
    return {
        "invocation_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "call_id": world.pk("call_sessions"),
        "tool_id": world.pk("enterprise_mcp_tools"),
        "outcome": "OK",
        "latency_ms": 210,
        "filler_played": False,
    }


def _api_key(world: World, n: int) -> dict[str, Any]:
    return {
        "key_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "name": f"key {n}",
        "key_prefix": f"arohha_live_{n}",
        "key_hash": hex64(n * 8 + 5),
    }


def _endpoint(world: World, _n: int) -> dict[str, Any]:
    return {
        "webhook_endpoint_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "url": "https://erp.example.invalid/webhooks/arohha",
        "events": ["call.completed"],
        "signing_secret_encrypted": b"encrypted-secret",
    }


INTEGRATION_PROVIDERS = (
    "SHOPIFY",
    "WOOCOMMERCE",
    "ZOHO_CRM",
    "LEADSQUARED",
    "FRESHDESK",
    "PRACTO",
    "HEALTHPLIX",
)


def _integration(world: World, n: int) -> dict[str, Any]:
    return {
        "integration_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "provider": INTEGRATION_PROVIDERS[n % len(INTEGRATION_PROVIDERS)],
    }


def _whatsapp(world: World, n: int) -> dict[str, Any]:
    return {
        "message_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "direction": "OUTBOUND",
        "card_type": "POST_CALL_SUMMARY",
        "peer_e164": phone(n * 4 + 8),
        "provider": "MOCK_PROVIDER_NOT_FOR_PROD",
        "payload": json_text({"summary_line": "Synthetic summary"}),
    }


def _idempotency(world: World, n: int) -> dict[str, Any]:
    return {
        "idempotency_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "operation": "POST /v1/calls",
        "idempotency_key": f"synthetic-key-{n}",
        "request_hash": hex64(n * 8 + 6),
        "expires_at": dt.datetime(2030, 1, 1, tzinfo=dt.UTC),
    }


def _audit(world: World, n: int) -> dict[str, Any]:
    return {
        "log_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "actor_kind": "SERVICE",
        "action": f"TEST_ACTION_{n}",
    }


def _outbox(world: World, _n: int) -> dict[str, Any]:
    return {
        "event_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "event_type": "WEBHOOK_CALL_COMPLETED",
        "payload": json_text({"event": "call.completed"}),
    }


def _delivery(world: World, n: int) -> dict[str, Any]:
    return {
        "delivery_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "webhook_endpoint_id": world.pk("webhook_endpoints"),
        "event_id": world.pk("outbox_events"),
        "attempt": n + 1,
        "signature_timestamp": 1762600000,
    }


# Dependency order: a table's rows may reference only tables earlier in this mapping.
TABLES: dict[str, TableSpec] = {
    "tenants": TableSpec("tenant_id", _tenant),
    "users_rbac": TableSpec("user_id", _user),
    "tenant_phoneme_lexicons": TableSpec("lexicon_id", _lexicon),
    "tenant_fact_graphs": TableSpec("fact_graph_id", _fact_graph),
    "uploads": TableSpec("upload_id", _upload),
    "campaigns": TableSpec("campaign_id", _campaign),
    "call_sessions": TableSpec("call_id", _call),
    "campaign_leads": TableSpec("lead_id", _lead),
    "needs_you_escalations": TableSpec("escalation_id", _escalation),
    "prosody_finetune_dataset": TableSpec("sample_id", _prosody),
    "billing_accounts": TableSpec("account_id", _billing_account),
    "ledger_journal_entries": TableSpec("entry_id", _ledger),
    "call_cogs_audit": TableSpec("call_id", _cogs),
    "payments": TableSpec("payment_id", _payment),
    "gst_invoices": TableSpec("invoice_id", _invoice),
    "data_principal_keys": TableSpec("data_principal_key_id", _principal_key),
    "dpdp_consent_audit_ledger": TableSpec("consent_id", _consent),
    "dpdp_erasure_requests": TableSpec("request_id", _erasure),
    "loopback_verifications": TableSpec("verification_id", _loopback),
    "recipient_preferences": TableSpec("preference_id", _recipient_preference),
    "enterprise_mcp_tools": TableSpec("tool_id", _tool),
    "mcp_tool_invocations": TableSpec("invocation_id", _invocation),
    "api_keys": TableSpec("key_id", _api_key),
    "webhook_endpoints": TableSpec("webhook_endpoint_id", _endpoint),
    "integrations": TableSpec("integration_id", _integration),
    "whatsapp_messages": TableSpec("message_id", _whatsapp),
    "idempotency_keys": TableSpec("idempotency_id", _idempotency),
    "audit_logs": TableSpec("log_id", _audit),
    "outbox_events": TableSpec("event_id", _outbox),
    "webhook_deliveries": TableSpec("delivery_id", _delivery),
}


def fresh_row(table: str, world: World) -> dict[str, Any]:
    """A new valid row for this tenant that collides with nothing already inserted."""
    row = TABLES[table].build(world, unique())
    if table == "integrations":
        taken = world.rows[table]["provider"]
        row["provider"] = next(provider for provider in INTEGRATION_PROVIDERS if provider != taken)
    return row


async def insert_row(conn: asyncpg.Connection, table: str, values: dict[str, Any]) -> None:
    columns = ", ".join(values)
    placeholders = ", ".join(f"${index}" for index in range(1, len(values) + 1))
    await conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",  # noqa: S608 - fixed table and column names
        *values.values(),
    )


async def ensure_global_rows(superuser: asyncpg.Connection) -> None:
    """Voice models every test tenant relies on: GA (the default), canary, and an internal one."""
    for model_id, stage in (
        (GA_VOICE_MODEL_ID, "PRODUCTION_GA"),
        (CANARY_VOICE_MODEL_ID, "CANARY_15"),
        (LAB_VOICE_MODEL_ID, "INTERNAL_LAB"),
    ):
        measured = stage != "INTERNAL_LAB"
        await superuser.execute(
            """
            INSERT INTO voice_model_registry (
                model_id, display_name, base_provider, supported_languages, sample_utterance,
                release_stage, mos_overall, mos_code_switch, mos_8khz_cellular, p50_ttfb_ms,
                caller_repeat_ask_rate_pct, caller_hangup_under_5s_pct, promoted_at
            )
            VALUES ($1, $2, 'SARVAM_BULBUL_API', ARRAY['te-IN'], 'sample', $3, $4, $4, $4, $5, $6, $6, $7)
            ON CONFLICT (model_id) DO NOTHING
            """,
            model_id,
            f"Model {model_id}",
            stage,
            4.8 if measured else None,
            120 if measured else None,
            1.5 if measured else None,
            dt.datetime.now(tz=dt.UTC) if stage == "PRODUCTION_GA" else None,
        )


async def build_world(superuser: asyncpg.Connection) -> World:
    """Inserts one tenant and one row in every tenant-owned table."""
    await ensure_global_rows(superuser)
    world = World(tenant_id=uuid.uuid4())
    # Consent rows need chain sequence 1, the rest of the factories vary by n.
    number = unique()
    for table, spec in TABLES.items():
        row = spec.build(world, 0 if table == "dpdp_consent_audit_ledger" else number)
        await insert_row(superuser, table, row)
        world.rows[table] = row
    return world
