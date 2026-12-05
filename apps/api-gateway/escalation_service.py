"""An owner's reply to a Needs you question, and what the reply sets off (FR-03, FR-16).

A reply always closes the question: it is stored on the escalation and goes to the business's
webhook as an ``OWNER_REPLIED_ESCALATION`` outbox event. Two more things happen only when the
owner asks for them, and only when they can be done safely:

* Save as a fact. The answer becomes a verified yes or no policy in a new ACTIVE Fact-Graph
  version (``fact_builder.add_owner_answer``), so the next call says the owner's own sentence
  through template POLICY, still checked by the zero-guess verifier. An ``audit_logs`` row
  records who added it, from where, and which version it replaced.
* Call back. The caller is queued on the business's callback campaign
  (``lead_store.queue_callback``), and the voice worker's dialer rings them between 09:00 and
  21:00 IST after the same do-not-call, declaration and wallet checks as any outbound call.
  A callback is queued only when the answer was saved as a fact in the same reply and in the
  caller's language, because otherwise the agent could not say it on the call.

When either cannot be done, the reply still closes the question, and the result says why in
``fact_not_saved_reason`` or ``callback_not_scheduled_reason``. Everything runs in one
transaction inside the business's row-level-security scope, as the tenant-scoped runtime role,
so a reply can only change its own business's knowledge and calls.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import asyncpg
from fact_builder import QUESTION_CATEGORIES, OwnerAnswerRejected, add_owner_answer
from fact_versions import active_fact_graph, insert_fact_graph_version, lock_fact_graphs
from lead_store import CallbackRefusedError, queue_callback

_LANGUAGE_NAMES = {"en-IN": "English", "hi-IN": "Hindi", "te-IN": "Telugu"}

_NOT_A_QUESTION = "This is an alert about a call, not a caller's question, so there is no answer to save."
_NO_FACT_GRAPH = "Your business knowledge is not set up yet, so there is nowhere to save the answer."
_CALLBACK_NEEDS_FACT = (
    "A callback is placed only when the answer is saved as a fact, so the agent can say it on the call."
)


@dataclass(frozen=True, slots=True)
class EscalationReplyRequest:
    reply_text: str
    save_to_fact_graph: bool = False
    schedule_callback: bool = False
    # The topic the answer is about, in English letters, when the owner names it (e.g. "gift
    # vouchers"). Without it the topic is taken from the caller's question.
    fact_topic: str | None = None
    actor_user_id: uuid.UUID | None = None
    via: str = "PORTAL"


async def apply_owner_reply(
    connection: Any,
    tenant_id: uuid.UUID,
    escalation_id: uuid.UUID,
    req: EscalationReplyRequest,
    *,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Close one open question with the owner's reply, on a connection already inside a
    transaction and the tenant's row-level-security scope.

    Returns None when the question is not open: it does not exist, belongs to another business,
    or was already answered.
    """
    row = await connection.fetchrow(
        """
        SELECT call_id, caller_phone, caller_language, intent_category,
               unverified_question_transcript, unverified_question_summary
        FROM needs_you_escalations
        WHERE escalation_id = $1 AND tenant_id = $2 AND status = 'PENDING'
        FOR UPDATE
        """,
        escalation_id,
        tenant_id,
    )
    if row is None:
        return None
    question = str(row["unverified_question_transcript"] or row["unverified_question_summary"] or "")

    fact: dict[str, Any] | None = None
    fact_reason: str | None = None
    if req.save_to_fact_graph:
        fact, fact_reason = await _save_as_fact(connection, tenant_id, escalation_id, row, question, req)

    callback: dict[str, Any] | None = None
    callback_reason: str | None = None
    if req.schedule_callback:
        callback, callback_reason = await _call_back(
            connection, tenant_id, row, question, fact, now or datetime.now(UTC)
        )

    await connection.execute(
        """
        UPDATE needs_you_escalations
        SET status = 'OWNER_REPLIED', owner_response_text = $2, promoted_to_fact_graph = $3,
            resolved_at = NOW()
        WHERE escalation_id = $1
        """,
        escalation_id,
        req.reply_text,
        fact is not None,
    )
    payload = {
        "escalation_id": str(escalation_id),
        "call_id": str(row["call_id"]),
        "caller_language": row["caller_language"],
        "question": row["unverified_question_transcript"],
        "owner_reply_text": req.reply_text,
        "save_to_fact_graph": req.save_to_fact_graph,
        "schedule_callback": callback is not None,
        "promoted_to_fact_graph": fact is not None,
        "fact_graph_id": fact["fact_graph_id"] if fact else None,
        "fact_version": fact["version_number"] if fact else None,
        "policy_key": fact["policy_key"] if fact else None,
        "fact_not_saved_reason": fact_reason,
        "callback_lead_id": callback["lead_id"] if callback else None,
        "callback_due_at": callback["next_attempt_at"] if callback else None,
        "callback_not_scheduled_reason": callback_reason,
        "via": req.via,
    }
    await connection.execute(
        "INSERT INTO outbox_events (tenant_id, event_type, payload) "
        "VALUES ($1, 'OWNER_REPLIED_ESCALATION', $2::jsonb)",
        tenant_id,
        json.dumps(payload, ensure_ascii=False),
    )
    return {
        "escalation_id": str(escalation_id),
        "status": "OWNER_REPLIED",
        "promoted_to_fact_graph": fact is not None,
        "fact": fact,
        "fact_not_saved_reason": fact_reason,
        "callback_scheduled": callback is not None,
        "callback": callback,
        "callback_not_scheduled_reason": callback_reason,
    }


async def _save_as_fact(
    connection: Any,
    tenant_id: uuid.UUID,
    escalation_id: uuid.UUID,
    row: Any,
    question: str,
    req: EscalationReplyRequest,
) -> tuple[dict[str, Any] | None, str | None]:
    if row["intent_category"] not in QUESTION_CATEGORIES:
        return None, _NOT_A_QUESTION
    await lock_fact_graphs(connection, tenant_id)
    active = await active_fact_graph(connection, tenant_id)
    if active is None:
        return None, _NO_FACT_GRAPH
    try:
        answer = add_owner_answer(active, question=question, answer=req.reply_text, topic=req.fact_topic)
    except OwnerAnswerRejected as refused:
        return None, str(refused)
    created = await insert_fact_graph_version(connection, tenant_id, answer.bundle, activate=True)
    fact_graph_id = str(created["fact_graph_id"])
    version_number = int(created["version_number"])
    await connection.execute(
        """
        INSERT INTO audit_logs
            (tenant_id, actor_user_id, actor_kind, action, target_kind, target_id, metadata)
        VALUES ($1, $2, $3, 'FACT_GRAPH_OWNER_ANSWER_ADDED', 'tenant_fact_graphs', $4, $5::jsonb)
        """,
        tenant_id,
        req.actor_user_id,
        "USER" if req.actor_user_id is not None else "SERVICE",
        fact_graph_id,
        json.dumps(
            {
                "escalation_id": str(escalation_id),
                "previous_fact_graph_id": str(active["fact_graph_id"]),
                "version_number": version_number,
                "policy_key": answer.policy_key,
                "replaced_existing_policy": answer.replaced,
                "via": req.via,
            },
            sort_keys=True,
        ),
    )
    return {
        "fact_graph_id": fact_graph_id,
        "version_number": version_number,
        "policy_key": answer.policy_key,
        "value": answer.value,
        "languages": list(answer.languages),
        "replaced_existing_policy": answer.replaced,
    }, None


async def _call_back(
    connection: Any,
    tenant_id: uuid.UUID,
    row: Any,
    question: str,
    fact: dict[str, Any] | None,
    now: datetime,
) -> tuple[dict[str, Any] | None, str | None]:
    if fact is None:
        return None, _CALLBACK_NEEDS_FACT
    caller_language = row["caller_language"]
    if caller_language in _LANGUAGE_NAMES and caller_language not in fact["languages"]:
        saved = " and ".join(_LANGUAGE_NAMES[lang] for lang in fact["languages"])
        return None, (
            f"The caller spoke {_LANGUAGE_NAMES[caller_language]} and the answer is saved in {saved} only, "
            "so the agent could not say it on the call."
        )
    try:
        # A savepoint, so a refusal part-way leaves nothing behind and the reply still lands.
        async with connection.transaction():
            queued = await queue_callback(
                connection,
                tenant_id,
                phone=row["caller_phone"],
                question=question,
                call_id=row["call_id"],
                language=caller_language,
                now=now,
            )
    except CallbackRefusedError as refused:
        return None, str(refused)
    return {
        "lead_id": str(queued.lead_id),
        "campaign_id": str(queued.campaign_id),
        "next_attempt_at": queued.next_attempt_at.isoformat(),
        "calling_window": "TRAI_09_21_IST",
    }, None


class EscalationService:
    """Owner replies to open Needs you questions, from the portal, the Control Room and WhatsApp."""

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
        """Apply the reply (``apply_owner_reply``). ``tenant_id`` is the business the caller is
        signed in as.

        The lookup runs as the platform role, which sees every business, so a caller acting for
        one business must pass its ``tenant_id``: a question that belongs to another business is
        then reported as not found. Only the operator console, which acts across businesses,
        leaves it unset. The reply itself runs as the tenant-scoped role, inside the owning
        business's row-level-security scope. None when the question is not open.
        """
        pools = await self._pools()
        if pools is None:
            return None
        app_pool, platform_pool = pools

        meta = await platform_pool.fetchrow(
            """
            SELECT tenant_id
            FROM needs_you_escalations
            WHERE escalation_id = $1 AND status = 'PENDING'
              AND ($2::uuid IS NULL OR tenant_id = $2::uuid)
            """,
            escalation_id,
            tenant_id,
        )
        if meta is None:
            return None
        owner = uuid.UUID(str(meta["tenant_id"]))
        async with app_pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(owner))
            return await apply_owner_reply(conn, owner, escalation_id, req)

    async def aclose(self) -> None:
        if self._app_pool is not None:
            await self._app_pool.close()
            self._app_pool = None
        if self._platform_pool is not None:
            await self._platform_pool.close()
            self._platform_pool = None
