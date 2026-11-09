"""P0-B2 acceptance test 2: a catalog test that fails if tenant isolation is incomplete."""

from __future__ import annotations

import re

import asyncpg
import pytest

pytestmark = pytest.mark.stack

POLICY_EXPRESSION = re.compile(
    r"NULLIF\(current_setting\('app\.current_tenant_id'.*true\), ''::text\)\)::uuid"
)


async def tenant_owned_tables(superuser: asyncpg.Connection) -> list[asyncpg.Record]:
    rows: list[asyncpg.Record] = await superuser.fetch(
        """
        SELECT c.oid, c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public'
          AND c.relkind = 'r'
          AND EXISTS (
              SELECT 1 FROM pg_attribute AS a
              WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped
          )
        ORDER BY c.relname
        """
    )
    return rows


async def test_every_table_with_tenant_id_has_rls_enabled_forced_and_a_policy(
    superuser: asyncpg.Connection,
) -> None:
    rows = await tenant_owned_tables(superuser)
    assert len(rows) == 30, [row["relname"] for row in rows]

    problems: list[str] = []
    for row in rows:
        if not row["relrowsecurity"]:
            problems.append(f"{row['relname']}: RLS not enabled")
        if not row["relforcerowsecurity"]:
            problems.append(f"{row['relname']}: RLS not forced")
        policies = await superuser.fetch(
            "SELECT qual, cmd, roles FROM pg_policies WHERE tablename = $1", row["relname"]
        )
        tenant_policies = [
            policy
            for policy in policies
            if "arohha_app" in policy["roles"] and policy["qual"] and POLICY_EXPRESSION.search(policy["qual"])
        ]
        if not tenant_policies:
            problems.append(f"{row['relname']}: no arohha_app policy using the tenant setting")
    print(f"\ntenant-owned tables checked: {len(rows)}, problems: {len(problems)}")
    assert problems == []


async def test_special_tables_have_stated_rules(superuser: asyncpg.Connection) -> None:
    rows = await superuser.fetch(
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class AS c
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relname IN ('tenants', 'telecom_number_inventory', 'voice_model_registry')
        """
    )
    assert len(rows) == 3
    for row in rows:
        assert row["relrowsecurity"], row["relname"]
        assert row["relforcerowsecurity"], row["relname"]
        policies = await superuser.fetchval(
            "SELECT count(*) FROM pg_policies WHERE tablename = $1", row["relname"]
        )
        assert policies >= 2, row["relname"]


async def test_no_policy_lets_arohha_app_past_the_tenant_setting(superuser: asyncpg.Connection) -> None:
    """Any policy that names arohha_app must filter on the tenant setting (or a stated exception)."""
    policies = await superuser.fetch(
        "SELECT tablename, policyname, qual, with_check FROM pg_policies WHERE 'arohha_app' = ANY (roles)"
    )
    problems: list[str] = []
    for policy in policies:
        qual = policy["qual"] or ""
        if "current_setting" not in qual:
            problems.append(f"{policy['tablename']}.{policy['policyname']}: {qual}")
    assert problems == []
