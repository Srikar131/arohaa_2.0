"""A business can answer only its own open questions.

The escalation lookup runs as the platform role, which sees every business, so the signed-in
business has to be part of the lookup itself.
"""

from __future__ import annotations

import asyncio
import uuid
from contextlib import asynccontextmanager
from typing import Any

from customer_store import CustomerStore
from escalation_service import EscalationReplyRequest, EscalationService

OWNER_TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT = uuid.UUID("22222222-2222-4222-8222-222222222222")
ESCALATION = uuid.UUID("33333333-3333-4333-8333-333333333333")


class _PlatformPool:
    """Answers the lookup the way the database would, including the tenant filter."""

    async def fetchrow(self, _sql: str, escalation_id: uuid.UUID, tenant_id: uuid.UUID | None) -> Any:
        if escalation_id != ESCALATION or tenant_id not in (None, OWNER_TENANT):
            return None
        return {
            "tenant_id": OWNER_TENANT,
            "call_id": uuid.uuid4(),
            "caller_phone": None,
            "caller_language": "te-IN",
            "unverified_question_transcript": "parking undha?",
        }


class _Connection:
    def __init__(self) -> None:
        self.statements: list[str] = []

    @asynccontextmanager
    async def transaction(self) -> Any:
        yield self

    async def execute(self, sql: str, *_args: Any) -> None:
        self.statements.append(sql)

    async def fetchrow(self, sql: str, escalation_id: uuid.UUID, tenant_id: uuid.UUID) -> Any:
        """The open question, read again inside the owning business's row-level-security scope."""
        self.statements.append(sql)
        if escalation_id != ESCALATION or tenant_id != OWNER_TENANT:
            return None
        return {
            "call_id": uuid.uuid4(),
            "caller_phone": None,
            "caller_language": "te-IN",
            "intent_category": "UNVERIFIED_QUESTION",
            "unverified_question_transcript": "parking undha?",
            "unverified_question_summary": None,
        }

    async def fetchval(self, sql: str, *_args: Any) -> Any:
        self.statements.append(sql)
        return ESCALATION


class _AppPool:
    def __init__(self) -> None:
        self.connection = _Connection()
        self.acquired = 0

    @asynccontextmanager
    async def acquire(self) -> Any:
        self.acquired += 1
        yield self.connection


def _service(app_pool: _AppPool) -> EscalationService:
    service = EscalationService("postgresql://app", "postgresql://platform")

    async def pools() -> tuple[Any, Any]:
        return app_pool, _PlatformPool()

    service._pools = pools  # type: ignore[method-assign]
    return service


def test_another_business_cannot_answer_the_question() -> None:
    app_pool = _AppPool()
    request = EscalationReplyRequest(reply_text="Yes, free parking.", save_to_fact_graph=True)

    result = asyncio.run(_service(app_pool).reply_to_escalation(ESCALATION, request, tenant_id=OTHER_TENANT))

    assert result is None
    assert app_pool.acquired == 0, "nothing may be written for a question the caller does not own"


def test_the_owning_business_can_answer_it() -> None:
    app_pool = _AppPool()
    request = EscalationReplyRequest(reply_text="Yes, free parking.")

    result = asyncio.run(_service(app_pool).reply_to_escalation(ESCALATION, request, tenant_id=OWNER_TENANT))

    assert result is not None
    assert result["status"] == "OWNER_REPLIED"
    assert app_pool.acquired == 1


def test_the_portal_passes_the_signed_in_business() -> None:
    seen: dict[str, Any] = {}

    class _Recorder:
        async def reply_to_escalation(
            self, escalation_id: uuid.UUID, _req: Any, **kwargs: Any
        ) -> dict[str, Any]:
            seen.update(kwargs, escalation_id=escalation_id)
            return {"escalation_id": str(escalation_id), "status": "OWNER_REPLIED"}

    asyncio.run(
        CustomerStore.reply_escalation(
            object(),  # type: ignore[arg-type]
            OTHER_TENANT,
            ESCALATION,
            owner_response_text="Yes.",
            promote_to_fact_graph=False,
            escalation_service=_Recorder(),  # type: ignore[arg-type]
        )
    )

    assert seen["tenant_id"] == OTHER_TENANT
