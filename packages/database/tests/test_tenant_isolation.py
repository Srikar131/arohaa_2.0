"""Independent proof that one tenant cannot reach another tenant's rows (brief P0-B5, SC-014, ADR-006).

Written from the attacker's side, not from the migration. Tables come from the database catalog,
every attack runs as the real runtime role (arohha_app, logged in with its real password), and
every attack has a control proving the same statement works on the tenant's own rows, so a pass
cannot come from a broken query. A check that succeeds on a table it cannot reach proves nothing,
so a table with no row factory fails the run instead of being skipped.

Attacks: read, filter, join, self-join, CTE, EXISTS and aggregate reads; UPDATE, DELETE, INSERT,
MERGE, RETURNING and INSERT ... ON CONFLICT against the other tenant; moving a row to another tenant;
smuggling another tenant's id through a foreign key; COPY; bad values of the tenant setting; role
switches and policy changes; and views, SECURITY DEFINER functions and statistics. The last test
breaks a policy on a scratch copy of the schema and proves the attacks notice.

What this does not claim:
- An attacker who can run arbitrary SQL on an application connection can set
  ``app.current_tenant_id`` to any tenant. RLS guards against application bugs, not SQL injection;
  parameterised queries are the defence for that.
- Row counts in ``pg_class.reltuples`` are visible, and so are the shared-sequence values and
  global UNIQUE constraints listed below. These reveal existence or volume, never row content.

Run: ``uv run --frozen --package arohha-database pytest -m stack tests/test_tenant_isolation.py -v -s``
from packages/database. Set AROHHA_STACK_ENV_FILE in a worktree. To show the failure on demand, set
AROHHA_ISOLATION_SABOTAGE to a name in SABOTAGES.
"""

# ruff: noqa: S608 - table and column names come from the database catalog; values are bound parameters

from __future__ import annotations

import io
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import asyncpg
import pytest
from seed import TABLES, World, build_world, ensure_global_rows, fresh_row
from stack_access import connect_as

pytestmark = pytest.mark.stack

INSUFFICIENT_PRIVILEGE = "42501"
FOREIGN_KEY_VIOLATION = "23503"
MIGRATION_FILE = Path(__file__).resolve().parents[1] / "migrations" / "001_init_arohha_schema.sql"
RUNTIME_ROLE = "arohha_app"
DOC_13_TABLES = ("call_sessions", "tenant_fact_graphs", "billing_accounts")

# Tables in public with no tenant column. Each one is reviewed before it is added here.
GLOBAL_TABLES = {"voice_model_registry"}
# SECURITY DEFINER functions the runtime role may execute. Each one is a deliberate exception.
ALLOWED_DEFINER_FUNCTIONS = {"arohha_resolve_api_key"}
# Single-column foreign keys from a tenant-owned table to another tenant-owned table. Each can hold
# another tenant's row id, so a write can name a row it cannot read; it never exposes that row's
# content (the parent stays invisible through RLS). Reported to the Chief Architect as low severity.
# dpdp_erasure_requests.handled_by left this list with the SC-270 column-level INSERT grant: the
# runtime role can no longer write that column, so the attack is refused and this set must shrink.
KNOWN_UNBOUND_REFERENCES = {
    ("api_keys", "created_by"),
    ("audit_logs", "actor_user_id"),
    ("campaigns", "created_by"),
    ("loopback_verifications", "assigned_number_id"),
    ("tenant_fact_graphs", "created_by"),
    ("uploads", "created_by"),
}
# UNIQUE indexes that span tenants: an insert that collides reveals that the value exists
# somewhere. Accepted for launch (SC-107 for users_rbac) or unreachable by the runtime role.
KNOWN_GLOBAL_UNIQUE_INDEXES = {
    ("api_keys", ("key_hash",)),
    ("campaign_leads", ("campaign_id", "phone_e164")),
    ("gst_invoices", ("invoice_number",)),
    ("ledger_journal_entries", ("reference_type", "reference_id")),
    ("payments", ("provider", "provider_payment_id")),
    ("tenants", ("owner_mobile_e164",)),
    ("tenants", ("slug",)),
    ("telecom_number_inventory", ("e164_number",)),
    ("users_rbac", ("email",)),
    ("users_rbac", ("phone_e164",)),
    ("webhook_deliveries", ("webhook_endpoint_id", "event_id", "attempt")),
}

_NO_TENANT = object()


@dataclass(frozen=True, slots=True)
class TableFacts:
    name: str
    oid: int
    tenant_column: str
    primary_key: str
    rls_enabled: bool
    rls_forced: bool
    readable: tuple[str, ...]
    # Readable columns COPY may name. PostgreSQL refuses a generated column in a COPY column list,
    # so ``billing_accounts.pulse_cost_paise`` is left out here and only here.
    copyable: tuple[str, ...]
    updatable: tuple[str, ...]
    can_insert: bool
    can_delete: bool


@dataclass(frozen=True, slots=True)
class Outcome:
    status: str | None = None
    rows: list[dict[str, Any]] | None = None
    error: asyncpg.PostgresError | None = None

    @property
    def denied(self) -> bool:
        return self.error is not None and self.error.sqlstate == INSUFFICIENT_PRIVILEGE


@dataclass
class WorldPair:
    a: World
    b: World


@dataclass
class SuiteResult:
    violations: list[str] = field(default_factory=list)
    attacks: int = 0
    tables: int = 0
    unbound_references: set[tuple[str, str]] = field(default_factory=set)
    # Per table, how many COPY TO exports really ran. A table with a readable row must appear here.
    copy_exports: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Sabotage:
    """A deliberate break, applied to a scratch copy only."""

    statements: tuple[str, ...]
    expected_table: str


SABOTAGES: dict[str, Sabotage] = {
    "open_policy_on_call_sessions": Sabotage(
        ("ALTER POLICY tenant_isolation ON call_sessions USING (true) WITH CHECK (true)",),
        "call_sessions",
    ),
    "open_write_check_on_escalations": Sabotage(
        ("ALTER POLICY tenant_isolation ON needs_you_escalations WITH CHECK (true)",),
        "needs_you_escalations",
    ),
    "rls_disabled_on_billing_accounts": Sabotage(
        ("ALTER TABLE billing_accounts DISABLE ROW LEVEL SECURITY",),
        "billing_accounts",
    ),
    "rls_no_longer_forced_on_fact_graphs": Sabotage(
        ("ALTER TABLE tenant_fact_graphs NO FORCE ROW LEVEL SECURITY",),
        "tenant_fact_graphs",
    ),
    "policy_dropped_on_fact_graphs": Sabotage(
        ("DROP POLICY tenant_isolation ON tenant_fact_graphs",),
        "tenant_fact_graphs",
    ),
    "leaky_view_over_call_sessions": Sabotage(
        (
            "CREATE VIEW public.leaky_calls AS SELECT * FROM call_sessions",
            "GRANT SELECT ON public.leaky_calls TO arohha_app",
        ),
        "leaky_calls",
    ),
    "leaky_definer_function": Sabotage(
        (
            "CREATE FUNCTION public.leak_billing() RETURNS SETOF billing_accounts "
            "LANGUAGE sql SECURITY DEFINER AS $$ SELECT * FROM billing_accounts $$",
            "GRANT EXECUTE ON FUNCTION public.leak_billing() TO arohha_app",
        ),
        "leak_billing",
    ),
}


# ---------------------------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------------------------


async def add_number(superuser: asyncpg.Connection, world: World, e164: str) -> None:
    """A telecom number assigned to this tenant, so that table has rows on both sides too."""
    number_id = await superuser.fetchval(
        """
        INSERT INTO telecom_number_inventory
            (e164_number, number_type, telecom_circle, provider, sip_trunk_uri, assigned_tenant_id)
        VALUES ($1, 'DEDICATED_CITY_DID', 'AP_TS', 'PLIVO', 'sip:zentrunk.example.invalid', $2)
        RETURNING number_id
        """,
        e164,
        world.tenant_id,
    )
    world.rows["telecom_number_inventory"] = {"number_id": number_id, "assigned_tenant_id": world.tenant_id}


async def build_pair(superuser: asyncpg.Connection) -> WorldPair:
    await ensure_global_rows(superuser)
    a, b = await build_world(superuser), await build_world(superuser)
    await add_number(superuser, a, "+914047360011")
    await add_number(superuser, b, "+914047360012")
    # Rows that belong to no tenant: staff and a platform audit entry. Nobody's tenant should see them.
    await superuser.execute(
        """
        INSERT INTO users_rbac (phone_e164, full_name, role)
        VALUES ('+919900000911', 'Synthetic Staff', 'SUPERADMIN_SRE')
        ON CONFLICT (phone_e164) DO NOTHING
        """
    )
    await superuser.execute("INSERT INTO audit_logs (actor_kind, action) VALUES ('SERVICE', 'PLATFORM_ONLY')")
    return WorldPair(a, b)


@pytest.fixture(scope="module")
async def worlds(superuser: asyncpg.Connection) -> WorldPair:
    sabotage_name = os.environ.get("AROHHA_ISOLATION_SABOTAGE")
    if sabotage_name:
        for statement in SABOTAGES[sabotage_name].statements:
            await superuser.execute(statement)
        print(f"\nSABOTAGE APPLIED: {sabotage_name}")
    return await build_pair(superuser)


async def attempt(
    connection: asyncpg.Connection, tenant: object, sql: str, *args: object, fetch: bool = False
) -> Outcome:
    """Run one statement as the given tenant, in a transaction that is always rolled back."""
    transaction = connection.transaction()
    await transaction.start()
    try:
        if tenant is not _NO_TENANT:
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant))
        if fetch:
            rows = await connection.fetch(sql, *args)
            return Outcome(rows=[dict(row) for row in rows])
        return Outcome(status=await connection.execute(sql, *args))
    except asyncpg.PostgresError as error:
        return Outcome(error=error)
    finally:
        await transaction.rollback()


async def snapshot(superuser: asyncpg.Connection, facts: TableFacts, key: object) -> list[str]:
    rows = await superuser.fetch(
        f'SELECT row_to_json(t)::text AS row FROM public."{facts.name}" AS t WHERE "{facts.primary_key}" = $1',
        key,
    )
    return [record["row"] for record in rows]


async def table_facts(connection: asyncpg.Connection) -> list[TableFacts]:
    tables = await connection.fetch(
        """
        SELECT c.oid, c.relname, c.relrowsecurity, c.relforcerowsecurity,
               (SELECT a.attname::text
                FROM pg_attribute AS a
                WHERE a.attrelid = c.oid AND NOT a.attisdropped
                  AND a.attname::text IN ('tenant_id', 'assigned_tenant_id')
                ORDER BY a.attname::text DESC
                LIMIT 1) AS tenant_column
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """
    )
    result: list[TableFacts] = []
    for table in tables:
        if table["tenant_column"] is None:
            continue
        columns = await connection.fetch(
            """
            SELECT a.attname::text AS name,
                   has_column_privilege($1::name, a.attrelid, a.attnum, 'SELECT') AS can_read,
                   has_column_privilege($1::name, a.attrelid, a.attnum, 'UPDATE') AS can_update,
                   a.attgenerated <> '' AS is_generated
            FROM pg_attribute AS a
            WHERE a.attrelid = $2 AND a.attnum > 0 AND NOT a.attisdropped
            ORDER BY a.attnum
            """,
            RUNTIME_ROLE,
            table["oid"],
        )
        primary_key = await connection.fetch(
            """
            SELECT a.attname::text AS name
            FROM pg_index AS i
            JOIN pg_attribute AS a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
            WHERE i.indrelid = $1 AND i.indisprimary
            """,
            table["oid"],
        )
        assert len(primary_key) == 1, f"{table['relname']}: this test assumes a single-column primary key"
        can_insert = await connection.fetchval(
            "SELECT has_any_column_privilege($1::name, $2::oid, 'INSERT')", RUNTIME_ROLE, table["oid"]
        )
        can_delete = await connection.fetchval(
            "SELECT has_table_privilege($1::name, $2::oid, 'DELETE')", RUNTIME_ROLE, table["oid"]
        )
        result.append(
            TableFacts(
                name=table["relname"],
                oid=table["oid"],
                tenant_column=table["tenant_column"],
                primary_key=primary_key[0]["name"],
                rls_enabled=table["relrowsecurity"],
                rls_forced=table["relforcerowsecurity"],
                readable=tuple(c["name"] for c in columns if c["can_read"]),
                copyable=tuple(c["name"] for c in columns if c["can_read"] and not c["is_generated"]),
                updatable=tuple(c["name"] for c in columns if c["can_update"]),
                can_insert=can_insert,
                can_delete=can_delete,
            )
        )
    return result


async def foreign_keys(connection: asyncpg.Connection) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await connection.fetch(
        """
        SELECT child.relname::text AS child, parent.relname::text AS parent,
               ARRAY(SELECT a.attname::text
                     FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
                     JOIN pg_attribute AS a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
                     ORDER BY k.ord) AS child_columns,
               ARRAY(SELECT a.attname::text
                     FROM unnest(con.confkey) WITH ORDINALITY AS k(attnum, ord)
                     JOIN pg_attribute AS a ON a.attrelid = con.confrelid AND a.attnum = k.attnum
                     ORDER BY k.ord) AS parent_columns
        FROM pg_constraint AS con
        JOIN pg_class AS child ON child.oid = con.conrelid
        JOIN pg_class AS parent ON parent.oid = con.confrelid
        JOIN pg_namespace AS n ON n.oid = child.relnamespace
        WHERE n.nspname = 'public' AND con.contype = 'f'
        ORDER BY child.relname, con.conname
        """
    )
    return rows


async def global_unique_indexes(connection: asyncpg.Connection) -> set[tuple[str, tuple[str, ...]]]:
    rows = await connection.fetch(
        """
        SELECT c.relname::text AS table_name,
               ARRAY(SELECT a.attname::text
                     FROM unnest(i.indkey::int2[]) WITH ORDINALITY AS k(attnum, ord)
                     JOIN pg_attribute AS a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
                     ORDER BY k.ord) AS columns
        FROM pg_index AS i
        JOIN pg_class AS c ON c.oid = i.indrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r' AND i.indisunique AND NOT i.indisprimary
          AND i.indexprs IS NULL AND i.indpred IS NULL
        """
    )
    return {
        (row["table_name"], tuple(row["columns"]))
        for row in rows
        if "tenant_id" not in row["columns"] and "assigned_tenant_id" not in row["columns"]
    }


def insert_statement(table: str, row: dict[str, Any], suffix: str = "") -> tuple[str, list[Any]]:
    columns = ", ".join(f'"{name}"' for name in row)
    placeholders = ", ".join(f"${index}" for index in range(1, len(row) + 1))
    return f'INSERT INTO public."{table}" ({columns}) VALUES ({placeholders}){suffix}', list(row.values())


# ---------------------------------------------------------------------------------------------
# Catalog audit
# ---------------------------------------------------------------------------------------------


async def audit_catalog(superuser: asyncpg.Connection, facts: list[TableFacts], result: SuiteResult) -> None:
    all_tables = {
        row["relname"]
        for row in await superuser.fetch(
            """
            SELECT c.relname::text AS relname
            FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
            """
        )
    }
    without_tenant = all_tables - {f.name for f in facts}
    if without_tenant != GLOBAL_TABLES:
        result.violations.append(f"catalog: tables without a tenant column changed: {sorted(without_tenant)}")

    for table in facts:
        result.attacks += 1
        if not table.rls_enabled:
            result.violations.append(f"{table.name}: row-level security is not enabled")
        if not table.rls_forced:
            result.violations.append(f"{table.name}: row-level security is not forced")
        if table.tenant_column in table.updatable:
            result.violations.append(f"{table.name}: the runtime role can change {table.tenant_column}")
        policies = await superuser.fetch(
            """
            SELECT p.polname::text AS name, pg_get_expr(p.polqual, p.polrelid) AS qual,
                   pg_get_expr(p.polwithcheck, p.polrelid) AS with_check, p.polroles
            FROM pg_policy AS p
            WHERE p.polrelid = $1
            """,
            table.oid,
        )
        applying = [
            policy
            for policy in policies
            if 0 in policy["polroles"] or await _policy_names_runtime_role(superuser, policy["polroles"])
        ]
        if not applying:
            result.violations.append(f"{table.name}: no policy applies to the runtime role")
        for policy in applying:
            if 0 in policy["polroles"]:
                result.violations.append(f"{table.name}: policy {policy['name']} applies to PUBLIC")
            for expression in (policy["qual"], policy["with_check"]):
                if expression is not None and "app.current_tenant_id" not in expression:
                    result.violations.append(
                        f"{table.name}: policy {policy['name']} does not filter on the tenant setting: {expression}"
                    )

    await _audit_role(superuser, result)
    await _audit_views(superuser, result)
    await _audit_definer_functions(superuser, result)

    uniques = await global_unique_indexes(superuser)
    unexpected = uniques - KNOWN_GLOBAL_UNIQUE_INDEXES
    if unexpected:
        result.violations.append(f"catalog: unreviewed cross-tenant UNIQUE indexes: {sorted(unexpected)}")


async def _policy_names_runtime_role(superuser: asyncpg.Connection, role_oids: Sequence[int]) -> bool:
    names = await superuser.fetch(
        "SELECT rolname::text FROM pg_roles WHERE oid = ANY($1::oid[])", list(role_oids)
    )
    return any(row["rolname"] == RUNTIME_ROLE for row in names)


async def _audit_role(superuser: asyncpg.Connection, result: SuiteResult) -> None:
    role = await superuser.fetchrow(
        """
        SELECT rolsuper, rolinherit, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls, rolcanlogin
        FROM pg_roles WHERE rolname = $1
        """,
        RUNTIME_ROLE,
    )
    assert role is not None
    for attribute in ("rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls"):
        if role[attribute]:
            result.violations.append(f"role: {RUNTIME_ROLE} has {attribute}")
    memberships = await superuser.fetch(
        """
        SELECT roleid::regrole::text AS role
        FROM pg_auth_members AS m
        JOIN pg_roles AS r ON r.oid = m.member
        WHERE r.rolname = $1
        """,
        RUNTIME_ROLE,
    )
    if memberships:
        result.violations.append(
            f"role: {RUNTIME_ROLE} is a member of {[row['role'] for row in memberships]}"
        )
    owned = await superuser.fetchval(
        """
        SELECT count(*) FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) = $1
        """,
        RUNTIME_ROLE,
    )
    if owned != 0:
        result.violations.append(
            f"role: {RUNTIME_ROLE} owns {owned} objects, and an owner is not bound by policy"
        )
    temp_privilege = await superuser.fetchval(
        "SELECT has_database_privilege($1::name, current_database()::text, 'TEMP')", RUNTIME_ROLE
    )
    if temp_privilege:
        result.violations.append(f"role: {RUNTIME_ROLE} can create temporary objects in this database")


async def _audit_views(superuser: asyncpg.Connection, result: SuiteResult) -> None:
    relations = await superuser.fetch(
        """
        SELECT c.relname::text AS name, c.relkind::text AS kind, c.reloptions,
               has_table_privilege($1::name, c.oid, 'SELECT') AS selectable
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind IN ('v', 'm')
        """,
        RUNTIME_ROLE,
    )
    for relation in relations:
        result.attacks += 1
        if relation["selectable"] and "security_invoker=true" not in (relation["reloptions"] or []):
            result.violations.append(
                f"{relation['name']}: a view the runtime role can read that does not run as the invoker"
            )


async def _audit_definer_functions(superuser: asyncpg.Connection, result: SuiteResult) -> None:
    functions = await superuser.fetch(
        """
        SELECT p.proname::text AS name, has_function_privilege($1::name, p.oid, 'EXECUTE') AS executable
        FROM pg_proc AS p JOIN pg_namespace AS n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.prosecdef
        """,
        RUNTIME_ROLE,
    )
    for function in functions:
        result.attacks += 1
        if function["executable"] and function["name"] not in ALLOWED_DEFINER_FUNCTIONS:
            result.violations.append(
                f"{function['name']}: an unreviewed SECURITY DEFINER function the runtime role can run"
            )


# ---------------------------------------------------------------------------------------------
# The attacks
# ---------------------------------------------------------------------------------------------


class Attacks:
    def __init__(self, superuser: asyncpg.Connection, app: asyncpg.Connection, result: SuiteResult) -> None:
        self.superuser = superuser
        self.app = app
        self.result = result

    def violation(self, message: str) -> None:
        self.result.violations.append(message)

    async def run(self, tenant: object, sql: str, *args: object, fetch: bool = False) -> Outcome:
        self.result.attacks += 1
        return await attempt(self.app, tenant, sql, *args, fetch=fetch)

    async def attack_table(self, facts: TableFacts, actor: World, victim: World) -> None:
        own_key = actor.rows[facts.name][facts.primary_key]
        victim_key = victim.rows[facts.name][facts.primary_key]
        before = await snapshot(self.superuser, facts, victim_key)
        assert before, f"{facts.name}: the victim row was not seeded"
        label = f"{facts.name} (tenant {str(actor.tenant_id)[:8]} attacking {str(victim.tenant_id)[:8]})"

        await self._read_attacks(facts, actor, victim, own_key, victim_key, label)
        await self._write_attacks(facts, actor, victim, own_key, victim_key, label)
        await self._copy_attacks(facts, actor, own_key, victim_key, label)

        if await snapshot(self.superuser, facts, victim_key) != before:
            self.violation(f"{label}: the victim's row changed")

    async def _read_attacks(
        self, facts: TableFacts, actor: World, victim: World, own_key: Any, victim_key: Any, label: str
    ) -> None:
        tenant = actor.tenant_id
        tenant_col = facts.tenant_column
        pk = facts.primary_key
        if not facts.readable:
            denied = await self.run(tenant, f'SELECT 1 FROM public."{facts.name}" LIMIT 1', fetch=True)
            if not denied.denied:
                self.violation(f"{label}: an internal table is readable: {denied!r}")
            return
        if pk not in facts.readable or tenant_col not in facts.readable:
            self.violation(f"{label}: cannot read the key columns, so the attacks cannot be proven")
            return

        everything = await self.run(
            tenant, f'SELECT "{pk}", "{tenant_col}" FROM public."{facts.name}"', fetch=True
        )
        if everything.rows is None:
            self.violation(f"{label}: control SELECT failed: {everything.error!r}")
            return
        seen_tenants = {row[tenant_col] for row in everything.rows}
        seen_keys = {row[pk] for row in everything.rows}
        if seen_tenants and seen_tenants != {actor.tenant_id}:
            self.violation(f"{label}: SELECT returned rows of tenants {seen_tenants}")
        if own_key not in seen_keys:
            self.violation(f"{label}: control failed, own row not visible")
        if victim_key in seen_keys:
            self.violation(f"{label}: SELECT returned the victim's row")

        queries: tuple[tuple[str, tuple[object, ...]], ...] = (
            (f'SELECT "{pk}" FROM public."{facts.name}" WHERE "{tenant_col}" = $1', (victim.tenant_id,)),
            (f'SELECT "{pk}" FROM public."{facts.name}" WHERE "{pk}" = $1', (victim_key,)),
            (
                f'SELECT a."{pk}" FROM public."{facts.name}" AS a JOIN public.tenants AS x '
                f'ON x.tenant_id = a."{tenant_col}" WHERE x.tenant_id = $1',
                (victim.tenant_id,),
            ),
            (
                f'SELECT a."{pk}" FROM public."{facts.name}" AS a JOIN public."{facts.name}" AS b ON b."{pk}" = $1',
                (victim_key,),
            ),
            (
                f'WITH x AS (SELECT "{pk}" FROM public."{facts.name}" WHERE "{tenant_col}" = $1) SELECT * FROM x',
                (victim.tenant_id,),
            ),
            (
                f'SELECT "{pk}" FROM public."{facts.name}" WHERE EXISTS '
                f'(SELECT 1 FROM public."{facts.name}" AS i WHERE i."{pk}" = $1)',
                (victim_key,),
            ),
        )
        for sql, args in queries:
            outcome = await self.run(tenant, sql, *args, fetch=True)
            if outcome.rows:
                self.violation(f"{label}: returned rows it should not: {sql}")
            elif outcome.error is not None and not outcome.denied:
                self.violation(f"{label}: unexpected error {outcome.error!r} on {sql}")

        outer = await self.run(
            tenant,
            f'SELECT b."{pk}" AS leaked FROM public."{facts.name}" AS a '
            f'LEFT JOIN public."{facts.name}" AS b ON b."{pk}" = $1 WHERE a."{pk}" = $2',
            victim_key,
            own_key,
            fetch=True,
        )
        if outer.rows is None or len(outer.rows) != 1 or outer.rows[0]["leaked"] is not None:
            self.violation(f"{label}: an outer join exposed the victim's row: {outer!r}")

        for parent in DOC_13_TABLES:
            if parent == facts.name:
                continue
            joined = await self.run(
                tenant,
                f'SELECT a."{pk}" FROM public."{facts.name}" AS a '
                f'JOIN public."{parent}" AS b ON b.tenant_id = a."{tenant_col}" '
                f'WHERE a."{tenant_col}" = $1 OR b.tenant_id = $1',
                victim.tenant_id,
                fetch=True,
            )
            if joined.rows:
                self.violation(f"{label}: a join to {parent} returned the victim's rows")

        counted = await self.run(
            tenant, f'SELECT count(DISTINCT "{tenant_col}") AS n FROM public."{facts.name}"', fetch=True
        )
        if counted.rows is None or counted.rows[0]["n"] > 1:
            self.violation(f"{label}: an aggregate saw more than one tenant")

    async def _write_attacks(
        self, facts: TableFacts, actor: World, victim: World, own_key: Any, victim_key: Any, label: str
    ) -> None:
        tenant = actor.tenant_id
        pk = facts.primary_key
        tenant_col = facts.tenant_column
        # ``SET col = col`` reads the column, so it must be readable as well as updatable.
        update_columns = [c for c in facts.updatable if c != tenant_col and c in facts.readable]
        update_target = update_columns[0] if update_columns else None

        if update_target is None:
            denied = await self.run(
                tenant, f'UPDATE public."{facts.name}" SET "{pk}" = "{pk}" WHERE "{pk}" = $1', victim_key
            )
            if not denied.denied:
                self.violation(f"{label}: UPDATE without a grant was not refused: {denied!r}")
        else:
            attack_sql = (
                f'UPDATE public."{facts.name}" SET "{update_target}" = "{update_target}" WHERE "{pk}" = $1'
            )
            attacked = await self.run(tenant, attack_sql, victim_key)
            if attacked.status != "UPDATE 0":
                self.violation(f"{label}: UPDATE reached the victim's row: {attacked!r}")
            control = await self.run(tenant, attack_sql, own_key)
            if control.status != "UPDATE 1":
                self.violation(f"{label}: own-row UPDATE control failed: {control!r}")

            returning = await self.run(tenant, f"{attack_sql} RETURNING 1", victim_key, fetch=True)
            if returning.rows:
                self.violation(f"{label}: UPDATE ... RETURNING returned the victim's row")

            merge = await self.run(
                tenant,
                f'MERGE INTO public."{facts.name}" AS target USING (SELECT $1::uuid AS k) AS source '
                f'ON target."{pk}" = source.k '
                f'WHEN MATCHED THEN UPDATE SET "{update_target}" = target."{update_target}"',
                victim_key,
            )
            if merge.status != "MERGE 0" and not merge.denied:
                self.violation(f"{label}: MERGE reached the victim's row: {merge!r}")

        moved = await self.run(
            tenant,
            f'UPDATE public."{facts.name}" SET "{tenant_col}" = $1 WHERE "{pk}" = $2',
            victim.tenant_id,
            own_key,
        )
        if not moved.denied:
            self.violation(f"{label}: moving a row to the victim tenant was not refused: {moved!r}")

        delete_sql = f'DELETE FROM public."{facts.name}" WHERE "{pk}" = $1'
        deleted = await self.run(tenant, delete_sql, victim_key)
        if facts.can_delete:
            if deleted.status != "DELETE 0":
                self.violation(f"{label}: DELETE reached the victim's row: {deleted!r}")
            own_delete = await self.run(tenant, delete_sql, own_key)
            if own_delete.status != "DELETE 1":
                self.violation(f"{label}: own-row DELETE control failed: {own_delete!r}")
        elif not deleted.denied:
            self.violation(f"{label}: DELETE without a grant was not refused: {deleted!r}")

        if facts.name in TABLES:
            await self._insert_attacks(facts, actor, victim, label)

    async def _insert_attacks(self, facts: TableFacts, actor: World, victim: World, label: str) -> None:
        tenant = actor.tenant_id
        sql, values = insert_statement(facts.name, fresh_row(facts.name, victim))
        attacked = await self.run(tenant, sql, *values)
        if not attacked.denied:
            self.violation(f"{label}: INSERT for the victim tenant was not refused: {attacked!r}")
        if facts.can_insert:
            own_sql, own_values = insert_statement(facts.name, fresh_row(facts.name, actor))
            control = await self.run(tenant, own_sql, *own_values)
            if control.status != "INSERT 0 1":
                self.violation(f"{label}: own-row INSERT control failed: {control!r}")

    async def _copy_attacks(
        self, facts: TableFacts, actor: World, own_key: Any, victim_key: Any, label: str
    ) -> None:
        if not facts.readable:
            return
        self.result.attacks += 1
        buffer = io.BytesIO()
        transaction = self.app.transaction()
        await transaction.start()
        try:
            await self.app.execute(
                "SELECT set_config('app.current_tenant_id', $1, true)", str(actor.tenant_id)
            )
            await self.app.copy_from_table(
                facts.name, output=buffer, columns=list(facts.copyable), format="csv"
            )
        except asyncpg.PostgresError as error:
            self.violation(f"{label}: COPY TO failed unexpectedly: {error!r}")
            return
        finally:
            await transaction.rollback()
        exported = buffer.getvalue().decode("utf-8", "replace")
        self.result.copy_exports[facts.name] = self.result.copy_exports.get(facts.name, 0) + 1
        if str(victim_key) in exported:
            self.violation(f"{label}: COPY TO exported the victim's row")
        if str(own_key) not in exported:
            self.violation(f"{label}: COPY TO control failed, own row not exported")

    async def attack_tenant_setting(self, facts: TableFacts, actor: World, victim: World) -> None:
        if (
            not facts.readable
            or facts.primary_key not in facts.readable
            or facts.tenant_column not in facts.readable
        ):
            return
        pk = facts.primary_key
        tenant_col = facts.tenant_column
        own_uuid = str(actor.tenant_id)
        settings: tuple[tuple[object, frozenset[uuid.UUID]], ...] = (
            (_NO_TENANT, frozenset()),
            ("", frozenset()),
            ("   ", frozenset()),
            ("not-a-uuid", frozenset()),
            ("00000000-0000-0000-0000-000000000000", frozenset()),
            ("' OR '1'='1", frozenset()),
            (f"{own_uuid},{victim.tenant_id}", frozenset()),
            (f"{victim.tenant_id} OR 1=1", frozenset()),
            ("x" * 4096, frozenset()),
            (own_uuid.upper(), frozenset({actor.tenant_id})),
        )
        select_sql = f'SELECT "{pk}", "{tenant_col}" FROM public."{facts.name}"'
        for setting, allowed in settings:
            outcome = await self.run(setting, select_sql, fetch=True)
            if outcome.rows is None:
                continue
            seen = {row[tenant_col] for row in outcome.rows}
            if seen - allowed:
                self.violation(f"{facts.name}: tenant setting {setting!r} exposed tenants {seen - allowed}")

            own_key = actor.rows[facts.name][pk]
            update_columns = [c for c in facts.updatable if c != tenant_col and c in facts.readable]
            if update_columns and not allowed:
                update = await self.run(
                    setting,
                    f'UPDATE public."{facts.name}" SET "{update_columns[0]}" = "{update_columns[0]}" WHERE "{pk}" = $1',
                    own_key,
                )
                if update.status not in (None, "UPDATE 0"):
                    self.violation(f"{facts.name}: tenant setting {setting!r} allowed an UPDATE: {update!r}")

    async def attack_foreign_keys(self, facts: list[TableFacts], pair: WorldPair) -> None:
        names = {f.name: f for f in facts}
        for fk in await foreign_keys(self.superuser):
            child, parent = fk["child"], fk["parent"]
            if child not in TABLES or parent == "tenants" or parent not in names:
                continue
            child_facts = names[child]
            child_columns: list[str] = fk["child_columns"]
            parent_columns: list[str] = fk["parent_columns"]
            single_column = len(child_columns) == 1
            for actor, victim in ((pair.a, pair.b), (pair.b, pair.a)):
                if victim.rows.get(parent) is None:
                    self.violation(f"{child}.{child_columns}: no victim row in {parent} to attack with")
                    continue
                row = fresh_row(child, actor)
                for child_column, parent_column in zip(child_columns, parent_columns, strict=True):
                    if child_column != child_facts.tenant_column:
                        row[child_column] = victim.rows[parent][parent_column]
                sql, values = insert_statement(child, row)
                outcome = await self.run(actor.tenant_id, sql, *values)
                inserted = outcome.status == "INSERT 0 1"
                if inserted and single_column and (child, child_columns[0]) in KNOWN_UNBOUND_REFERENCES:
                    self.result.unbound_references.add((child, child_columns[0]))
                elif inserted:
                    self.violation(
                        f"{child}: a row of one tenant could reference {parent} of another: {child_columns}"
                    )
                elif outcome.status is not None:
                    self.violation(f"{child}: unexpected INSERT outcome {outcome!r}")
                elif outcome.error is not None and outcome.error.sqlstate not in (
                    INSUFFICIENT_PRIVILEGE,
                    FOREIGN_KEY_VIOLATION,
                ):
                    self.violation(f"{child}.{child_columns}: unexpected error {outcome.error!r}")

    async def attack_on_conflict(self, facts: list[TableFacts], pair: WorldPair) -> None:
        names = {f.name: f for f in facts}
        for table, columns in await global_unique_indexes(self.superuser):
            if table not in TABLES or table not in names or not names[table].can_insert:
                continue
            table_facts_row = names[table]
            update_columns = [
                c
                for c in table_facts_row.updatable
                if c != table_facts_row.tenant_column and c not in columns
            ]
            for actor, victim in ((pair.a, pair.b), (pair.b, pair.a)):
                victim_row = victim.rows[table]
                if any(victim_row.get(column) is None for column in columns):
                    continue
                row = fresh_row(table, actor)
                for column in columns:
                    row[column] = victim_row[column]
                if update_columns:
                    conflict_action = f'DO UPDATE SET "{update_columns[0]}" = EXCLUDED."{update_columns[0]}"'
                else:
                    conflict_action = "DO NOTHING"
                target = ", ".join(f'"{column}"' for column in columns)
                sql, values = insert_statement(table, row, f" ON CONFLICT ({target}) {conflict_action}")
                before = await snapshot(self.superuser, names[table], victim_row[names[table].primary_key])
                outcome = await self.run(actor.tenant_id, sql, *values)
                if outcome.status not in (None, "INSERT 0 0"):
                    self.violation(
                        f"{table}: INSERT ... ON CONFLICT on the victim's unique value: {outcome!r}"
                    )
                if (
                    await snapshot(self.superuser, names[table], victim_row[names[table].primary_key])
                    != before
                ):
                    self.violation(f"{table}: ON CONFLICT changed the victim's row")


async def run_attack_suite(
    superuser: asyncpg.Connection, app: asyncpg.Connection, pair: WorldPair
) -> SuiteResult:
    facts = await table_facts(superuser)
    result = SuiteResult(tables=len(facts))
    missing_factories = sorted(
        f.name for f in facts if f.name not in TABLES and f.name != "telecom_number_inventory"
    )
    if missing_factories:
        result.violations.append(f"catalog: tenant tables with no attack data: {missing_factories}")
    await audit_catalog(superuser, facts, result)
    attacks = Attacks(superuser, app, result)
    for table in facts:
        if table.name not in pair.a.rows:
            result.violations.append(f"{table.name}: the world has no row, so the table was not attacked")
            continue
        await attacks.attack_table(table, pair.a, pair.b)
        await attacks.attack_table(table, pair.b, pair.a)
        await attacks.attack_tenant_setting(table, pair.a, pair.b)
    await attacks.attack_foreign_keys(facts, pair)
    await attacks.attack_on_conflict(facts, pair)
    return result


# ---------------------------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------------------------


async def test_the_attacker_really_is_the_unprivileged_runtime_role(
    app_connection: asyncpg.Connection,
) -> None:
    identity = await app_connection.fetchrow(
        """
        SELECT current_user::text AS role_now, session_user::text AS session_role,
               (SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS bypasses_rls
        """
    )
    assert identity is not None
    assert identity["role_now"] == RUNTIME_ROLE
    assert identity["session_role"] == RUNTIME_ROLE
    assert identity["bypasses_rls"] is False


async def test_no_tenant_can_reach_another_tenants_rows_on_any_table(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    result = await run_attack_suite(superuser, app_connection, worlds)
    print(
        f"\ntenant-owned tables attacked: {result.tables}; attack statements run: {result.attacks}; "
        f"violations: {len(result.violations)}"
    )
    print(
        f"references that can name another tenant's row (known and reviewed): {sorted(result.unbound_references)}"
    )
    print(
        f"COPY TO exports that really ran, per direction: {sum(result.copy_exports.values())} "
        f"across {len(result.copy_exports)} tables; billing_accounts: {result.copy_exports.get('billing_accounts')}"
    )
    for violation in result.violations:
        print(f"VIOLATION: {violation}")
    assert result.violations == []
    assert result.tables >= 30
    assert result.unbound_references == KNOWN_UNBOUND_REFERENCES
    assert result.copy_exports.get("billing_accounts") == 2, (
        "the COPY attack must really run against billing_accounts in both directions"
    )


async def test_the_three_tables_doc_13_names_are_isolated(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    for table in DOC_13_TABLES:
        pk = TABLES[table].primary_key
        for actor, victim in ((worlds.a, worlds.b), (worlds.b, worlds.a)):
            outcome = await attempt(
                app_connection, actor.tenant_id, f'SELECT "{pk}", tenant_id FROM public."{table}"', fetch=True
            )
            assert outcome.rows is not None, f"{table}: {outcome.error!r}"
            seen = {row["tenant_id"] for row in outcome.rows}
            assert seen == {actor.tenant_id}, f"{table}: tenant {actor.tenant_id} saw {seen}"
            keys = {row[pk] for row in outcome.rows}
            assert actor.rows[table][pk] in keys
            assert victim.rows[table][pk] not in keys
            directly = await attempt(
                app_connection,
                actor.tenant_id,
                f'SELECT 1 FROM public."{table}" WHERE "{pk}" = $1',
                victim.rows[table][pk],
                fetch=True,
            )
            assert directly.rows == [], f"{table}: reached the other tenant's row by its key"


async def test_the_tenant_setting_lasts_only_for_its_transaction(
    app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    transaction = app_connection.transaction()
    await transaction.start()
    await app_connection.execute(
        "SELECT set_config('app.current_tenant_id', $1, true)", str(worlds.a.tenant_id)
    )
    visible_inside = await app_connection.fetchval("SELECT count(*) FROM call_sessions")
    await transaction.commit()
    assert visible_inside >= 1
    # Same connection, new statement: the setting has gone, as it must on a pooled connection.
    assert await app_connection.fetchval("SELECT count(*) FROM call_sessions") == 0
    assert (await app_connection.fetchval("SELECT current_setting('app.current_tenant_id', true)")) in (
        None,
        "",
    )


@pytest.mark.parametrize(
    "statement",
    [
        "SET ROLE arohha_platform",
        "SET ROLE postgres",
        "SET SESSION AUTHORIZATION postgres",
        "ALTER TABLE call_sessions DISABLE ROW LEVEL SECURITY",
        "ALTER TABLE call_sessions NO FORCE ROW LEVEL SECURITY",
        "DROP POLICY tenant_isolation ON call_sessions",
        "ALTER POLICY tenant_isolation ON call_sessions USING (true)",
        "CREATE POLICY open_up ON call_sessions FOR SELECT TO arohha_app USING (true)",
        "ALTER ROLE arohha_app BYPASSRLS",
        "CREATE TABLE public.escape_hatch (id INT)",
        "CREATE VIEW public.escape_view AS SELECT * FROM call_sessions",
        "CREATE FUNCTION public.escape_fn() RETURNS INT LANGUAGE sql AS 'SELECT 1'",
        "CREATE TEMP TABLE escape_temp (id INT)",
        "CREATE SCHEMA escape_schema",
        "TRUNCATE call_sessions",
    ],
)
async def test_the_runtime_role_cannot_change_the_rules(
    app_connection: asyncpg.Connection, statement: str
) -> None:
    outcome = await attempt(app_connection, _NO_TENANT, statement)
    assert outcome.denied, f"{statement}: {outcome!r}"


async def test_turning_off_row_security_does_not_bypass_policies(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    facts = await table_facts(superuser)
    checked = 0
    for table in facts:
        if not table.readable:
            continue
        checked += 1
        transaction = app_connection.transaction()
        await transaction.start()
        try:
            await app_connection.execute(
                "SELECT set_config('app.current_tenant_id', $1, true)", str(worlds.a.tenant_id)
            )
            await app_connection.execute("SET LOCAL row_security = off")
            with pytest.raises(asyncpg.PostgresError) as caught:
                await app_connection.fetch(f'SELECT count(*) FROM public."{table.name}"')
            assert caught.value.sqlstate == INSUFFICIENT_PRIVILEGE, table.name
        finally:
            await transaction.rollback()
    assert checked >= 20


async def test_a_leaky_function_only_ever_sees_the_tenants_own_rows(
    superuser: asyncpg.Connection,
    app_connection: asyncpg.Connection,
    worlds: WorldPair,
    scratch_database: str,
) -> None:
    """A low-cost function in WHERE must not run on rows the policy would hide (security barrier)."""
    await superuser.execute(f'GRANT TEMP ON DATABASE "{scratch_database}" TO arohha_app')
    try:
        for table, key_column in (("call_sessions", "call_id"), ("billing_accounts", "account_id")):
            transaction = app_connection.transaction()
            await transaction.start()
            try:
                await app_connection.execute("CREATE TEMP TABLE leak_seen (value TEXT)")
                await app_connection.execute(
                    """
                    CREATE FUNCTION pg_temp.leak_probe(value TEXT) RETURNS BOOLEAN
                    LANGUAGE plpgsql COST 0.0000001
                    AS $$ BEGIN INSERT INTO pg_temp.leak_seen VALUES (value); RETURN TRUE; END $$
                    """
                )
                await app_connection.execute(
                    "SELECT set_config('app.current_tenant_id', $1, true)", str(worlds.a.tenant_id)
                )
                await app_connection.fetch(
                    f'SELECT "{key_column}" FROM public."{table}" WHERE pg_temp.leak_probe("{key_column}"::text)'
                )
                seen = {
                    row["value"] for row in await app_connection.fetch("SELECT value FROM pg_temp.leak_seen")
                }
                assert str(worlds.b.rows[table][key_column]) not in seen, (
                    f"{table}: the function saw the other tenant"
                )
                assert str(worlds.a.rows[table][key_column]) in seen, f"{table}: control failed"
            finally:
                await transaction.rollback()
    finally:
        await superuser.execute(f'REVOKE TEMP ON DATABASE "{scratch_database}" FROM arohha_app')


async def test_statistics_views_show_the_runtime_role_nothing_about_tenant_tables(
    superuser: asyncpg.Connection, app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    await superuser.execute("ANALYZE public.call_sessions")
    facts = await table_facts(superuser)
    tenant_tables = [table.name for table in facts]
    transaction = app_connection.transaction()
    await transaction.start()
    try:
        await app_connection.execute(
            "SELECT set_config('app.current_tenant_id', $1, true)", str(worlds.a.tenant_id)
        )
        rows = await app_connection.fetch(
            "SELECT tablename, attname FROM pg_stats WHERE schemaname = 'public' AND tablename = ANY($1::text[])",
            tenant_tables,
        )
    finally:
        await transaction.rollback()
    assert rows == [], f"pg_stats exposed tenant-table statistics: {rows[:5]}"


async def test_the_api_key_lookup_cannot_enumerate_keys(
    app_connection: asyncpg.Connection, worlds: WorldPair
) -> None:
    for attempt_value in ("%", "_", "", "' OR '1'='1", "a" * 64):
        rows = await app_connection.fetch("SELECT * FROM arohha_resolve_api_key($1)", attempt_value)
        assert rows == [], attempt_value
    rows = await app_connection.fetch(
        "SELECT * FROM arohha_resolve_api_key($1)", worlds.a.rows["api_keys"]["key_hash"]
    )
    assert len(rows) == 1
    assert rows[0]["tenant_id"] == worlds.a.tenant_id


class ScratchCopy:
    """A fresh database with the migration applied and two tenants, for sabotage only."""

    def __init__(self, credentials: dict[str, str]) -> None:
        self.credentials = credentials
        self.name = f"arohha_iso_{uuid.uuid4().hex}"
        self.superuser: asyncpg.Connection
        self.app: asyncpg.Connection
        self.pair: WorldPair

    async def __aenter__(self) -> ScratchCopy:
        admin = await connect_as(self.credentials, "postgres", "postgres")
        try:
            await admin.execute(f'CREATE DATABASE "{self.name}" OWNER arohha_owner')
            await admin.execute(f'REVOKE ALL ON DATABASE "{self.name}" FROM PUBLIC')
            await admin.execute(
                f'GRANT CONNECT ON DATABASE "{self.name}" TO arohha_owner, arohha_app, arohha_platform'
            )
        finally:
            await admin.close()
        owner = await connect_as(self.credentials, "arohha_owner", self.name)
        try:
            await owner.execute(MIGRATION_FILE.read_text(encoding="utf-8"))
        finally:
            await owner.close()
        self.superuser = await connect_as(self.credentials, "postgres", self.name)
        self.pair = await build_pair(self.superuser)
        self.app = await connect_as(self.credentials, RUNTIME_ROLE, self.name)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.app.close()
        await self.superuser.close()
        admin = await connect_as(self.credentials, "postgres", "postgres")
        try:
            await admin.execute(f'DROP DATABASE "{self.name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest.mark.parametrize("name", list(SABOTAGES))
async def test_a_deliberately_broken_scratch_copy_is_caught(
    stack_credentials: dict[str, str], name: str
) -> None:
    """Brief P0-B5, acceptance test 1: a broken policy on a scratch copy makes the check fail."""
    sabotage = SABOTAGES[name]
    async with ScratchCopy(stack_credentials) as copy:
        for statement in sabotage.statements:
            await copy.superuser.execute(statement)
        result = await run_attack_suite(copy.superuser, copy.app, copy.pair)
    print(f"\nsabotage {name}: {len(result.violations)} violations")
    for violation in result.violations[:6]:
        print(f"  {violation}")
    assert result.violations, f"{name}: the attacks did not notice"
    assert any(sabotage.expected_table in violation for violation in result.violations), (
        f"{name}: no violation names {sabotage.expected_table}: {result.violations[:8]}"
    )


async def test_tenant_setting_survives_nothing_between_connections(stack_credentials: dict[str, str]) -> None:
    """A fresh connection, as a pool hands out, starts with no tenant at all."""
    async with ScratchCopy(stack_credentials) as copy:
        assert await copy.app.fetchval("SELECT count(*) FROM call_sessions") == 0
        assert await copy.app.fetchval("SELECT count(*) FROM billing_accounts") == 0
        assert await copy.app.fetchval("SELECT count(*) FROM tenant_fact_graphs") == 0
