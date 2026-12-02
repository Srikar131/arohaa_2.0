"""Closed-loop Needs You escalation reply service (FR-16).

When an owner replies to an open Needs You question, this service:
1. Resolves the escalation's ``tenant_id`` via ``arohha_platform``.
2. Updates ``needs_you_escalations`` (``status = 'OWNER_REPLIED'``, ``owner_response_text``,
   ``promoted_to_fact_graph``, ``resolved_at``) inside the tenant's RLS scope as ``arohha_app``.
3. Emits a durable ``OWNER_REPLIED_ESCALATION`` outbox event for downstream WhatsApp/callback
   delivery and optionally schedules an immediate Follow-Up callback in ``customer_memory``.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any

import asyncpg


@dataclass(frozen=True, slots=True)
class EscalationReplyRequest:
    reply_text: str
    save_to_fact_graph: bool = False
    schedule_callback: bool = False


class EscalationService:
    """Handles closed-loop owner replies to open Needs You escalations."""

    def __init__(self, database_url: str, platform_database_url: str | None) -> None:
        self._app_url = database_url
        self._platform_url = platform_database_url
        self._app_pool: asyncpg.Pool | None = None
        self._platform_pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()

    async def _pools(self) -> tuple[asyncpg.Pool, asyncpg.Pool] | None:
        if self._platform_url is None:
            return None
        async with self._lock:
            if self._app_pool is None:
                self._app_pool = await asyncpg.create_pool(self._app_url, min_size=0, max_size=3)
            if self._platform_pool is None:
                self._platform_pool = await asyncpg.create_pool(self._platform_url, min_size=0, max_size=2)
            return self._app_pool, self._platform_pool

    async def reply_to_escalation(
        self,
        escalation_id: uuid.UUID,
        req: EscalationReplyRequest,
        *,
        tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any] | None:
        """Record the reply. ``tenant_id`` is the business the caller is signed in as.

        The lookup runs as the platform role, which sees every business, so a caller acting for
        one business must pass its ``tenant_id``: a question that belongs to another business is
        then reported as not found. Only the operator console, which acts across businesses,
        leaves it unset.
        """
        pools = await self._pools()
        if pools is None:
            return None
        app_pool, platform_pool = pools

        meta = await platform_pool.fetchrow(
            """
            SELECT tenant_id, call_id, caller_phone, caller_language, unverified_question_transcript
            FROM needs_you_escalations
            WHERE escalation_id = $1 AND status = 'PENDING'
              AND ($2::uuid IS NULL OR tenant_id = $2::uuid)
            """,
            escalation_id,
            tenant_id,
        )
        if meta is None:
            return None

        tenant_id = uuid.UUID(str(meta["tenant_id"]))
        caller_phone: str | None = meta["caller_phone"]
        callback_scheduled = bool(req.schedule_callback and caller_phone)

        async with app_pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
            updated = await conn.fetchval(
                """
                UPDATE needs_you_escalations
                SET status = 'OWNER_REPLIED',
                    owner_response_text = $2,
                    promoted_to_fact_graph = $3,
                    resolved_at = NOW()
                WHERE escalation_id = $1 AND status = 'PENDING'
                RETURNING escalation_id
                """,
                escalation_id,
                req.reply_text,
                req.save_to_fact_graph,
            )
            if updated is None:
                return None

            outbox_payload = {
                "escalation_id": str(escalation_id),
                "call_id": str(meta["call_id"]),
                "caller_language": meta["caller_language"],
                "question": meta["unverified_question_transcript"],
                "owner_reply_text": req.reply_text,
                "save_to_fact_graph": req.save_to_fact_graph,
                "schedule_callback": callback_scheduled,
            }
            await conn.execute(
                """
                INSERT INTO outbox_events (tenant_id, event_type, payload)
                VALUES ($1, 'OWNER_REPLIED_ESCALATION', $2::jsonb)
                """,
                tenant_id,
                json.dumps(outbox_payload, ensure_ascii=False),
            )
            if callback_scheduled and caller_phone is not None:
                await conn.execute(
                    """
                    INSERT INTO customer_memory (
                        tenant_id, phone_e164, preferred_language, last_call_id,
                        last_summary, next_callback_at
                    )
                    VALUES ($1, $2, $3, $4, $5, NOW())
                    ON CONFLICT (tenant_id, phone_e164) DO UPDATE SET
                        last_summary = EXCLUDED.last_summary,
                        next_callback_at = NOW()
                    WHERE customer_memory.pii_erased_at IS NULL
                    """,
                    tenant_id,
                    caller_phone,
                    meta["caller_language"],
                    meta["call_id"],
                    f"Owner answered open question: {req.reply_text[:240]}",
                )

        return {
            "escalation_id": str(escalation_id),
            "status": "OWNER_REPLIED",
            "promoted_to_fact_graph": req.save_to_fact_graph,
            "callback_scheduled": callback_scheduled,
        }

    async def aclose(self) -> None:
        if self._app_pool is not None:
            await self._app_pool.close()
            self._app_pool = None
        if self._platform_pool is not None:
            await self._platform_pool.close()
            self._platform_pool = None
