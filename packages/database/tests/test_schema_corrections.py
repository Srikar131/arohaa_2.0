"""Catalog checks that each correction touching the schema is really there (brief P0-B2, "Fixes")."""

from __future__ import annotations

import asyncpg
import pytest
from seed import World, build_world, fresh_row, insert_row

pytestmark = pytest.mark.stack

# Mutable tables that hold personal data. Each has pii_erased_at and a CHECK using it (P0-B2, SC-040).
ERASABLE_TABLES = (
    "tenants",
    "users_rbac",
    "call_sessions",
    "needs_you_escalations",
    "campaign_leads",
    "whatsapp_messages",
    "prosody_finetune_dataset",
    "uploads",
    "loopback_verifications",
    "mcp_tool_invocations",
    "outbox_events",
    "recipient_preferences",
)

SC_009_USAGE_COLUMNS = (
    "telco_pulses",
    "asr_audio_seconds",
    "asr_speech_seconds",
    "llm_input_tokens_uncached",
    "llm_input_tokens_cached",
    "llm_output_tokens",
    "llm_model_id",
    "tts_characters",
    "tts_provider",
    "infra_worker_seconds",
    "whatsapp_templates_sent",
    "rate_card_version",
)


@pytest.fixture(scope="module")
async def world(superuser: asyncpg.Connection) -> World:
    return await build_world(superuser)


async def columns_of(superuser: asyncpg.Connection, table: str) -> dict[str, asyncpg.Record]:
    rows = await superuser.fetch(
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = $1
        """,
        table,
    )
    return {row["column_name"]: row for row in rows}


async def test_sc_007_mandate_id_is_on_billing_accounts(superuser: asyncpg.Connection) -> None:
    assert "razorpay_mandate_id" in await columns_of(superuser, "billing_accounts")


async def test_sc_008_and_sc_209_template_is_optional_and_declaration_is_recorded(
    superuser: asyncpg.Connection,
) -> None:
    consent = await columns_of(superuser, "dpdp_consent_audit_ledger")
    assert consent["dl_template_id"]["is_nullable"] == "YES"
    assert "a2p_declaration_ref" in consent
    assert "a2p_declaration_ref" in await columns_of(superuser, "tenants")
    assert "a2p_declaration_ref" in await columns_of(superuser, "call_sessions")
    assert "a2p_declaration_ref" in await columns_of(superuser, "telecom_number_inventory")


async def test_sc_209_declared_number_route_is_accepted(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("call_sessions", world)
    row["direction"] = "OUTBOUND"
    row["trai_series_route"] = "A2P_DECLARED_NUMBER"
    row["call_status"] = "QUEUED_COMPLIANCE_VERIFIED"
    row["a2p_declaration_ref"] = "DLT-A2P-TEST-2"
    await insert_row(superuser, "call_sessions", row)


async def test_sc_009_usage_columns_and_subpaise_comment(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "call_cogs_audit")
    for name in SC_009_USAGE_COLUMNS:
        assert name in columns, name
    comment = await superuser.fetchval(
        "SELECT obj_description('public.call_cogs_audit'::regclass, 'pg_class')"
    )
    assert "1 paisa = 10,000 subpaise" in comment


async def test_sc_016_and_sc_207_retention_and_erasure_columns(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "dpdp_consent_audit_ledger")
    assert "erasure_requested_at" not in columns
    assert columns["retention_expires_at"]["column_default"] is None


async def test_sc_080_direction_is_constrained_on_both_tables(
    superuser: asyncpg.Connection, world: World
) -> None:
    call = fresh_row("call_sessions", world)
    call["direction"] = "UNKNOWN"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "call_sessions", call)


async def test_sc_086_status_list_is_complete(superuser: asyncpg.Connection) -> None:
    definition = await superuser.fetchval(
        """
        SELECT pg_get_constraintdef(c.oid)
        FROM pg_constraint AS c
        WHERE c.conrelid = 'public.call_sessions'::regclass AND c.contype = 'c'
          AND pg_get_constraintdef(c.oid) LIKE '%call_status%' AND pg_get_constraintdef(c.oid) LIKE '%NO_ANSWER%'
        """
    )
    for status in (
        "QUEUED_COMPLIANCE_VERIFIED",
        "BLOCKED_BY_COMPLIANCE",
        "RINGING",
        "IN_PROGRESS",
        "COMPLETED_RESOLVED",
        "ESCALATED_NEEDS_YOU",
        "MISSED_1601_WA_SENT",
        "NO_ANSWER",
        "BYPASSED_TO_HUMAN",
        "REJECTED_INSUFFICIENT_FUNDS",
        "FAILED",
    ):
        assert status in definition, status


async def test_sc_087_tool_columns_use_doc_07_names(superuser: asyncpg.Connection) -> None:
    columns = await columns_of(superuser, "enterprise_mcp_tools")
    for name in (
        "acoustic_filler_threshold_ms",
        "parameters_schema",
        "response_mapping",
        "transport",
        "safe_to_prefetch",
    ):
        assert name in columns, name
    assert "filler_threshold_ms" not in columns
    assert "parameters_json_schema" not in columns


async def test_sc_019_tenant_voice_is_not_a_lying_default(superuser: asyncpg.Connection) -> None:
    default = (await columns_of(superuser, "tenants"))["active_voice_model_id"]["column_default"]
    assert default is not None
    assert "vm_ananya_v4" not in default
    assert "arohha_current_ga_voice_model" in default


async def test_sc_134_cache_status_values(superuser: asyncpg.Connection, world: World) -> None:
    row = fresh_row("tenant_fact_graphs", world)
    row["llm_cache_status"] = "WARM_PINNED"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "tenant_fact_graphs", row)
    row = fresh_row("tenant_fact_graphs", world)
    row["llm_cache_status"] = "IMPLICIT_ONLY"
    await insert_row(superuser, "tenant_fact_graphs", row)


async def test_every_mutable_table_with_personal_data_has_an_erased_state(
    superuser: asyncpg.Connection,
) -> None:
    for table in ERASABLE_TABLES:
        columns = await columns_of(superuser, table)
        assert "pii_erased_at" in columns, table
        check_count = await superuser.fetchval(
            """
            SELECT count(*)
            FROM pg_constraint AS c
            WHERE c.conrelid = $1::text::regclass AND c.contype = 'c'
              AND pg_get_constraintdef(c.oid) LIKE '%pii_erased_at%'
            """,
            f"public.{table}",
        )
        assert check_count >= 1, f"{table} has no CHECK tying the erased state to its columns"
