"""Loads a tenant's hand-written fact list and makes it the tenant's active version.

    python load_fact_list.py ../../tenants/arohha/facts.toml --check
    python load_fact_list.py ../../tenants/arohha/facts.toml

`--check` compiles the file and prints what would be stored, without a database.

Without it the script needs DATABASE_URL (the `arohha_app` role, which writes the version)
and BILLING_DATABASE_URL (the `arohha_platform` role, which alone can find or create a
tenant). The first load for a tenant creates its row, and needs TENANT_OWNER_MOBILE_E164
and TENANT_FALLBACK_HUMAN_E164 for it. Loading an unchanged file
again does nothing. A changed file becomes a new version, and the previous one is archived
in the same transaction, so a call always finds exactly one active version.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import asyncpg
from pipeline.fact_list import CompiledFactList, FactListError, read_fact_list
from pipeline.zero_guess_verifier import CompiledMaps


class LoadError(RuntimeError):
    """The fact list is valid but could not be stored."""


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise LoadError(f"{name} is not set")
    return value


def _read_env_file(path: Path) -> None:
    """Add KEY=value lines to the environment. A variable that is already set wins."""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


async def _tenant_id(compiled: CompiledFactList) -> uuid.UUID:
    """Find the tenant by slug, creating its row on the first load."""
    connection = await asyncpg.connect(_required_env("BILLING_DATABASE_URL"), timeout=15)
    try:
        found = await connection.fetchval(
            "SELECT tenant_id FROM tenants WHERE slug = $1", compiled.tenant.slug
        )
        if found is not None:
            return uuid.UUID(str(found))
        created = await connection.fetchval(
            """
            INSERT INTO tenants (slug, legal_business_name, spoken_brand_name, industry_vertical,
                                 owner_mobile_e164, fallback_human_e164)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING tenant_id
            """,
            compiled.tenant.slug,
            compiled.tenant.legal_business_name,
            compiled.tenant.spoken_brand_name,
            compiled.tenant.industry_vertical,
            _required_env("TENANT_OWNER_MOBILE_E164"),
            _required_env("TENANT_FALLBACK_HUMAN_E164"),
        )
        print(f"created tenant {compiled.tenant.slug}")
        return uuid.UUID(str(created))
    finally:
        await connection.close()


async def store(compiled: CompiledFactList) -> tuple[uuid.UUID, int, bool]:
    """Store the fact list as the tenant's active version.

    Returns the fact_graph_id, its version number, and whether a new version was written.
    """
    connection = await asyncpg.connect(_required_env("DATABASE_URL"), timeout=15)
    try:
        tenant_id = await _tenant_id(compiled)

        async with connection.transaction():
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            # One loader at a time per tenant, so two runs cannot both pick the same version.
            await connection.execute("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", str(tenant_id))
            active = await connection.fetchrow(
                """
                SELECT fact_graph_id, version_number, canonical_json, fact_map, compiled_prompt_prefix
                FROM tenant_fact_graphs WHERE status = 'ACTIVE'
                """
            )
            if (
                active is not None
                and json.loads(active["canonical_json"]) == compiled.canonical_json
                and json.loads(active["fact_map"]) == compiled.fact_map
                and active["compiled_prompt_prefix"] == compiled.prompt_prefix
            ):
                return uuid.UUID(str(active["fact_graph_id"])), int(active["version_number"]), False

            latest = await connection.fetchval("SELECT max(version_number) FROM tenant_fact_graphs")
            version = int(latest or 0) + 1
            fact_graph_id = uuid.uuid4()
            await connection.execute(
                "UPDATE tenant_fact_graphs SET status = 'ARCHIVED' WHERE status = 'ACTIVE'"
            )
            await connection.execute(
                """
                INSERT INTO tenant_fact_graphs (
                    fact_graph_id, tenant_id, version_number, status, canonical_json,
                    compiled_prompt_prefix, llm_cache_status, entity_price_map, policy_claim_map,
                    hours_map, fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct)
                VALUES ($1, $2, $3, 'ACTIVE', $4::jsonb, $5, 'IMPLICIT_ONLY', $6::jsonb, $7::jsonb,
                        $8::jsonb, $9::jsonb, $10::jsonb, $11, $12)
                """,
                fact_graph_id,
                tenant_id,
                version,
                _json(compiled.canonical_json),
                compiled.prompt_prefix,
                _json(compiled.entity_price_map),
                _json(compiled.policy_claim_map),
                _json(compiled.hours_map),
                _json(compiled.fact_map),
                _json(compiled.item_lexicon),
                compiled.bargaining_policy,
                compiled.max_discount_pct,
            )
            # Read the row back the way a call will, and refuse to commit what the verifier rejects.
            await load_active_maps(connection)
            return fact_graph_id, version, True
    finally:
        await connection.close()


async def load_active_maps(connection: asyncpg.Connection) -> CompiledMaps:
    """The active version's maps for the tenant set on this connection's transaction."""
    row = await connection.fetchrow(
        """
        SELECT fact_graph_id, version_number, strict_bargaining_policy, entity_price_map,
               policy_claim_map, hours_map, fact_map, item_lexicon
        FROM tenant_fact_graphs WHERE status = 'ACTIVE'
        """
    )
    if row is None:
        raise LoadError("the tenant has no active fact list")
    return CompiledMaps.from_dict(
        {
            "fact_graph_id": str(row["fact_graph_id"]),
            "version_number": row["version_number"],
            "bargaining_policy": row["strict_bargaining_policy"],
            "entity_price_map": json.loads(row["entity_price_map"]),
            "policy_claim_map": json.loads(row["policy_claim_map"]),
            "hours_map": json.loads(row["hours_map"]),
            "fact_map": json.loads(row["fact_map"]),
            "item_lexicon": json.loads(row["item_lexicon"]),
        }
    )


def _summary(compiled: CompiledFactList) -> str:
    policies = [key for key in compiled.policy_claim_map if key != "max_discount_pct"]
    return (
        f"tenant {compiled.tenant.slug}: {len(compiled.entity_price_map)} priced items, "
        f"{len(policies)} policies, {len(compiled.fact_map)} other facts"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load a tenant's fact list.")
    parser.add_argument("path", type=Path, help="the fact list TOML file")
    parser.add_argument("--check", action="store_true", help="compile and print, without a database")
    parser.add_argument("--env-file", type=Path, help="read missing settings from this KEY=value file")
    arguments = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    try:
        compiled = read_fact_list(arguments.path)
    except FactListError as error:
        print("the fact list was not loaded:", file=sys.stderr)
        for problem in error.problems:
            print(f"  {problem}", file=sys.stderr)
        return 1

    print(_summary(compiled))
    if arguments.check:
        print(json.dumps(compiled.maps_document(str(uuid.UUID(int=0)), 1), ensure_ascii=False, indent=2))
        print(compiled.prompt_prefix, end="")
        return 0

    try:
        if arguments.env_file is not None:
            _read_env_file(arguments.env_file)
        fact_graph_id, version, written = asyncio.run(store(compiled))
    except (LoadError, asyncpg.PostgresError, OSError) as error:
        print(f"the fact list was not loaded: {error}", file=sys.stderr)
        return 1
    state = "is now active" if written else "is unchanged and still active"
    print(f"version {version} ({fact_graph_id}) {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
