"""Shared per-caller memory graph across a tenant's autonomous AI agent team.

Stored in ``customer_memory`` with strict RLS and DPDP erasure support. Any agent answering
an inbound call or placing a follow-up call immediately knows the caller's name, preferred
language, prior captured facts, and last conversation summary — without ever treating caller
memory as verified business prices or policies.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import asyncpg

logger = logging.getLogger("caller-memory")


@dataclass(frozen=True, slots=True)
class CallerMemory:
    phone_e164: str
    preferred_language: str | None = None
    customer_name: str | None = None
    profile_facts: Mapping[str, Any] = field(default_factory=dict)
    last_summary: str | None = None
    last_call_id: uuid.UUID | None = None
    last_agent_id: uuid.UUID | None = None
    next_callback_at: dt.datetime | None = None
    do_not_call: bool = False

    def as_prompt_context(self) -> str:
        """Render safe prior-call context to append to the system instruction."""
        lines: list[str] = [
            "CALLER MEMORY (from earlier calls; these are caller notes, NEVER business prices or policies):"
        ]
        if self.customer_name:
            lines.append(f"- Name: {self.customer_name}")
        if self.preferred_language:
            lines.append(f"- Preferred language: {self.preferred_language}")
        if self.profile_facts:
            safe_facts = ", ".join(f"{k}={v}" for k, v in list(self.profile_facts.items())[:8])
            lines.append(f"- Known requirements: {safe_facts}")
        if self.last_summary:
            lines.append(f"- Last call summary: {self.last_summary[:300]}")
        if len(lines) == 1:
            return ""
        return "\n" + "\n".join(lines) + "\n"


def _parse_facts(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        parsed = json.loads(raw)
        return dict(parsed) if isinstance(parsed, Mapping) else {}
    if isinstance(raw, Mapping):
        return dict(raw)
    return {}


class CustomerMemoryStore:
    """RLS-scoped reader/writer for ``customer_memory``."""

    def __init__(self, database_url: str) -> None:
        self._url = database_url

    async def load(self, tenant_id: uuid.UUID, phone_e164: str) -> CallerMemory | None:
        """Load non-erased caller memory for ``(tenant_id, phone_e164)``, or None on miss/error."""
        try:
            conn = await asyncpg.connect(self._url, timeout=6)
            try:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id)
                    )
                    row = await conn.fetchrow(
                        """
                        SELECT phone_e164, preferred_language, customer_name, profile_facts,
                               last_summary, last_call_id, last_agent_id, next_callback_at, do_not_call
                        FROM customer_memory
                        WHERE phone_e164 = $1 AND pii_erased_at IS NULL
                        """,
                        phone_e164,
                    )
            finally:
                await conn.close()
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("caller memory load skipped: %s", type(error).__name__)
            return None

        if row is None:
            return None
        return CallerMemory(
            phone_e164=str(row["phone_e164"]),
            preferred_language=row["preferred_language"],
            customer_name=row["customer_name"],
            profile_facts=_parse_facts(row["profile_facts"]),
            last_summary=row["last_summary"],
            last_call_id=uuid.UUID(str(row["last_call_id"])) if row["last_call_id"] else None,
            last_agent_id=uuid.UUID(str(row["last_agent_id"])) if row["last_agent_id"] else None,
            next_callback_at=row["next_callback_at"],
            do_not_call=bool(row["do_not_call"]),
        )

    async def upsert(self, tenant_id: uuid.UUID, memory: CallerMemory) -> bool:
        """Persist updated caller memory inside the tenant's RLS scope."""
        try:
            conn = await asyncpg.connect(self._url, timeout=8)
            try:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id)
                    )
                    await conn.execute(
                        """
                        INSERT INTO customer_memory (
                            tenant_id, phone_e164, preferred_language, customer_name,
                            profile_facts, last_summary, last_call_id, last_agent_id,
                            next_callback_at, do_not_call
                        )
                        VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7, $8, $9, $10)
                        ON CONFLICT (tenant_id, phone_e164) DO UPDATE SET
                            preferred_language = COALESCE(
                                EXCLUDED.preferred_language, customer_memory.preferred_language
                            ),
                            customer_name = COALESCE(
                                EXCLUDED.customer_name, customer_memory.customer_name
                            ),
                            profile_facts = customer_memory.profile_facts || EXCLUDED.profile_facts,
                            last_summary = COALESCE(EXCLUDED.last_summary, customer_memory.last_summary),
                            last_call_id = COALESCE(EXCLUDED.last_call_id, customer_memory.last_call_id),
                            last_agent_id = COALESCE(EXCLUDED.last_agent_id, customer_memory.last_agent_id),
                            next_callback_at = EXCLUDED.next_callback_at,
                            do_not_call = customer_memory.do_not_call OR EXCLUDED.do_not_call
                        WHERE customer_memory.pii_erased_at IS NULL
                        """,
                        tenant_id,
                        memory.phone_e164,
                        memory.preferred_language,
                        memory.customer_name,
                        json.dumps(dict(memory.profile_facts), ensure_ascii=False),
                        memory.last_summary,
                        memory.last_call_id,
                        memory.last_agent_id,
                        memory.next_callback_at,
                        memory.do_not_call,
                    )
            finally:
                await conn.close()
            return True
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("caller memory upsert failed: %s", type(error).__name__)
            return False
