"""Reads a tenant's active fact list from the database at the start of a call."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from typing import Any

import asyncpg
from pipeline.answer_templates import TemplateData
from voice_loop import TenantFacts


class TenantFactsError(RuntimeError):
    """The tenant cannot take a call: it does not exist or has no active fact list."""


def tenant_facts(
    slug: str,
    tenant_id: uuid.UUID | None,
    maps_document: Mapping[str, Any],
    canonical_json: Mapping[str, Any],
    prompt_prefix: str,
    *,
    industry_vertical: str = "GENERAL",
    phoneme_lexicon: tuple[tuple[str, str, str], ...] = (),
) -> TenantFacts:
    """Build the call's view of a fact list from its stored columns."""
    identity = canonical_json["business_identity"]
    return TenantFacts(
        slug=slug,
        tenant_id=tenant_id,
        data=TemplateData.from_document(maps_document),
        prompt_prefix=prompt_prefix,
        brand=str(identity["spoken_brand_name"]),
        persona=str(identity["ai_persona_name"]),
        primary_language=str(identity["primary_language"]),
        fact_graph_id=uuid.UUID(str(maps_document["fact_graph_id"])) if tenant_id is not None else None,
        industry_vertical=str(identity.get("category") or industry_vertical),
        phoneme_lexicon=phoneme_lexicon,
    )


async def load_tenant_facts(slug: str, database_url: str, billing_database_url: str) -> TenantFacts:
    """The active version for ``slug``.

    Only the platform role can look a tenant up by its slug. The fact list itself is read as
    the application role, inside the tenant's row-level-security scope.
    """
    platform = await asyncpg.connect(billing_database_url, timeout=10)
    try:
        tenant_row = await platform.fetchrow(
            "SELECT tenant_id, industry_vertical FROM tenants WHERE slug = $1 AND pii_erased_at IS NULL",
            slug,
        )
    finally:
        await platform.close()
    if tenant_row is None:
        raise TenantFactsError(f"there is no tenant {slug!r}")
    tenant_id = uuid.UUID(str(tenant_row["tenant_id"]))
    vertical = str(tenant_row["industry_vertical"] or "GENERAL")

    connection = await asyncpg.connect(database_url, timeout=10)
    try:
        async with connection.transaction():
            await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            row = await connection.fetchrow(
                """
                SELECT fact_graph_id, version_number, strict_bargaining_policy, canonical_json,
                       compiled_prompt_prefix, entity_price_map, policy_claim_map, hours_map,
                       fact_map, item_lexicon
                FROM tenant_fact_graphs WHERE status = 'ACTIVE'
                """
            )
            lexicon_rows = await connection.fetch(
                """
                SELECT raw_word_or_phrase, language_code, ipa_or_phonetic_override
                FROM tenant_phoneme_lexicons
                WHERE is_active
                """
            )
    finally:
        await connection.close()
    if row is None:
        raise TenantFactsError(f"tenant {slug!r} has no active fact list")
    phoneme_lexicon = tuple(
        (
            str(item["raw_word_or_phrase"]),
            str(item["language_code"]),
            str(item["ipa_or_phonetic_override"]),
        )
        for item in lexicon_rows
    )
    document = {
        "fact_graph_id": str(row["fact_graph_id"]),
        "version_number": row["version_number"],
        "bargaining_policy": row["strict_bargaining_policy"],
        "entity_price_map": json.loads(row["entity_price_map"]),
        "policy_claim_map": json.loads(row["policy_claim_map"]),
        "hours_map": json.loads(row["hours_map"]),
        "fact_map": json.loads(row["fact_map"]),
        "item_lexicon": json.loads(row["item_lexicon"]),
    }
    return tenant_facts(
        slug,
        tenant_id,
        document,
        json.loads(row["canonical_json"]),
        str(row["compiled_prompt_prefix"]),
        industry_vertical=vertical,
        phoneme_lexicon=phoneme_lexicon,
    )
