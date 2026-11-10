"""Column grants proven with real statements on real PostgreSQL (brief P0-B2-F1).

The P0-B5 proofs found that arohha_app could update tenant_id on tenant_phoneme_lexicons, which
no other tenant-owned table allows, and that no role could write the erased state of
mcp_tool_invocations (ADR-007).

Every statement here runs as the real login role and the result is read back from a separate
session. A catalog row shows only that a grant exists, and an update that row-level security
filters out does not fail: it reports UPDATE 0.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
from seed import World, build_world, fresh_row, insert_row, json_text

pytestmark = pytest.mark.stack

INSUFFICIENT_PRIVILEGE = "42501"

LEXICONS = "tenant_phoneme_lexicons"
INVOCATIONS = "mcp_tool_invocations"

# What a tenant manages on its own pronunciation rows, with a value each seeded row does not hold.
LEXICON_TENANT_EDITS: dict[str, object] = {
    "raw_word_or_phrase": "Gachibowli",
    "language_code": "hi-IN",
    "ipa_or_phonetic_override": "गचीबावली",
    "is_active": False,
}
# The row's identity and its owner. A new column has to be placed in one of these two groups.
LEXICON_PROTECTED = ("lexicon_id", "tenant_id", "created_at")

# What ck_invocations_erased_state needs written, and all the erasure workflow may touch.
INVOCATION_ERASED_STATE = ("request_redacted", "response_mapped", "pii_erased_at")
ERASED_AT = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
async def worlds(superuser: asyncpg.Connection) -> tuple[World, World]:
    return await build_world(superuser), await build_world(superuser)


@contextlib.asynccontextmanager
async def tenant_transaction(connection: asyncpg.Connection, tenant_id: object) -> AsyncIterator[None]:
    """One transaction with the tenant set, the way a request runs. Commits unless the body raises."""
    async with connection.transaction():
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        yield


async def table_columns(superuser: asyncpg.Connection, table: str) -> set[str]:
    rows = await superuser.fetch(
        """
        SELECT attname
        FROM pg_attribute
        WHERE attrelid = $1::text::regclass AND attnum > 0 AND NOT attisdropped
        """,
        f"public.{table}",
    )
    return {row["attname"] for row in rows}


async def columns_writable_by(superuser: asyncpg.Connection, role: str, table: str) -> set[str]:
    """Columns this role may update, whether the right comes from a table grant or a column grant."""
    rows = await superuser.fetch(
        """
        SELECT attname
        FROM pg_attribute
        WHERE attrelid = $1::text::regclass AND attnum > 0 AND NOT attisdropped
          AND has_column_privilege($2::name, attrelid, attnum, 'UPDATE')
        """,
        f"public.{table}",
        role,
    )
    return {row["attname"] for row in rows}


async def read_row(superuser: asyncpg.Connection, table: str, key_column: str, key: object) -> dict[str, Any]:
    """The whole row as a separate session sees it."""
    row = await superuser.fetchrow(
        f"SELECT * FROM {table} WHERE {key_column} = $1",  # noqa: S608 - fixed table and column names
        key,
    )
    assert row is not None, f"{table} row {key} is missing"
    return dict(row)


def assert_refused_by_the_grant(error: asyncpg.PostgresError, table: str) -> None:
    """Row-level security reports SQLSTATE 42501 as well, so only the message shows which layer refused."""
    assert error.sqlstate == INSUFFICIENT_PRIVILEGE
    assert f"permission denied for table {table}" in str(error)


async def seeded_lexicon(superuser: asyncpg.Connection, world: World) -> dict[str, Any]:
    row = fresh_row(LEXICONS, world)
    await insert_row(superuser, LEXICONS, row)
    return row


async def seeded_invocation(superuser: asyncpg.Connection, world: World) -> dict[str, Any]:
    """An invocation still holding the content erasure has to remove."""
    row = fresh_row(INVOCATIONS, world)
    row["request_redacted"] = json_text({"preferred_date": "[DATE]"})
    row["response_mapped"] = json_text({"available_slots": ["10:00", "11:30"]})
    await insert_row(superuser, INVOCATIONS, row)
    return row


def invocation_changes_outside_the_erased_state(other_tenant: World) -> dict[str, object]:
    """A real change for every invocation column that is not part of the erased state."""
    return {
        "invocation_id": uuid.uuid4(),
        "tenant_id": other_tenant.tenant_id,
        "call_id": other_tenant.pk("call_sessions"),
        "tool_id": other_tenant.pk("enterprise_mcp_tools"),
        "outcome": "TIMEOUT",
        "latency_ms": 1500,
        "filler_played": True,
        "http_status": 504,
        "created_at": dt.datetime(2026, 1, 1, tzinfo=dt.UTC),
    }


async def test_app_update_rights_on_lexicons_are_the_columns_a_tenant_edits(
    superuser: asyncpg.Connection,
) -> None:
    writable = await columns_writable_by(superuser, "arohha_app", LEXICONS)
    print(f"\narohha_app may update on {LEXICONS}: {sorted(writable)}")
    assert writable == set(LEXICON_TENANT_EDITS)
    assert await table_columns(superuser, LEXICONS) == writable | set(LEXICON_PROTECTED)


@pytest.mark.parametrize("column", LEXICON_PROTECTED)
async def test_app_cannot_update_a_lexicon_column_a_tenant_does_not_edit(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    column: str,
) -> None:
    """Rewrites the value the row already holds: row-level security would allow it, so only the grant refuses."""
    world, _ = worlds
    row = await seeded_lexicon(superuser, world)
    before = await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"])

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
        async with tenant_transaction(app_connection, world.tenant_id):
            await app_connection.execute(
                f"UPDATE tenant_phoneme_lexicons SET {column} = {column} WHERE lexicon_id = $1",  # noqa: S608 - fixed column names
                row["lexicon_id"],
            )

    print(f"\n{column}: {refused.value.sqlstate} {refused.value}")
    assert_refused_by_the_grant(refused.value, LEXICONS)
    assert await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"]) == before


async def test_app_cannot_move_a_lexicon_row_to_another_tenant(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, other_tenant = worlds
    row = await seeded_lexicon(superuser, world)
    before = await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"])

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
        async with tenant_transaction(app_connection, world.tenant_id):
            await app_connection.execute(
                "UPDATE tenant_phoneme_lexicons SET tenant_id = $1 WHERE lexicon_id = $2",
                other_tenant.tenant_id,
                row["lexicon_id"],
            )

    print(f"\nmove to another tenant: {refused.value.sqlstate} {refused.value}")
    assert_refused_by_the_grant(refused.value, LEXICONS)
    assert await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"]) == before


@pytest.mark.parametrize(
    ("column", "new_value"), list(LEXICON_TENANT_EDITS.items()), ids=list(LEXICON_TENANT_EDITS)
)
async def test_app_can_still_edit_a_lexicon_column_a_tenant_manages(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    column: str,
    new_value: object,
) -> None:
    world, _ = worlds
    row = await seeded_lexicon(superuser, world)
    before = await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"])
    assert before[column] != new_value

    async with tenant_transaction(app_connection, world.tenant_id):
        status = await app_connection.execute(
            f"UPDATE tenant_phoneme_lexicons SET {column} = $1 WHERE lexicon_id = $2",  # noqa: S608 - fixed column names
            new_value,
            row["lexicon_id"],
        )

    assert status == "UPDATE 1"
    after = await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"])
    assert after == {**before, column: new_value}


async def test_app_can_still_add_and_remove_its_own_lexicon_rows(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    row = fresh_row(LEXICONS, world)

    async with tenant_transaction(app_connection, world.tenant_id):
        await insert_row(app_connection, LEXICONS, row)
    stored = await read_row(superuser, LEXICONS, "lexicon_id", row["lexicon_id"])
    assert stored["tenant_id"] == world.tenant_id

    async with tenant_transaction(app_connection, world.tenant_id):
        status = await app_connection.execute(
            "DELETE FROM tenant_phoneme_lexicons WHERE lexicon_id = $1", row["lexicon_id"]
        )
    assert status == "DELETE 1"
    remaining = await superuser.fetchval(
        "SELECT count(*) FROM tenant_phoneme_lexicons WHERE lexicon_id = $1", row["lexicon_id"]
    )
    assert remaining == 0


async def test_the_runtime_role_cannot_update_the_tenant_column_on_any_table(
    superuser: asyncpg.Connection,
) -> None:
    """The rule the lexicon grant broke, checked on every tenant-owned table from the catalog."""
    rows = await superuser.fetch(
        """
        SELECT c.relname, has_column_privilege('arohha_app'::name, c.oid, a.attnum, 'UPDATE') AS app_may_update
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid
        WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attname = 'tenant_id' AND NOT a.attisdropped
        ORDER BY c.relname
        """
    )
    offenders = [row["relname"] for row in rows if row["app_may_update"]]
    print(f"\ntables with tenant_id: {len(rows)}, where arohha_app may update it: {offenders}")
    assert len(rows) == 30
    assert offenders == []


async def test_platform_update_rights_on_invocations_are_the_erased_state_only(
    superuser: asyncpg.Connection,
) -> None:
    writable = await columns_writable_by(superuser, "arohha_platform", INVOCATIONS)
    print(f"\narohha_platform may update on {INVOCATIONS}: {sorted(writable)}")
    assert writable == set(INVOCATION_ERASED_STATE)


async def test_platform_writes_the_erased_state_through_row_level_security(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """A real erasure on two tenants' rows, with row-level security on and no tenant set."""
    enforcement = await superuser.fetchrow(
        """
        SELECT c.relrowsecurity, c.relforcerowsecurity, r.rolsuper, r.rolbypassrls
        FROM pg_class AS c
        CROSS JOIN pg_roles AS r
        WHERE c.oid = $1::text::regclass AND r.rolname = 'arohha_platform'
        """,
        f"public.{INVOCATIONS}",
    )
    assert enforcement is not None
    assert enforcement["relrowsecurity"]
    assert enforcement["relforcerowsecurity"]
    assert not enforcement["rolsuper"]
    assert not enforcement["rolbypassrls"]
    assert await platform_connection.fetchval("SELECT current_user") == "arohha_platform"

    erase = """
        UPDATE mcp_tool_invocations
        SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $1
        WHERE invocation_id = $2
    """
    for world in worlds:
        row = await seeded_invocation(superuser, world)
        before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])
        assert before["request_redacted"] is not None
        assert before["response_mapped"] is not None
        assert before["pii_erased_at"] is None

        status = await platform_connection.execute(erase, ERASED_AT, row["invocation_id"])
        print(f"\nerasure as arohha_platform, tenant {world.tenant_id}: {status}")
        assert status == "UPDATE 1"

        erased = {**before, "request_redacted": None, "response_mapped": None, "pii_erased_at": ERASED_AT}
        assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == erased

        # ADR-007 section 10: a crashed erasure is retried, so running it again has to succeed.
        assert await platform_connection.execute(erase, ERASED_AT, row["invocation_id"]) == "UPDATE 1"
        assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == erased


async def test_the_erased_state_check_still_binds_the_platform(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    row = await seeded_invocation(superuser, world)

    # Marking a row erased while it still holds content is refused.
    with pytest.raises(asyncpg.CheckViolationError) as content_kept:
        await platform_connection.execute(
            "UPDATE mcp_tool_invocations SET pii_erased_at = $1 WHERE invocation_id = $2",
            ERASED_AT,
            row["invocation_id"],
        )
    assert content_kept.value.constraint_name == "ck_invocations_erased_state"

    status = await platform_connection.execute(
        """
        UPDATE mcp_tool_invocations
        SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $1
        WHERE invocation_id = $2
        """,
        ERASED_AT,
        row["invocation_id"],
    )
    assert status == "UPDATE 1"

    # Content cannot be written back onto an erased row.
    with pytest.raises(asyncpg.CheckViolationError) as refilled:
        await platform_connection.execute(
            "UPDATE mcp_tool_invocations SET request_redacted = $1 WHERE invocation_id = $2",
            json_text({"preferred_date": "[DATE]"}),
            row["invocation_id"],
        )
    assert refilled.value.constraint_name == "ck_invocations_erased_state"


async def test_platform_cannot_change_any_other_column_on_an_invocation(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, other_tenant = worlds
    row = await seeded_invocation(superuser, world)
    before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    changes = invocation_changes_outside_the_erased_state(other_tenant)
    # A new column fails here until someone decides which group it belongs to.
    assert set(changes) == await table_columns(superuser, INVOCATIONS) - set(INVOCATION_ERASED_STATE)

    for column, new_value in changes.items():
        assert before[column] != new_value, column
        with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
            await platform_connection.execute(
                f"UPDATE mcp_tool_invocations SET {column} = $1 WHERE invocation_id = $2",  # noqa: S608 - fixed column names
                new_value,
                row["invocation_id"],
            )
        assert_refused_by_the_grant(refused.value, INVOCATIONS)
    print(f"\ncolumns refused for arohha_platform: {len(changes)}: {sorted(changes)}")

    # One forbidden column refuses the whole statement, including its erased-state assignments.
    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused_together:
        await platform_connection.execute(
            """
            UPDATE mcp_tool_invocations
            SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $1, latency_ms = 0
            WHERE invocation_id = $2
            """,
            ERASED_AT,
            row["invocation_id"],
        )
    assert_refused_by_the_grant(refused_together.value, INVOCATIONS)

    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == before


async def test_platform_gained_no_other_rights_on_invocations(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    row = await seeded_invocation(superuser, world)
    before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused_delete:
        await platform_connection.execute(
            "DELETE FROM mcp_tool_invocations WHERE invocation_id = $1", row["invocation_id"]
        )
    assert_refused_by_the_grant(refused_delete.value, INVOCATIONS)

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused_insert:
        await insert_row(platform_connection, INVOCATIONS, fresh_row(INVOCATIONS, world))
    assert_refused_by_the_grant(refused_insert.value, INVOCATIONS)

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused_truncate:
        await platform_connection.execute("TRUNCATE mcp_tool_invocations")
    assert_refused_by_the_grant(refused_truncate.value, INVOCATIONS)

    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == before


async def test_app_gained_no_update_rights_on_invocations(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, other_tenant = worlds
    assert await columns_writable_by(superuser, "arohha_app", INVOCATIONS) == set()

    row = await seeded_invocation(superuser, world)
    before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    changes: dict[str, object] = {
        **invocation_changes_outside_the_erased_state(other_tenant),
        "request_redacted": None,
        "response_mapped": None,
        "pii_erased_at": ERASED_AT,
    }
    assert set(changes) == await table_columns(superuser, INVOCATIONS)

    for column, new_value in changes.items():
        with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
            async with tenant_transaction(app_connection, world.tenant_id):
                await app_connection.execute(
                    f"UPDATE mcp_tool_invocations SET {column} = $1 WHERE invocation_id = $2",  # noqa: S608 - fixed column names
                    new_value,
                    row["invocation_id"],
                )
        assert_refused_by_the_grant(refused.value, INVOCATIONS)
    print(f"\ncolumns refused for arohha_app: {len(changes)}: {sorted(changes)}")

    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == before


async def test_the_platform_can_write_every_erased_state_in_the_schema(
    superuser: asyncpg.Connection,
) -> None:
    """The rule the invocation grant broke, checked on every CHECK that uses pii_erased_at."""
    rows = await superuser.fetch(
        """
        SELECT src.relname, a.attname,
               has_column_privilege('arohha_platform'::name, con.conrelid, a.attnum, 'UPDATE') AS platform_may_update
        FROM pg_constraint AS con
        JOIN pg_class AS src ON src.oid = con.conrelid
        JOIN pg_namespace AS n ON n.oid = src.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = con.conrelid AND a.attnum = ANY (con.conkey)
        WHERE con.contype = 'c' AND n.nspname = 'public'
          AND pg_get_constraintdef(con.oid) LIKE '%pii_erased_at%'
        ORDER BY src.relname, a.attname
        """
    )
    tables = {row["relname"] for row in rows}
    blocked = sorted({f"{row['relname']}.{row['attname']}" for row in rows if not row["platform_may_update"]})
    print(f"\ntables with an erased state: {len(tables)}, column checks: {len(rows)}, blocked: {blocked}")
    assert len(tables) == 12
    assert blocked == []


# ---------------------------------------------------------------------------------------------
# RT2-07 (SC-270): arohha_platform may move tool-call content only to its erased state, one way.
# ---------------------------------------------------------------------------------------------

INVOCATION_GUARD_BLOCKED = "AH003"


@pytest.mark.parametrize("column", ["request_redacted", "response_mapped"])
async def test_platform_cannot_replace_tool_call_content_on_a_live_row(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    column: str,
) -> None:
    world, _ = worlds
    row = await seeded_invocation(superuser, world)
    before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    with pytest.raises(asyncpg.PostgresError) as refused:
        await platform_connection.execute(
            f"UPDATE mcp_tool_invocations SET {column} = $1 WHERE invocation_id = $2",  # noqa: S608 - fixed column names
            json_text({"forged_by_platform": True}),
            row["invocation_id"],
        )

    print(f"\n{column}: {refused.value.sqlstate} {refused.value}")
    assert refused.value.sqlstate == INVOCATION_GUARD_BLOCKED
    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == before


async def test_platform_can_still_clear_tool_call_content_and_no_op_updates_pass(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    row = await seeded_invocation(superuser, world)
    before = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    no_change = await platform_connection.execute(
        "UPDATE mcp_tool_invocations SET request_redacted = request_redacted WHERE invocation_id = $1",
        row["invocation_id"],
    )
    assert no_change == "UPDATE 1"
    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == before

    # Erasure may clear the content before stamping the row, as long as it only ever moves to NULL.
    cleared = await platform_connection.execute(
        "UPDATE mcp_tool_invocations SET request_redacted = NULL WHERE invocation_id = $1",
        row["invocation_id"],
    )
    assert cleared == "UPDATE 1"
    stamped = await platform_connection.execute(
        "UPDATE mcp_tool_invocations SET response_mapped = NULL, pii_erased_at = $1 WHERE invocation_id = $2",
        ERASED_AT,
        row["invocation_id"],
    )
    assert stamped == "UPDATE 1"
    stored = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])
    assert stored["request_redacted"] is None
    assert stored["response_mapped"] is None
    assert stored["pii_erased_at"] == ERASED_AT


async def test_erasure_of_tool_call_content_is_one_way_for_every_role(
    superuser: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    row = await seeded_invocation(superuser, world)
    erase = await platform_connection.execute(
        """
        UPDATE mcp_tool_invocations
        SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $1
        WHERE invocation_id = $2
        """,
        ERASED_AT,
        row["invocation_id"],
    )
    assert erase == "UPDATE 1"
    erased = await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"])

    # An erasure can be neither undone nor re-dated, by the worker's role or by the superuser.
    for connection, label in ((platform_connection, "arohha_platform"), (superuser, "superuser")):
        for new_stamp in (None, ERASED_AT + dt.timedelta(days=1)):
            with pytest.raises(asyncpg.PostgresError) as refused:
                await connection.execute(
                    "UPDATE mcp_tool_invocations SET pii_erased_at = $1 WHERE invocation_id = $2",
                    new_stamp,
                    row["invocation_id"],
                )
            print(f"\n{label} setting pii_erased_at to {new_stamp}: {refused.value.sqlstate}")
            assert refused.value.sqlstate == INVOCATION_GUARD_BLOCKED

    assert await read_row(superuser, INVOCATIONS, "invocation_id", row["invocation_id"]) == erased


# ---------------------------------------------------------------------------------------------
# RT2-08 and RT2-09 (SC-270): what arohha_app may insert, proven with real statements.
# Column grants name what is allowed, so anything else is refused without any trigger.
# ---------------------------------------------------------------------------------------------

CALLS = "call_sessions"
ERASURES = "dpdp_erasure_requests"

CALL_INSERT_ALLOWED = {
    "call_id",
    "tenant_id",
    "fact_graph_id",
    "voice_model_id",
    "campaign_id",
    "direction",
    "caller_e164",
    "did_or_trunk_e164",
    "sip_diversion_e164",
    "trai_series_route",
    "a2p_declaration_ref",
    "call_status",
    "duration_seconds",
    "reserved_pulses",
    "last_billing_sync_at",
    "detected_languages",
    "p50_turn_latency_ms",
    "p95_turn_latency_ms",
    "barge_in_count",
    "zero_guess_intercepts",
    "live_mos_estimate",
    "structured_extraction",
    "transcript_redacted",
    "recording_s3_uri",
    "whatsapp_summary_sent",
    "dynamic_session_facts",
    "dynamic_fact_types",
    "call_objective",
    "structured_output_schema",
    "missed_call_whatsapp_bridge",
    "webhook_url",
    "from_channel_type",
    "language_preference",
    "regional_hint",
    "scheduled_at",
    "ended_at",
}
# Settlement money, written only by the settler (SC-270), the price a call settles at (SC-285),
# the database's own clock (SC-266), and the erased state, which only the erasure workflow writes.
CALL_INSERT_FORBIDDEN: dict[str, object] = {
    "pulse_cost_paise": 300,
    "billed_pulses": 2,
    "charged_amount_paise": 600,
    "settled_at": ERASED_AT,
    "settled_by": "WORKER",
    "billing_flag": "UNBILLED_NO_EVIDENCE",
    "carrier_answered_seconds": 48,
    "started_at": ERASED_AT,
    "pii_erased_at": ERASED_AT,
}

ERASURE_INSERT_ALLOWED = {
    "request_id",
    "tenant_id",
    "data_principal_key_id",
    "request_source",
    "requested_at",
}
ERASURE_INSERT_FORBIDDEN: dict[str, object] = {
    "status": "VERIFIED",
    "restricted_at": ERASED_AT,
    "destroy_at": ERASED_AT,
    "destroyed_at": ERASED_AT,
    "verified_at": ERASED_AT,
    "legal_hold_citation": "Synthetic citation",
    "handled_by": uuid.uuid4(),
    "rejection_reason": "Synthetic reason",
}


async def columns_insertable_by(superuser: asyncpg.Connection, role: str, table: str) -> set[str]:
    """Columns this role may insert, whether the right comes from a table grant or a column grant."""
    rows = await superuser.fetch(
        """
        SELECT attname
        FROM pg_attribute
        WHERE attrelid = $1::text::regclass AND attnum > 0 AND NOT attisdropped
          AND has_column_privilege($2::name, attrelid, attnum, 'INSERT')
        """,
        f"public.{table}",
        role,
    )
    return {row["attname"] for row in rows}


async def test_app_insert_rights_on_call_sessions_are_exactly_the_decided_columns(
    superuser: asyncpg.Connection,
) -> None:
    insertable = await columns_insertable_by(superuser, "arohha_app", CALLS)
    print(
        f"\narohha_app may insert on {CALLS}: {len(insertable)} columns; refused: {sorted(CALL_INSERT_FORBIDDEN)}"
    )
    assert insertable == CALL_INSERT_ALLOWED
    # A new column fails here until someone decides which group it belongs to.
    assert await table_columns(superuser, CALLS) == CALL_INSERT_ALLOWED | set(CALL_INSERT_FORBIDDEN)
    assert await columns_insertable_by(superuser, "arohha_platform", CALLS) == set()


@pytest.mark.parametrize("column", sorted(CALL_INSERT_FORBIDDEN))
async def test_app_cannot_insert_a_call_row_with_a_forbidden_column(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    column: str,
) -> None:
    world, _ = worlds
    row = fresh_row(CALLS, world)
    row[column] = CALL_INSERT_FORBIDDEN[column]

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
        async with tenant_transaction(app_connection, world.tenant_id):
            await insert_row(app_connection, CALLS, row)

    assert_refused_by_the_grant(refused.value, CALLS)
    assert (
        await superuser.fetchval("SELECT count(*) FROM call_sessions WHERE call_id = $1", row["call_id"]) == 0
    )


async def test_the_runtime_role_can_still_write_a_complete_call_row(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """Every column a worker writes when a call starts, in one real insert, with the tenant set."""
    world, _ = worlds
    row = fresh_row(CALLS, world)
    row.update(
        campaign_id=world.pk("campaigns"),
        sip_diversion_e164="+919800000099",
        duration_seconds=0,
        reserved_pulses=0,
        last_billing_sync_at=ERASED_AT,
        detected_languages=["te-IN"],
        p50_turn_latency_ms=120,
        p95_turn_latency_ms=240,
        barge_in_count=0,
        zero_guess_intercepts=0,
        structured_extraction=json_text({}),
        transcript_redacted=json_text([]),
        recording_s3_uri=None,
        whatsapp_summary_sent=False,
        dynamic_session_facts=json_text({"slot": "10:30"}),
        dynamic_fact_types=json_text({"slot": "TEXT"}),
        call_objective="Confirm the booking",
        structured_output_schema=json_text({"type": "object"}),
        missed_call_whatsapp_bridge=json_text({}),
        webhook_url="https://erp.example.invalid/webhooks/arohha",
        from_channel_type="PSTN",
        language_preference="te-IN",
        regional_hint="TS",
        scheduled_at=ERASED_AT,
        ended_at=None,
    )
    async with tenant_transaction(app_connection, world.tenant_id):
        await insert_row(app_connection, CALLS, row)

    stored = await read_row(superuser, CALLS, "call_id", row["call_id"])
    print(f"\ninserted as arohha_app, started_at from the database: {stored['started_at']}")
    assert stored["billed_pulses"] == 0
    assert stored["charged_amount_paise"] == 0
    assert stored["settled_at"] is None
    assert stored["billing_flag"] is None
    assert stored["pii_erased_at"] is None
    since_start = await superuser.fetchval("SELECT NOW() - $1::timestamptz", stored["started_at"])
    assert dt.timedelta(0) <= since_start < dt.timedelta(minutes=1)


async def test_app_cannot_change_a_calls_pulse_cost(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """SC-285: the runtime role cannot choose what a call costs, on a live row either."""
    world, _ = worlds
    assert "pulse_cost_paise" not in await columns_writable_by(superuser, "arohha_app", CALLS)
    call_id = world.pk(CALLS)
    before = await read_row(superuser, CALLS, "call_id", call_id)

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
        async with tenant_transaction(app_connection, world.tenant_id):
            await app_connection.execute(
                "UPDATE call_sessions SET pulse_cost_paise = 1 WHERE call_id = $1", call_id
            )

    assert_refused_by_the_grant(refused.value, CALLS)
    assert await read_row(superuser, CALLS, "call_id", call_id) == before


async def test_app_insert_rights_on_erasure_requests_are_exactly_the_request(
    superuser: asyncpg.Connection,
) -> None:
    insertable = await columns_insertable_by(superuser, "arohha_app", ERASURES)
    print(f"\narohha_app may insert on {ERASURES}: {sorted(insertable)}")
    assert insertable == ERASURE_INSERT_ALLOWED
    # A new column fails here until someone decides which group it belongs to.
    assert await table_columns(superuser, ERASURES) == ERASURE_INSERT_ALLOWED | set(ERASURE_INSERT_FORBIDDEN)


@pytest.mark.parametrize("column", sorted(ERASURE_INSERT_FORBIDDEN))
async def test_app_cannot_insert_an_erasure_request_with_a_forbidden_column(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
    column: str,
) -> None:
    world, _ = worlds
    row = fresh_row(ERASURES, world)
    row[column] = ERASURE_INSERT_FORBIDDEN[column]

    with pytest.raises(asyncpg.InsufficientPrivilegeError) as refused:
        async with tenant_transaction(app_connection, world.tenant_id):
            await insert_row(app_connection, ERASURES, row)

    assert_refused_by_the_grant(refused.value, ERASURES)
    assert (
        await superuser.fetchval(
            "SELECT count(*) FROM dpdp_erasure_requests WHERE request_id = $1", row["request_id"]
        )
        == 0
    )


async def test_the_runtime_role_can_still_raise_an_erasure_request_the_way_the_consent_store_does(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world, _ = worlds
    request_id = uuid.uuid4()
    async with tenant_transaction(app_connection, world.tenant_id):
        await app_connection.execute(
            """
            INSERT INTO dpdp_erasure_requests
                (request_id, tenant_id, data_principal_key_id, request_source, requested_at)
            VALUES ($1, $2, $3, $4, $5)
            """,
            request_id,
            world.tenant_id,
            world.pk("data_principal_keys"),
            "DATA_PRINCIPAL",
            ERASED_AT,
        )
    stored = await read_row(superuser, ERASURES, "request_id", request_id)
    assert stored["status"] == "RECEIVED"
    assert stored["requested_at"] == ERASED_AT
    for column in ("restricted_at", "destroy_at", "destroyed_at", "verified_at", "handled_by"):
        assert stored[column] is None, column
