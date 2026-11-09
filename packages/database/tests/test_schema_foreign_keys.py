"""P0-B2 acceptance test 8 and the foreign-key corrections (SC-020, SC-082, SC-105)."""

from __future__ import annotations

import asyncpg
import pytest
from seed import World, build_world, fresh_row, insert_row

pytestmark = pytest.mark.stack

CASCADE = "c"
RESTRICT = "r"
NO_ACTION = "a"


@pytest.fixture(scope="module")
async def worlds(superuser: asyncpg.Connection) -> tuple[World, World]:
    return await build_world(superuser), await build_world(superuser)


async def foreign_keys(superuser: asyncpg.Connection) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await superuser.fetch(
        """
        SELECT c.conname, c.confdeltype::text AS confdeltype, c.confupdtype::text AS confupdtype,
               src.relname AS source_table, dst.relname AS target_table,
               (SELECT array_agg(a.attname ORDER BY k.ord)
                FROM unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord)
                JOIN pg_attribute AS a ON a.attrelid = c.conrelid AND a.attnum = k.attnum) AS columns
        FROM pg_constraint AS c
        JOIN pg_class AS src ON src.oid = c.conrelid
        JOIN pg_class AS dst ON dst.oid = c.confrelid
        JOIN pg_namespace AS n ON n.oid = src.relnamespace
        WHERE c.contype = 'f' AND n.nspname = 'public'
        ORDER BY src.relname, c.conname
        """
    )
    return rows


async def test_no_foreign_key_to_tenants_cascades(superuser: asyncpg.Connection) -> None:
    keys = [key for key in await foreign_keys(superuser) if key["target_table"] == "tenants"]
    assert len(keys) >= 29
    cascading = [f"{key['source_table']}.{key['conname']}" for key in keys if key["confdeltype"] == CASCADE]
    print(f"\nforeign keys to tenants: {len(keys)}, cascading: {len(cascading)}")
    assert cascading == []
    not_restrict = [
        f"{key['source_table']}.{key['conname']}" for key in keys if key["confdeltype"] != RESTRICT
    ]
    assert not_restrict == []


async def test_nothing_in_the_schema_cascades(superuser: asyncpg.Connection) -> None:
    keys = await foreign_keys(superuser)
    assert [key["conname"] for key in keys if key["confdeltype"] == CASCADE] == []


async def test_required_foreign_keys_exist(superuser: asyncpg.Connection) -> None:
    keys = await foreign_keys(superuser)

    def has(source: str, target: str, column: str) -> bool:
        return any(
            key["source_table"] == source and key["target_table"] == target and column in key["columns"]
            for key in keys
        )

    assert has("dpdp_consent_audit_ledger", "call_sessions", "call_id"), "SC-082"
    assert has("prosody_finetune_dataset", "call_sessions", "source_call_id"), "SC-105"
    assert has("tenants", "voice_model_registry", "active_voice_model_id"), "SC-019"
    assert has("call_sessions", "voice_model_registry", "voice_model_id"), "Doc 10"


async def test_a_call_cannot_point_at_another_tenants_fact_graph(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, world_b = worlds
    row = fresh_row("call_sessions", world_a)
    row["fact_graph_id"] = world_b.pk("tenant_fact_graphs")
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await insert_row(superuser, "call_sessions", row)


async def test_an_escalation_cannot_point_at_another_tenants_call(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, world_b = worlds
    row = fresh_row("needs_you_escalations", world_a)
    row["call_id"] = world_b.pk("call_sessions")
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await insert_row(superuser, "needs_you_escalations", row)


async def test_caller_number_may_be_null_for_a_withheld_caller(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, _ = worlds
    row = fresh_row("call_sessions", world_a)
    row["caller_e164"] = None
    await insert_row(superuser, "call_sessions", row)


async def test_outbound_call_needs_a_declaration_unless_blocked(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, _ = worlds
    row = fresh_row("call_sessions", world_a)
    row["direction"] = "OUTBOUND"
    row["trai_series_route"] = "1601"
    row["call_status"] = "QUEUED_COMPLIANCE_VERIFIED"
    row["a2p_declaration_ref"] = None
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "call_sessions", row)

    row = fresh_row("call_sessions", world_a)
    row["direction"] = "OUTBOUND"
    row["trai_series_route"] = "1601"
    row["call_status"] = "BLOCKED_BY_COMPLIANCE"
    await insert_row(superuser, "call_sessions", row)

    row = fresh_row("call_sessions", world_a)
    row["direction"] = "OUTBOUND"
    row["trai_series_route"] = "A2P_DECLARED_NUMBER"
    row["call_status"] = "QUEUED_COMPLIANCE_VERIFIED"
    row["a2p_declaration_ref"] = "DLT-A2P-TEST-1"
    await insert_row(superuser, "call_sessions", row)


async def test_new_call_statuses_from_sc_086_are_allowed(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, _ = worlds
    for status in (
        "QUEUED_COMPLIANCE_VERIFIED",
        "BLOCKED_BY_COMPLIANCE",
        "REJECTED_INSUFFICIENT_FUNDS",
        "NO_ANSWER",
    ):
        row = fresh_row("call_sessions", world_a)
        row["direction"] = "INBOUND"
        row["call_status"] = status
        await insert_row(superuser, "call_sessions", row)


async def test_erased_call_must_have_its_personal_data_cleared(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, _ = worlds
    row = fresh_row("call_sessions", world_a)
    await insert_row(superuser, "call_sessions", row)
    with pytest.raises(asyncpg.CheckViolationError):
        await superuser.execute(
            "UPDATE call_sessions SET pii_erased_at = NOW() WHERE call_id = $1", row["call_id"]
        )
    await superuser.execute(
        """
        UPDATE call_sessions
        SET caller_e164 = NULL, sip_diversion_e164 = NULL, recording_s3_uri = NULL,
            transcript_redacted = '[]', structured_extraction = '{}', dynamic_session_facts = '{}',
            pii_erased_at = NOW()
        WHERE call_id = $1
        """,
        row["call_id"],
    )


async def test_outbound_webhook_url_must_be_https(
    superuser: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    world_a, _ = worlds
    row = fresh_row("webhook_endpoints", world_a)
    row["url"] = "http://erp.example.invalid/hook"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "webhook_endpoints", row)
    tool = fresh_row("enterprise_mcp_tools", world_a)
    tool["endpoint_url"] = "http://hms.example.invalid/slots"
    with pytest.raises(asyncpg.CheckViolationError):
        await insert_row(superuser, "enterprise_mcp_tools", tool)


async def test_platform_role_has_no_delete_grant_except_idempotency_cleanup(
    superuser: asyncpg.Connection,
) -> None:
    rows = await superuser.fetch(
        """
        SELECT table_name
        FROM information_schema.table_privileges
        WHERE grantee = 'arohha_platform' AND privilege_type = 'DELETE' AND table_schema = 'public'
        """
    )
    assert {row["table_name"] for row in rows} == {"idempotency_keys"}


async def test_app_role_has_no_delete_grant_except_lexicon(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT table_name
        FROM information_schema.table_privileges
        WHERE grantee = 'arohha_app' AND privilege_type = 'DELETE' AND table_schema = 'public'
        """
    )
    assert {row["table_name"] for row in rows} == {"tenant_phoneme_lexicons"}


async def test_money_columns_on_call_sessions_are_not_writable_by_the_app(
    superuser: asyncpg.Connection,
) -> None:
    rows = await superuser.fetch(
        """
        SELECT column_name
        FROM information_schema.column_privileges
        WHERE table_schema = 'public' AND table_name = 'call_sessions'
          AND grantee = 'arohha_app' AND privilege_type = 'UPDATE'
        """
    )
    writable = {row["column_name"] for row in rows}
    for column in ("billed_pulses", "charged_amount_paise", "settled_at", "settled_by", "billing_flag"):
        assert column not in writable, column
