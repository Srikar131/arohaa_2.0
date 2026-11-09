"""Column grants proven with real statements on real PostgreSQL (brief P0-B2-F1).

The P0-B5 proofs found that arohha_app could update tenant_id on tenant_phoneme_lexicons, which
no other tenant-owned table allows.

Every statement here runs as the real login role and the result is read back from a separate
session. A catalog row shows only that a grant exists, and an update that row-level security
filters out does not fail: it reports UPDATE 0.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
from seed import World, build_world, fresh_row, insert_row

pytestmark = pytest.mark.stack

INSUFFICIENT_PRIVILEGE = "42501"

LEXICONS = "tenant_phoneme_lexicons"

# What a tenant manages on its own pronunciation rows, with a value each seeded row does not hold.
LEXICON_TENANT_EDITS: dict[str, object] = {
    "raw_word_or_phrase": "Gachibowli",
    "language_code": "hi-IN",
    "ipa_or_phonetic_override": "गचीबावली",
    "is_active": False,
}
# The row's identity and its owner. A new column has to be placed in one of these two groups.
LEXICON_PROTECTED = ("lexicon_id", "tenant_id", "created_at")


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
