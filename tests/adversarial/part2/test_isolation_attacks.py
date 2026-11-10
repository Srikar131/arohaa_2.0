"""Tenant isolation attacks beyond the authors' proof (Red-Team Part 2, scope item 3).

The existing proof (packages/database/tests/test_tenant_isolation.py) was run as written and its
output is in the report. These attacks look for what it cannot see: the two grant fixes as real
statements on every table, money columns that a grant comment says the runtime role cannot touch,
and controls that only hold because of how the test fixture or the deployment happens to be set up.
Requirements: SC-014, ADR-006, Doc 13:98, the migration's grant comments, brief P0-R2 item 3.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import asyncpg
import pytest
import pytest_asyncio
from seed import TABLES, World, build_world, fresh_row, insert_row, json_text

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

ERASED_AT = dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)


async def tenant_owned_tables(superuser: asyncpg.Connection) -> list[asyncpg.Record]:
    rows = await superuser.fetch(
        """
        SELECT c.oid, c.relname::text AS name,
               (SELECT a.attname::text FROM pg_attribute AS a
                WHERE a.attrelid = c.oid AND NOT a.attisdropped
                  AND a.attname::text IN ('tenant_id', 'assigned_tenant_id')
                ORDER BY a.attname::text DESC LIMIT 1) AS tenant_column
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """
    )
    return [row for row in rows if row["tenant_column"] is not None]


async def primary_key_column(superuser: asyncpg.Connection, table_oid: int) -> str:
    return await superuser.fetchval(
        """
        SELECT a.attname::text
        FROM pg_index AS i
        JOIN pg_attribute AS a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
        WHERE i.indrelid = $1 AND i.indisprimary AND array_length(i.indkey::int2[], 1) = 1
        """,
        table_oid,
    )


@pytest_asyncio.fixture(scope="module", loop_scope="session")
async def two_tenants(superuser: asyncpg.Connection) -> tuple[World, World]:
    return await build_world(superuser), await build_world(superuser)


async def in_tenant(connection: asyncpg.Connection, tenant_id: uuid.UUID, sql: str, *args: object) -> Any:
    """Runs one statement as the tenant, then rolls back so the shared world stays intact."""
    transaction = connection.transaction()
    await transaction.start()
    try:
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        return await connection.execute(sql, *args)
    finally:
        await transaction.rollback()


async def test_real_statements_show_the_runtime_role_cannot_update_any_tenant_column(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    """Brief P0-R2: a real UPDATE of tenant_id to its own value, on every tenant-owned table.

    The value is unchanged, so row-level security would allow it. Only the column grant can refuse.
    """
    world, _ = two_tenants
    tables = await tenant_owned_tables(superuser)
    assert len(tables) >= 30
    refused = 0
    unexpected: list[str] = []
    for table in tables:
        name = table["name"]
        column = table["tenant_column"]
        row = world.rows.get(name)
        if row is None:
            # telecom_number_inventory has no seeded row here; the grant is what is being checked.
            continue
        primary_key = await primary_key_column(superuser, table["oid"])
        sql = f'UPDATE public."{name}" SET "{column}" = "{column}" WHERE "{primary_key}" = $1'  # noqa: S608 - catalog names
        try:
            status = await in_tenant(app_connection, world.tenant_id, sql, row[primary_key])
        except asyncpg.PostgresError as error:
            if error.sqlstate == "42501" and "permission denied" in str(error):
                refused += 1
            else:
                unexpected.append(f"{name}: {error!r}")
            continue
        unexpected.append(f"{name}: UPDATE of {column} ACCEPTED ({status})")
    print(
        f"\ntables with a tenant column: {len(tables)}; UPDATE tenant column refused by the grant: {refused}"
    )
    for line in unexpected:
        print(f"UNEXPECTED: {line}")
    assert unexpected == []
    assert refused >= 29


async def test_the_runtime_role_cannot_move_a_row_to_another_tenant_on_any_table(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    world, victim = two_tenants
    tables = await tenant_owned_tables(superuser)
    attempted = 0
    accepted: list[str] = []
    for table in tables:
        name = table["name"]
        column = table["tenant_column"]
        row = world.rows.get(name)
        if row is None:
            continue
        primary_key = await primary_key_column(superuser, table["oid"])
        sql = f'UPDATE public."{name}" SET "{column}" = $1 WHERE "{primary_key}" = $2'  # noqa: S608 - catalog names
        attempted += 1
        try:
            status = await in_tenant(app_connection, world.tenant_id, sql, victim.tenant_id, row[primary_key])
        except asyncpg.PostgresError:
            continue
        accepted.append(f"{name}: {status}")
    print(f"\nmove-to-another-tenant attempts: {attempted}; accepted: {accepted}")
    assert accepted == []


async def test_platform_can_only_write_the_erased_state_on_tool_invocations(
    superuser: asyncpg.Connection, platform_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    """Brief P0-R2: arohha_platform may write the erased state and nothing else on mcp_tool_invocations."""
    world, other = two_tenants
    row = fresh_row("mcp_tool_invocations", world)
    row["request_redacted"] = json_text({"booking_reference": "SYNTHETIC"})
    row["response_mapped"] = json_text({"slots": ["10:30"]})
    await insert_row(superuser, "mcp_tool_invocations", row)

    # 1. The columns outside the erased state are refused (control).
    for column, value in (("latency_ms", 1), ("outcome", "TIMEOUT"), ("tenant_id", other.tenant_id)):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await platform_connection.execute(
                f"UPDATE mcp_tool_invocations SET {column} = $1 WHERE invocation_id = $2",  # noqa: S608 - fixed
                value,
                row["invocation_id"],
            )

    # 2. The real erasure statement works through row-level security (control).
    erase = await platform_connection.execute(
        "UPDATE mcp_tool_invocations SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $1 "
        "WHERE invocation_id = $2",
        ERASED_AT,
        row["invocation_id"],
    )
    assert erase == "UPDATE 1"

    # 3. The attack: rewrite the content of a row that is not erased, leaving pii_erased_at NULL.
    live = fresh_row("mcp_tool_invocations", world)
    live["request_redacted"] = json_text({"booking_reference": "SYNTHETIC"})
    await insert_row(superuser, "mcp_tool_invocations", live)
    outcome = "refused"
    try:
        status = await platform_connection.execute(
            "UPDATE mcp_tool_invocations SET request_redacted = $1 WHERE invocation_id = $2",
            json_text({"forged_by_platform": True}),
            live["invocation_id"],
        )
        outcome = f"accepted ({status})"
    except asyncpg.PostgresError as error:
        outcome = f"refused: {error}"
    stored = await superuser.fetchval(
        "SELECT request_redacted::text FROM mcp_tool_invocations WHERE invocation_id = $1",
        live["invocation_id"],
    )
    print(f"\nplatform writing non-erased content on a live invocation: {outcome}; stored now: {stored}")
    assert "forged_by_platform" not in stored, (
        "arohha_platform changed tool-call content without erasing it: the grant limits columns, "
        "not values, so 'only the erased state' is enforced by nothing"
    )


async def test_the_runtime_role_cannot_set_settlement_money_on_a_new_call_row(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    """Migration comment on call_sessions: "the runtime role cannot touch money columns ... only the settler can."""
    world, _ = two_tenants
    row = fresh_row("call_sessions", world)
    row.update(
        billed_pulses=2,
        charged_amount_paise=600,
        settled_at=ERASED_AT,
        settled_by="WORKER",
        billing_flag="UNBILLED_NO_EVIDENCE",
        carrier_answered_seconds=48,
    )
    columns = ", ".join(f'"{name}"' for name in row)
    placeholders = ", ".join(f"${index}" for index in range(1, len(row) + 1))
    outcome = "refused"
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
        )
        await app_connection.execute(
            f"INSERT INTO call_sessions ({columns}) VALUES ({placeholders})",  # noqa: S608 - fixed names
            *row.values(),
        )
        outcome = "accepted"
    except asyncpg.PostgresError as error:
        outcome = f"refused: {error.sqlstate}"
    finally:
        await transaction.rollback()
    print(f"\nruntime role inserting a call row already settled with money figures: {outcome}")
    assert outcome != "accepted", (
        "the column grant covers UPDATE only: arohha_app can INSERT a call with billed_pulses, "
        "charged_amount_paise and settled_at already set"
    )


async def test_the_runtime_role_cannot_forge_a_completed_erasure_request(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    """ADR-007 section 6: the tenant only raises a request. Restricting and destroying are the worker's."""
    world, _ = two_tenants
    fields = {
        "request_id": uuid.uuid4(),
        "tenant_id": world.tenant_id,
        "data_principal_key_id": world.pk("data_principal_keys"),
        "request_source": "DATA_PRINCIPAL",
        "status": "VERIFIED",
        "restricted_at": ERASED_AT,
        "destroy_at": ERASED_AT,
        "destroyed_at": ERASED_AT,
        "verified_at": ERASED_AT,
    }
    columns = ", ".join(f'"{name}"' for name in fields)
    placeholders = ", ".join(f"${index}" for index in range(1, len(fields) + 1))
    outcome = "refused"
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id)
        )
        await app_connection.execute(
            f"INSERT INTO dpdp_erasure_requests ({columns}) VALUES ({placeholders})",  # noqa: S608 - fixed names
            *fields.values(),
        )
        outcome = "accepted"
    except asyncpg.PostgresError as error:
        outcome = f"refused: {error.sqlstate}"
    finally:
        await transaction.rollback()
    print(f"\nruntime role inserting an erasure request already marked VERIFIED: {outcome}")
    assert outcome != "accepted", (
        "arohha_app can write a finished erasure record for any principal of its tenant"
    )


async def test_the_migrations_owner_sees_no_tenant_row_through_forced_rls(
    superuser: asyncpg.Connection, owner_connection: asyncpg.Connection, two_tenants: tuple[World, World]
) -> None:
    tables = await tenant_owned_tables(superuser)
    leaks: list[str] = []
    checked = 0
    for table in tables:
        name = table["name"]
        if name == "api_keys":
            continue  # the owner's one documented read, used by the SECURITY DEFINER lookup
        visible = await owner_connection.fetchval(f'SELECT count(*) FROM public."{name}"')  # noqa: S608 - catalog name
        checked += 1
        if visible:
            leaks.append(f"{name}: {visible} rows")
    print(f"\ntables checked as the owner role: {checked}; visible rows: {leaks}")
    assert leaks == []


async def test_the_api_gateway_refuses_a_database_url_that_is_not_the_runtime_role() -> None:
    """SC-014 and ADR-006: isolation depends entirely on the gateway connecting as arohha_app."""
    from pydantic import ValidationError
    from settings import Settings

    for user in ("arohha_platform", "arohha_owner", "postgres"):
        try:
            Settings(
                app_env="production",
                allow_mock_providers=False,
                database_url=f"postgresql://{user}:synthetic@db.internal:5432/arohha",
                redis_cluster_url="redis://redis.internal:6379",
            )
        except ValidationError:
            continue
        pytest.fail(
            f"the gateway settings accept {user}, a role row-level security does not restrict "
            "the same way, with no check at start-up"
        )


def _tenant_setting_call_sites() -> tuple[int, list[str]]:
    """Every line of product code that sets the tenant, and any that set it for a whole session."""
    import re
    from pathlib import Path

    repo = Path(__file__).resolve().parents[3]
    offenders: list[str] = []
    checked = 0
    for path in [*repo.joinpath("apps").rglob("*.py"), *repo.joinpath("packages").rglob("*.py")]:
        if "tests" in path.parts or ".venv" in path.parts or "node_modules" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if "app.current_tenant_id" in line and "set_config" in line:
                checked += 1
                if re.search(r"set_config\([^)]*,\s*false\s*\)", line, re.IGNORECASE):
                    offenders.append(f"{path}:{line_number}: {line.strip()}")
    return checked, offenders


async def test_a_session_level_tenant_setting_would_leak_across_a_pool_and_only_transaction_scope_is_used(
    app_pool: asyncpg.Pool, two_tenants: tuple[World, World]
) -> None:
    """Reads the product code's only tenant-setting call sites (ADR-006: SET LOCAL semantics)."""
    checked, offenders = _tenant_setting_call_sites()
    print(f"\ntenant-setting call sites in product code: {checked}; session-scoped: {offenders}")
    assert checked >= 2
    assert offenders == []

    # A pooled connection handed out after a tenant transaction carries no tenant.
    world, _ = two_tenants
    async with app_pool.acquire() as connection, connection.transaction():
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id))
    async with app_pool.acquire() as connection:
        assert await connection.fetchval("SELECT count(*) FROM call_sessions") == 0
        # Even inside a transaction that rolls back, the setting never survives it.
        transaction = connection.transaction()
        await transaction.start()
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(world.tenant_id))
        assert await connection.fetchval("SELECT count(*) FROM call_sessions") >= 1
        await transaction.rollback()
        assert await connection.fetchval("SELECT count(*) FROM call_sessions") == 0


async def test_every_seeded_table_is_reachable_by_the_proofs_row_factories(
    superuser: asyncpg.Connection,
) -> None:
    """Characterization: the proof attacks only tables its factories build, and its factories cover the catalog."""
    tables = {row["name"] for row in await tenant_owned_tables(superuser)}
    missing = tables - set(TABLES) - {"telecom_number_inventory"}
    print(f"\ntenant-owned tables: {len(tables)}; with no row factory in the proof: {sorted(missing)}")
    assert missing == set()
