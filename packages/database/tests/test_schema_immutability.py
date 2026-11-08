"""P0-B2 acceptance test 4: the ledger and consent tables cannot be changed by anyone."""

from __future__ import annotations

import uuid

import asyncpg
import pytest
from seed import World, build_world
from stack_access import connect_as

pytestmark = pytest.mark.stack

MUTATION_BLOCKED = "AH001"
INSUFFICIENT_PRIVILEGE = "42501"

IMMUTABLE_TABLES = {
    "ledger_journal_entries": "entry_id",
    "dpdp_consent_audit_ledger": "consent_id",
}
ALL_ROLES = ("arohha_app", "arohha_platform", "arohha_owner", "postgres")


@pytest.fixture(scope="module")
async def world(superuser: asyncpg.Connection) -> World:
    return await build_world(superuser)


async def expect_failure(
    connection: asyncpg.Connection, role: str, sql: str, *args: object
) -> asyncpg.PostgresError:
    try:
        await connection.execute(sql, *args)
    except asyncpg.PostgresError as error:
        return error
    raise AssertionError(f"statement succeeded for {role}: {sql}")


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize("table", sorted(IMMUTABLE_TABLES))
async def test_update_delete_truncate_fail_for_every_role(
    superuser: asyncpg.Connection,
    stack_credentials: dict[str, str],
    scratch_database: str,
    world: World,
    table: str,
    role: str,
) -> None:
    pk_column = IMMUTABLE_TABLES[table]
    pk_value = world.rows[table][pk_column]
    connection = await connect_as(stack_credentials, role, scratch_database)
    try:
        if role == "arohha_app":
            # With a tenant set the row is visible, so RLS is not what stops the statement.
            await connection.execute(
                "SELECT set_config('app.current_tenant_id', $1, false)", str(world.tenant_id)
            )

        update_error = await expect_failure(
            connection,
            role,
            f"UPDATE {table} SET tenant_id = tenant_id WHERE {pk_column} = $1",  # noqa: S608
            pk_value,
        )
        delete_error = await expect_failure(
            connection,
            role,
            f"DELETE FROM {table} WHERE {pk_column} = $1",  # noqa: S608
            pk_value,
        )
        truncate_error = await expect_failure(connection, role, f"TRUNCATE {table}")
    finally:
        await connection.close()

    for operation, error in (
        ("UPDATE", update_error),
        ("DELETE", delete_error),
        ("TRUNCATE", truncate_error),
    ):
        print(f"\n{table} {operation} as {role}: {error.sqlstate} {error.message}")
        if role in {"arohha_owner", "postgres"}:
            assert error.sqlstate == MUTATION_BLOCKED, f"{role} {operation}: {error!r}"
        else:
            assert error.sqlstate in {MUTATION_BLOCKED, INSUFFICIENT_PRIVILEGE}, (
                f"{role} {operation}: {error!r}"
            )

    still_there = await superuser.fetchval(
        f"SELECT count(*) FROM {table} WHERE {pk_column} = $1",  # noqa: S608
        pk_value,
    )
    assert still_there == 1


@pytest.mark.parametrize("table", sorted(IMMUTABLE_TABLES))
async def test_replica_mode_does_not_bypass_the_trigger(
    stack_credentials: dict[str, str], scratch_database: str, world: World, table: str
) -> None:
    connection = await connect_as(stack_credentials, "postgres", scratch_database)
    try:
        await connection.execute("SET session_replication_role = replica")
        error = await expect_failure(connection, "postgres", f"TRUNCATE {table}")
    finally:
        await connection.close()
    assert error.sqlstate == MUTATION_BLOCKED


async def test_owner_is_blocked_even_when_row_security_hides_every_row(
    owner_connection: asyncpg.Connection, world: World
) -> None:
    # The owner has no policy, so the statement matches zero rows. Without the statement-level
    # trigger this would silently succeed.
    error = await expect_failure(
        owner_connection,
        "arohha_owner",
        "DELETE FROM ledger_journal_entries WHERE tenant_id = $1",
        world.tenant_id,
    )
    assert error.sqlstate == MUTATION_BLOCKED


async def test_reversal_entries_are_how_the_ledger_is_corrected(
    superuser: asyncpg.Connection, world: World
) -> None:
    await superuser.execute(
        """
        INSERT INTO ledger_journal_entries (
            tenant_id, reference_type, reference_id, debit_account, credit_account, amount_paise, balance_after_paise
        )
        VALUES ($1, 'REVERSAL', $2, 'CUSTOMER_WALLET', 'PAYMENT_GATEWAY_CLEARING', 100, 59900)
        """,
        world.tenant_id,
        uuid.uuid4(),
    )


async def test_journal_uniqueness_makes_a_replayed_posting_a_conflict(
    superuser: asyncpg.Connection, world: World
) -> None:
    reference_id = uuid.uuid4()
    insert_sql = """
        INSERT INTO ledger_journal_entries (
            tenant_id, reference_type, reference_id, debit_account, credit_account, amount_paise, balance_after_paise
        )
        VALUES ($1, 'CALL_SETTLEMENT', $2, 'CUSTOMER_WALLET', 'REVENUE_VOICE_PULSES', 600, 0)
    """
    await superuser.execute(insert_sql, world.tenant_id, reference_id)
    with pytest.raises(asyncpg.UniqueViolationError):
        await superuser.execute(insert_sql, world.tenant_id, reference_id)
    no_op = await superuser.execute(
        insert_sql + " ON CONFLICT (reference_type, reference_id) DO NOTHING", world.tenant_id, reference_id
    )
    assert no_op == "INSERT 0 0"


async def test_tenants_are_never_hard_deleted(
    owner_connection: asyncpg.Connection, superuser: asyncpg.Connection, world: World
) -> None:
    for connection, role in ((owner_connection, "arohha_owner"), (superuser, "postgres")):
        error = await expect_failure(
            connection, role, "DELETE FROM tenants WHERE tenant_id = $1", world.tenant_id
        )
        assert error.sqlstate == MUTATION_BLOCKED
