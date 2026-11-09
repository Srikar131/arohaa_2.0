"""P0-B2 acceptance test 3: arohha_app really is confined to one tenant.

Tables are enumerated from the catalog, and a table with tenant_id that has no row factory fails
the test. Each table is checked in both directions: as tenant A against tenant B's row, and the
reverse. Statements run in their own transaction and are rolled back, so one failure cannot
hide another.
"""

from __future__ import annotations

import asyncpg
import pytest
from seed import TABLES, World, build_world, fresh_row

pytestmark = pytest.mark.stack

INSUFFICIENT_PRIVILEGE = "42501"

# arohha_app has no grant at all on these: internal data (Doc 09 A04, A06). The policy is still
# exercised by test_policies_filter_correctly_for_tables_the_app_cannot_reach.
APP_HAS_NO_ACCESS = {"call_cogs_audit", "prosody_finetune_dataset"}


@pytest.fixture(scope="module")
async def worlds(superuser: asyncpg.Connection) -> tuple[World, World]:
    return await build_world(superuser), await build_world(superuser)


async def tenant_tables(superuser: asyncpg.Connection) -> list[str]:
    rows = await superuser.fetch(
        """
        SELECT table_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND column_name = 'tenant_id'
        ORDER BY table_name
        """
    )
    return [row["table_name"] for row in rows]


async def run_for_tenant(
    connection: asyncpg.Connection, tenant_id: object, sql: str, *args: object
) -> str | asyncpg.PostgresError:
    """Runs one statement as the app with a tenant set. Always rolled back."""
    transaction = connection.transaction()
    await transaction.start()
    try:
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        status: str = await connection.execute(sql, *args)
        return status
    except asyncpg.PostgresError as error:
        return error
    finally:
        await transaction.rollback()


async def fetch_for_tenant(
    connection: asyncpg.Connection, tenant_id: object, sql: str, *args: object
) -> list[asyncpg.Record] | asyncpg.PostgresError:
    transaction = connection.transaction()
    await transaction.start()
    try:
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        rows: list[asyncpg.Record] = await connection.fetch(sql, *args)
        return rows
    except asyncpg.PostgresError as error:
        return error
    finally:
        await transaction.rollback()


async def row_snapshot(
    superuser: asyncpg.Connection, table: str, pk: str, value: object
) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await superuser.fetch(
        f"SELECT row_to_json(t) AS row FROM {table} AS t WHERE {pk} = $1",  # noqa: S608 - table names come from the catalog
        value,
    )
    return rows


async def update_column_for(superuser: asyncpg.Connection, table: str) -> str | None:
    """A column arohha_app may update on this table, if it may update any."""
    column: str | None = await superuser.fetchval(
        """
        SELECT column_name
        FROM information_schema.column_privileges
        WHERE table_schema = 'public' AND table_name = $1 AND grantee = 'arohha_app' AND privilege_type = 'UPDATE'
        ORDER BY column_name
        LIMIT 1
        """,
        table,
    )
    return column


def is_denied(result: object) -> bool:
    return isinstance(result, asyncpg.PostgresError) and result.sqlstate == INSUFFICIENT_PRIVILEGE


async def test_cross_tenant_isolation_on_every_tenant_table_enumerated_from_the_catalog(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    tables = await tenant_tables(superuser)
    missing_factories = sorted(set(tables) - set(TABLES))
    assert missing_factories == [], f"tenant tables without a test row factory: {missing_factories}"
    assert len(tables) == 30

    world_a, world_b = worlds
    failures: list[str] = []
    checked = 0

    for table in tables:
        spec = TABLES[table]
        for actor, victim in ((world_a, world_b), (world_b, world_a)):
            victim_pk = victim.pk(table)
            own_pk = actor.pk(table)
            before = await row_snapshot(superuser, table, spec.primary_key, victim_pk)

            # 1. SELECT shows only the actor's rows.
            select_sql = f"SELECT tenant_id, {spec.primary_key} FROM {table}"  # noqa: S608
            selected = await fetch_for_tenant(app_connection, actor.tenant_id, select_sql)
            if table in APP_HAS_NO_ACCESS:
                if not is_denied(selected):
                    failures.append(f"{table}: app can select from an internal table: {selected!r}")
            elif isinstance(selected, asyncpg.PostgresError):
                failures.append(f"{table}: select failed: {selected!r}")
            else:
                tenants_seen = {row["tenant_id"] for row in selected}
                ids_seen = {row[spec.primary_key] for row in selected}
                if tenants_seen != {actor.tenant_id}:
                    failures.append(f"{table}: select showed tenants {tenants_seen}")
                if own_pk not in ids_seen:
                    failures.append(f"{table}: own row was not visible")
                if victim_pk in ids_seen:
                    failures.append(f"{table}: other tenant's row was visible")

            # 2. UPDATE cannot touch the other tenant's row.
            column = await update_column_for(superuser, table)
            update_target = column or spec.primary_key
            update_sql = f"UPDATE {table} SET {update_target} = {update_target} WHERE {spec.primary_key} = $1"  # noqa: S608
            update_result = await run_for_tenant(app_connection, actor.tenant_id, update_sql, victim_pk)
            if column is None:
                if not is_denied(update_result):
                    failures.append(f"{table}: update without a grant was not denied: {update_result!r}")
            else:
                if update_result != "UPDATE 0":
                    failures.append(f"{table}: update of the other tenant's row: {update_result!r}")
                own_update = await run_for_tenant(app_connection, actor.tenant_id, update_sql, own_pk)
                if own_update != "UPDATE 1":
                    failures.append(f"{table}: own-row update control failed: {own_update!r}")

            # 3. DELETE cannot touch the other tenant's row.
            delete_sql = f"DELETE FROM {table} WHERE {spec.primary_key} = $1"  # noqa: S608
            delete_result = await run_for_tenant(app_connection, actor.tenant_id, delete_sql, victim_pk)
            has_delete = await superuser.fetchval(
                "SELECT has_table_privilege('arohha_app', $1::text::regclass, 'DELETE')", f"public.{table}"
            )
            if has_delete:
                if delete_result != "DELETE 0":
                    failures.append(f"{table}: delete of the other tenant's row: {delete_result!r}")
            elif not is_denied(delete_result):
                failures.append(f"{table}: delete without a grant was not denied: {delete_result!r}")

            # 4. INSERT for the other tenant is refused.
            row = fresh_row(table, victim)
            columns = ", ".join(row)
            placeholders = ", ".join(f"${index}" for index in range(1, len(row) + 1))
            insert_sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"  # noqa: S608
            insert_result = await run_for_tenant(app_connection, actor.tenant_id, insert_sql, *row.values())
            if not is_denied(insert_result):
                failures.append(f"{table}: insert for the other tenant was not denied: {insert_result!r}")

            has_insert = await superuser.fetchval(
                "SELECT has_any_column_privilege('arohha_app', $1::text::regclass, 'INSERT')",
                f"public.{table}",
            )
            if has_insert:
                own_row = fresh_row(table, actor)
                columns = ", ".join(own_row)
                placeholders = ", ".join(f"${index}" for index in range(1, len(own_row) + 1))
                own_insert_sql = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"  # noqa: S608
                own_result = await run_for_tenant(
                    app_connection, actor.tenant_id, own_insert_sql, *own_row.values()
                )
                if own_result != "INSERT 0 1":
                    failures.append(f"{table}: own-row insert control failed: {own_result!r}")

            after = await row_snapshot(superuser, table, spec.primary_key, victim_pk)
            if before != after:
                failures.append(f"{table}: the other tenant's row changed")
            checked += 1

    print(f"\ntenant tables: {len(tables)}, directions checked: {checked}, failures: {len(failures)}")
    assert failures == []


async def test_unset_or_empty_tenant_sees_zero_rows(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    tables = await tenant_tables(superuser)
    failures: list[str] = []
    for table in tables:
        for tenant_setting in (None, ""):
            transaction = app_connection.transaction()
            await transaction.start()
            try:
                if tenant_setting is not None:
                    await app_connection.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", tenant_setting
                    )
                try:
                    count = await app_connection.fetchval(
                        f"SELECT count(*) FROM {table}"  # noqa: S608 - from the catalog
                    )
                except asyncpg.PostgresError as error:
                    if table not in APP_HAS_NO_ACCESS or error.sqlstate != INSUFFICIENT_PRIVILEGE:
                        failures.append(f"{table}: {error!r}")
                    continue
                if count != 0:
                    failures.append(f"{table} with tenant={tenant_setting!r}: {count} rows")
            finally:
                await transaction.rollback()
    print(f"\ntables checked with unset and empty tenant: {len(tables)}, failures: {len(failures)}")
    assert failures == []


async def test_malformed_tenant_setting_returns_no_rows_only_an_error(
    app_connection: asyncpg.Connection, worlds: tuple[World, World]
) -> None:
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute("SELECT set_config('app.current_tenant_id', 'not-a-uuid', true)")
        with pytest.raises(asyncpg.PostgresError):
            await app_connection.fetch("SELECT tenant_id FROM call_sessions")
    finally:
        await transaction.rollback()


async def test_policies_filter_correctly_for_tables_the_app_cannot_reach(
    superuser: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    """Proves the policy, not only the missing grant, keeps tenants apart.

    Grants are added inside a transaction, the role is switched with SET LOCAL, and everything
    is rolled back, so nothing persists.
    """
    world_a, world_b = worlds
    for table in sorted(APP_HAS_NO_ACCESS):
        spec = TABLES[table]
        transaction = superuser.transaction()
        await transaction.start()
        try:
            await superuser.execute(f"GRANT SELECT, UPDATE, DELETE ON {table} TO arohha_app")
            await superuser.execute("SET LOCAL ROLE arohha_app")
            await superuser.execute(
                "SELECT set_config('app.current_tenant_id', $1, true)", str(world_a.tenant_id)
            )
            ids = await superuser.fetch(f"SELECT {spec.primary_key} AS id FROM {table}")  # noqa: S608
            assert {row["id"] for row in ids} == {world_a.pk(table)}, table
            status = await superuser.execute(
                f"DELETE FROM {table} WHERE {spec.primary_key} = $1",  # noqa: S608
                world_b.pk(table),
            )
            assert status == "DELETE 0", table
        finally:
            await transaction.rollback()


async def test_rows_with_null_tenant_are_invisible_to_the_app(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world_a, _ = worlds
    staff_id = await superuser.fetchval(
        """
        INSERT INTO users_rbac (phone_e164, full_name, role)
        VALUES ('+919900000001', 'Synthetic Staff', 'SUPERADMIN_SRE')
        ON CONFLICT (phone_e164) DO UPDATE SET full_name = EXCLUDED.full_name
        RETURNING user_id
        """
    )
    log_id = await superuser.fetchval(
        "INSERT INTO audit_logs (actor_kind, action) VALUES ('SERVICE', 'PLATFORM_ONLY') RETURNING log_id"
    )

    visible_users = await fetch_for_tenant(
        app_connection, world_a.tenant_id, "SELECT user_id FROM users_rbac WHERE user_id = $1", staff_id
    )
    assert visible_users == []
    visible_logs = await fetch_for_tenant(
        app_connection, world_a.tenant_id, "SELECT log_id FROM audit_logs WHERE log_id = $1", log_id
    )
    assert visible_logs == []

    assert (
        await platform_connection.fetchval("SELECT count(*) FROM users_rbac WHERE user_id = $1", staff_id)
        == 1
    )
    assert (
        await platform_connection.fetchval("SELECT count(*) FROM audit_logs WHERE log_id = $1", log_id) == 1
    )


async def test_tenant_sees_only_its_own_numbers_and_never_commercial_columns(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world_a, world_b = worlds
    numbers: dict[str, object] = {}
    for label, tenant, e164 in (
        ("a", world_a.tenant_id, "+914047360001"),
        ("b", world_b.tenant_id, "+914047360002"),
        ("free", None, "+914047360003"),
    ):
        numbers[label] = await superuser.fetchval(
            """
            INSERT INTO telecom_number_inventory (
                e164_number, number_type, telecom_circle, provider, sip_trunk_uri, monthly_rental_cost_paise, assigned_tenant_id
            )
            VALUES ($1, 'DEDICATED_CITY_DID', 'AP_TS', 'PLIVO', 'sip:zentrunk.example.invalid', 20000, $2)
            RETURNING number_id
            """,
            e164,
            tenant,
        )

    rows = await fetch_for_tenant(
        app_connection, world_a.tenant_id, "SELECT number_id, e164_number FROM telecom_number_inventory"
    )
    assert isinstance(rows, list)
    assert {row["number_id"] for row in rows} == {numbers["a"]}

    denied = await fetch_for_tenant(
        app_connection, world_a.tenant_id, "SELECT monthly_rental_cost_paise FROM telecom_number_inventory"
    )
    assert is_denied(denied)

    # An unset tenant sees nothing, including unassigned stock.
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        count = await app_connection.fetchval("SELECT count(*) FROM telecom_number_inventory")
    finally:
        await transaction.rollback()
    assert count == 0

    # The platform role runs the inventory.
    assert await platform_connection.fetchval("SELECT count(*) FROM telecom_number_inventory") >= 3
    write_denied = await run_for_tenant(
        app_connection,
        world_a.tenant_id,
        "UPDATE telecom_number_inventory SET status = status WHERE number_id = $1",
        numbers["a"],
    )
    assert is_denied(write_denied)


async def test_voice_registry_hides_internal_stages_from_tenants(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    platform_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world_a, _ = worlds
    visible = await fetch_for_tenant(
        app_connection, world_a.tenant_id, "SELECT model_id, release_stage FROM voice_model_registry"
    )
    assert isinstance(visible, list)
    stages = {row["release_stage"] for row in visible}
    assert stages <= {"CANARY_15", "PRODUCTION_GA"}
    assert stages, "the seeded customer-visible models should be visible"
    assert (
        await platform_connection.fetchval(
            "SELECT count(*) FROM voice_model_registry WHERE release_stage = 'INTERNAL_LAB'"
        )
        >= 1
    )

    # With no tenant set the app sees no models either.
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        count = await app_connection.fetchval("SELECT count(*) FROM voice_model_registry")
    finally:
        await transaction.rollback()
    assert count == 0


async def test_api_key_lookup_returns_only_an_active_key_and_exposes_no_hash(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: tuple[World, World],
) -> None:
    world_a, _ = worlds
    key_hash = world_a.rows["api_keys"]["key_hash"]
    resolved = await app_connection.fetch("SELECT * FROM arohha_resolve_api_key($1)", key_hash)
    assert len(resolved) == 1
    assert resolved[0]["tenant_id"] == world_a.tenant_id
    assert set(resolved[0].keys()) == {"tenant_id", "key_id", "scopes"}

    # A tenant session cannot read any hash column, even its own.
    denied = await fetch_for_tenant(app_connection, world_a.tenant_id, "SELECT key_hash FROM api_keys")
    assert is_denied(denied)

    # A revoked key no longer resolves.
    revoked_key = fresh_row("api_keys", world_a)
    await superuser.execute(
        """
        INSERT INTO api_keys (key_id, tenant_id, name, key_prefix, key_hash, revoked_at)
        VALUES ($1, $2, 'revoked', 'arohha_live_rv', $3, NOW())
        """,
        revoked_key["key_id"],
        world_a.tenant_id,
        revoked_key["key_hash"],
    )
    assert (
        await app_connection.fetch("SELECT * FROM arohha_resolve_api_key($1)", revoked_key["key_hash"]) == []
    )
