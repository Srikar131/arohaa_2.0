"""Versions of a business's Fact-Graph: read the live one, add the next one.

Every function runs on a connection that is already inside a transaction and the tenant's
row-level-security scope, as the tenant-scoped runtime role. A call loads whichever version is
ACTIVE when it starts, so a new ACTIVE version reaches the next call and no call in progress.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from fact_builder import CompiledFactBundle

_JSON_COLUMNS = (
    "canonical_json",
    "entity_price_map",
    "policy_claim_map",
    "hours_map",
    "fact_map",
    "item_lexicon",
)


async def lock_fact_graphs(connection: Any, tenant_id: uuid.UUID) -> None:
    """Hold the tenant's Fact-Graph lock to the end of the transaction.

    Two writers that each read the ACTIVE version and then add the next would otherwise lose
    one of the two changes, or collide on the version number.
    """
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"arohha:fact_graph:{tenant_id}"
    )


async def active_fact_graph(connection: Any, tenant_id: uuid.UUID) -> dict[str, Any] | None:
    """The ACTIVE version's columns with their JSON decoded, or None when there is none."""
    row = await connection.fetchrow(
        """
        SELECT fact_graph_id, version_number, canonical_json, compiled_prompt_prefix,
               entity_price_map, policy_claim_map, hours_map, fact_map, item_lexicon,
               strict_bargaining_policy, max_discount_pct
        FROM tenant_fact_graphs
        WHERE tenant_id = $1 AND status = 'ACTIVE'
        """,
        tenant_id,
    )
    if row is None:
        return None
    graph = dict(row)
    for column in _JSON_COLUMNS:
        value = graph[column]
        graph[column] = json.loads(value) if isinstance(value, str) else value
    return graph


async def insert_fact_graph_version(
    connection: Any, tenant_id: uuid.UUID, bundle: CompiledFactBundle, *, activate: bool
) -> Any:
    """Add the next version. When ``activate`` is set it replaces the ACTIVE one, which is archived."""
    if activate:
        await connection.execute(
            "UPDATE tenant_fact_graphs SET status = 'ARCHIVED' WHERE tenant_id = $1 AND status = 'ACTIVE'",
            tenant_id,
        )
    next_version = await connection.fetchval(
        "SELECT COALESCE(MAX(version_number), 0) + 1 FROM tenant_fact_graphs WHERE tenant_id = $1",
        tenant_id,
    )
    return await connection.fetchrow(
        """
        INSERT INTO tenant_fact_graphs (tenant_id, version_number, status, canonical_json,
            compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map,
            fact_map, item_lexicon, strict_bargaining_policy, max_discount_pct)
        VALUES ($1, $2, $3, $4::jsonb, $5, $6::jsonb, $7::jsonb, $8::jsonb,
            $9::jsonb, $10::jsonb, $11, $12)
        RETURNING fact_graph_id, version_number, status, entity_price_map,
            hours_map, fact_map, strict_bargaining_policy, max_discount_pct, created_at
        """,
        tenant_id,
        int(next_version),
        "ACTIVE" if activate else "PREFLIGHT_VERIFIED",
        json.dumps(bundle.canonical_json),
        bundle.compiled_prompt_prefix,
        json.dumps(bundle.entity_price_map),
        json.dumps(bundle.policy_claim_map),
        json.dumps(bundle.hours_map),
        json.dumps(bundle.fact_map),
        json.dumps(bundle.item_lexicon),
        bundle.bargaining_policy,
        bundle.max_discount_pct,
    )
