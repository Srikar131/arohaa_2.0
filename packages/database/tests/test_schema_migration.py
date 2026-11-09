"""P0-B2 acceptance test 1 and the catalog-level rules around it."""

from __future__ import annotations

import asyncpg
import pytest

pytestmark = pytest.mark.stack

EXPECTED_TABLES = {
    # Doc 10's 14
    "tenants",
    "users_rbac",
    "voice_model_registry",
    "tenant_phoneme_lexicons",
    "prosody_finetune_dataset",
    "tenant_fact_graphs",
    "telecom_number_inventory",
    "call_sessions",
    "needs_you_escalations",
    "billing_accounts",
    "ledger_journal_entries",
    "call_cogs_audit",
    "dpdp_consent_audit_ledger",
    "enterprise_mcp_tools",
    # SC-012
    "api_keys",
    "webhook_endpoints",
    "webhook_deliveries",
    "campaigns",
    "campaign_leads",
    "integrations",
    "whatsapp_messages",
    "payments",
    "idempotency_keys",
    "uploads",
    "audit_logs",
    # SC-013
    "data_principal_keys",
    "dpdp_erasure_requests",
    "loopback_verifications",
    "gst_invoices",
    "outbox_events",
    "mcp_tool_invocations",
    # SC-202, SC-210
    "recipient_preferences",
}


async def user_tables(superuser: asyncpg.Connection) -> set[str]:
    rows = await superuser.fetch(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
        """
    )
    return {row["table_name"] for row in rows}


async def test_migration_applied_to_an_empty_database_with_all_32_tables(
    superuser: asyncpg.Connection,
) -> None:
    # The scratch_database fixture applied the migration as arohha_owner to an empty database.
    tables = await user_tables(superuser)
    print(f"\ntables in schema public: {len(tables)}")
    assert len(EXPECTED_TABLES) == 32
    assert tables == EXPECTED_TABLES


async def test_server_is_postgresql_16(superuser: asyncpg.Connection) -> None:
    version = await superuser.fetchval("SHOW server_version")
    print(f"\nserver_version: {version}")
    assert str(version).startswith("16.")


async def test_the_owner_role_owns_every_table(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT c.relname, r.rolname
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_roles AS r ON r.oid = c.relowner
        WHERE n.nspname = 'public' AND c.relkind = 'r'
        """
    )
    not_owned = [row["relname"] for row in rows if row["rolname"] != "arohha_owner"]
    assert not_owned == []


async def test_runtime_roles_have_no_bypass_and_no_superuser(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT rolname, rolsuper, rolbypassrls
        FROM pg_roles
        WHERE rolname IN ('arohha_owner', 'arohha_app', 'arohha_platform')
        """
    )
    assert len(rows) == 3
    for row in rows:
        assert not row["rolsuper"], row["rolname"]
        assert not row["rolbypassrls"], row["rolname"]


async def test_every_table_has_a_comment_naming_a_document(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT c.relname, obj_description(c.oid, 'pg_class') AS comment
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'
        """
    )
    missing = [
        row["relname"]
        for row in rows
        if not row["comment"] or not any(marker in row["comment"] for marker in ("Doc ", "SC-", "FR-"))
    ]
    assert missing == []


async def test_required_query_indexes_exist(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
    definitions = {row["indexname"]: row["indexdef"] for row in rows}
    wanted = {
        "idx_ledger_tenant_created": ("ledger_journal_entries", "tenant_id", "created_at"),
        "idx_escalations_tenant_status": ("needs_you_escalations", "tenant_id", "status"),
        "idx_consent_phone_hash": ("dpdp_consent_audit_ledger", "data_principal_phone_hash"),
        "idx_calls_tenant_status": ("call_sessions", "tenant_id", "call_status"),
        "idx_outbox_pending": ("outbox_events", "next_attempt_at", "PENDING"),
        "idx_webhook_deliveries_endpoint": ("webhook_deliveries", "webhook_endpoint_id"),
    }
    for name, needles in wanted.items():
        assert name in definitions, f"missing index {name}"
        for needle in needles:
            assert needle in definitions[name], f"{name}: {definitions[name]}"
