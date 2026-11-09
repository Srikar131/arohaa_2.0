"""Local stand-in for the WhatsApp Cloud API (FR-09, FR-13, FR-16). MOCK_PROVIDER_NOT_FOR_PROD.

It never contacts Meta and opens no sockets of its own. A card "sent" here is validated against
``whatsapp-cards.v1`` and written to the ``whatsapp_messages`` table, and the same table is what the
UI inspector reads. The Cloud API request that would have gone out is built and returned, so the
inspector can show it and the reply-button limits are exercised.

Real shapes come from Meta's documentation, checked 2026-11-09 (message API, webhook endpoint,
statuses, and interactive reply-button limits; see ``arohha_contracts/providers.py``):
``POST /{version}/{phone-number-id}/messages``; ``X-Hub-Signature-256: sha256=<hex>`` over the raw
body with the app secret; the ``hub.*`` subscription handshake; retried webhooks can repeat an
event, so inbound writes de-duplicate on ``provider_message_id``.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol, Self

import asyncpg

from arohha_contracts.generated.whatsapp_cards_v1 import (
    CustomerConfirmation,
    MissedCallCard,
    NeedsYouOwnerCard,
    OwnerReply,
    PostCallSummaryCard,
    WalletAlertCard,
)
from arohha_contracts.providers import (
    DataResidency,
    ProviderError,
    ProviderRejectedError,
    ProviderUnavailableError,
    WhatsappCard,
    WhatsappDirection,
    WhatsappMessageRecord,
    WhatsappSendResult,
    WhatsappStatus,
    WhatsappStatusUpdate,
)
from mocks.chaos import ChaosProfile

MOCK_TAG = "MOCK_PROVIDER_NOT_FOR_PROD"
_STATUS_RANK: Mapping[str, int] = {
    "QUEUED": 0,
    "RECEIVED": 0,
    "SENT": 1,
    "DELIVERED": 2,
    "READ": 3,
    "FAILED": 3,
}
_SELECT_COLUMNS = (
    "message_id, tenant_id, direction, card_type, peer_e164, template_name, provider, "
    "provider_message_id, payload, status, call_id, escalation_id, created_at"
)


@dataclass(frozen=True, slots=True)
class NewMessageRow:
    """One row to write to ``whatsapp_messages``. All data is synthetic in tests."""

    message_id: uuid.UUID
    tenant_id: uuid.UUID
    direction: WhatsappDirection
    card_type: str
    peer_e164: str | None
    template_name: str | None
    provider: str
    provider_message_id: str
    payload: Mapping[str, object]
    status: WhatsappStatus
    call_id: uuid.UUID | None
    escalation_id: uuid.UUID | None


class WhatsappMessageStore(Protocol):
    """Where the mock's messages live. The real table in development, memory in offline tests."""

    async def insert_or_get(self, row: NewMessageRow) -> tuple[WhatsappMessageRecord, bool]:
        """Write the row unless ``provider_message_id`` already exists. Returns (row, created)."""
        ...

    async def update_status(
        self, tenant_id: uuid.UUID, provider_message_id: str, status: WhatsappStatus
    ) -> WhatsappMessageRecord | None:
        """Move an outbound row forward. Returns ``None`` if no row matches."""
        ...

    async def list_messages(
        self, tenant_id: uuid.UUID, direction: WhatsappDirection | None, limit: int
    ) -> list[WhatsappMessageRecord]: ...

    async def aclose(self) -> None: ...


def _record_from_row(row: asyncpg.Record) -> WhatsappMessageRecord:
    payload = row["payload"]
    decoded = json.loads(payload) if isinstance(payload, str) else payload
    return WhatsappMessageRecord(
        message_id=row["message_id"],
        tenant_id=row["tenant_id"],
        direction=row["direction"],
        card_type=row["card_type"],
        peer_e164=row["peer_e164"],
        template_name=row["template_name"],
        provider=row["provider"],
        provider_message_id=row["provider_message_id"],
        payload=decoded,
        status=row["status"],
        call_id=row["call_id"],
        escalation_id=row["escalation_id"],
        created_at=row["created_at"],
    )


class PostgresWhatsappMessageStore:
    """Writes to the real ``whatsapp_messages`` table through the ``arohha_app`` role.

    RLS needs ``app.current_tenant_id`` set inside the transaction (SC-014), so every operation
    sets it. A transaction-scoped advisory lock serializes de-duplication per message id.
    """

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True

    def __init__(self, database_url: str, *, pool_max_size: int = 2) -> None:
        self._database_url = database_url
        self._pool_max_size = pool_max_size
        self._pool: asyncpg.Pool | None = None
        self._create_lock = asyncio.Lock()

    async def _get_pool(self) -> asyncpg.Pool:
        async with self._create_lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    self._database_url, min_size=0, max_size=self._pool_max_size
                )
            return self._pool

    async def ping(self) -> None:
        """Open a connection now, so a test can prove later work opens no new socket."""
        pool = await self._get_pool()
        async with pool.acquire() as connection:
            await connection.fetchval("SELECT 1")

    @asynccontextmanager
    async def _tenant_transaction(self, tenant_id: uuid.UUID) -> Any:
        try:
            pool = await self._get_pool()
            async with pool.acquire() as connection, connection.transaction():
                await connection.execute(
                    "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id)
                )
                yield connection
        except (asyncpg.ForeignKeyViolationError, asyncpg.CheckViolationError) as error:
            # Never echo the driver's message: it can contain row values.
            raise ProviderRejectedError(f"the row was refused ({type(error).__name__})") from error
        except asyncpg.PostgresError as error:
            raise ProviderUnavailableError(f"database error ({type(error).__name__})") from error
        except (OSError, TimeoutError) as error:
            raise ProviderUnavailableError(f"database unreachable ({type(error).__name__})") from error

    async def insert_or_get(self, row: NewMessageRow) -> tuple[WhatsappMessageRecord, bool]:
        async with self._tenant_transaction(row.tenant_id) as connection:
            await connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", row.provider_message_id
            )
            existing = await connection.fetchrow(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608 - the column list is a constant
                "WHERE tenant_id = $1 AND provider_message_id = $2",
                row.tenant_id,
                row.provider_message_id,
            )
            if existing is not None:
                return _record_from_row(existing), False
            inserted = await connection.fetchrow(
                "INSERT INTO whatsapp_messages (message_id, tenant_id, direction, card_type, peer_e164, "  # noqa: S608 - fixed columns
                "template_name, provider, provider_message_id, payload, status, call_id, escalation_id) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12) "
                f"RETURNING {_SELECT_COLUMNS}",
                row.message_id,
                row.tenant_id,
                row.direction,
                row.card_type,
                row.peer_e164,
                row.template_name,
                row.provider,
                row.provider_message_id,
                json.dumps(row.payload, sort_keys=True, ensure_ascii=False),
                row.status,
                row.call_id,
                row.escalation_id,
            )
            return _record_from_row(inserted), True

    async def update_status(
        self, tenant_id: uuid.UUID, provider_message_id: str, status: WhatsappStatus
    ) -> WhatsappMessageRecord | None:
        async with self._tenant_transaction(tenant_id) as connection:
            current = await connection.fetchrow(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608 - the column list is a constant
                "WHERE tenant_id = $1 AND provider_message_id = $2 AND direction = 'OUTBOUND' FOR UPDATE",
                tenant_id,
                provider_message_id,
            )
            if current is None:
                return None
            if _STATUS_RANK[status] <= _STATUS_RANK[current["status"]]:
                return _record_from_row(current)
            updated = await connection.fetchrow(
                "UPDATE whatsapp_messages SET status = $1 "  # noqa: S608 - fixed columns
                "WHERE tenant_id = $2 AND provider_message_id = $3 "
                f"RETURNING {_SELECT_COLUMNS}",
                status,
                tenant_id,
                provider_message_id,
            )
            return _record_from_row(updated)

    async def list_messages(
        self, tenant_id: uuid.UUID, direction: WhatsappDirection | None, limit: int
    ) -> list[WhatsappMessageRecord]:
        async with self._tenant_transaction(tenant_id) as connection:
            rows = await connection.fetch(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608 - the column list is a constant
                "WHERE tenant_id = $1 AND ($2::text IS NULL OR direction = $2) "
                "ORDER BY created_at DESC LIMIT $3",
                tenant_id,
                direction,
                limit,
            )
            return [_record_from_row(row) for row in rows]

    async def aclose(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()


class InMemoryWhatsappMessageStore:
    """A store for offline tests, with the same de-duplication and status rules as the real table."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True

    def __init__(self) -> None:
        self.rows: list[WhatsappMessageRecord] = []

    async def insert_or_get(self, row: NewMessageRow) -> tuple[WhatsappMessageRecord, bool]:
        for existing in self.rows:
            if (
                existing.tenant_id == row.tenant_id
                and existing.provider_message_id == row.provider_message_id
            ):
                return existing, False
        record = WhatsappMessageRecord(
            message_id=row.message_id,
            tenant_id=row.tenant_id,
            direction=row.direction,
            card_type=row.card_type,
            peer_e164=row.peer_e164,
            template_name=row.template_name,
            provider=row.provider,
            provider_message_id=row.provider_message_id,
            payload=row.payload,
            status=row.status,
            call_id=row.call_id,
            escalation_id=row.escalation_id,
            created_at=dt.datetime.now(dt.UTC),
        )
        self.rows.append(record)
        return record, True

    async def update_status(
        self, tenant_id: uuid.UUID, provider_message_id: str, status: WhatsappStatus
    ) -> WhatsappMessageRecord | None:
        for index, existing in enumerate(self.rows):
            if (
                existing.tenant_id == tenant_id
                and existing.provider_message_id == provider_message_id
                and existing.direction == "OUTBOUND"
            ):
                if _STATUS_RANK[status] <= _STATUS_RANK[existing.status]:
                    return existing
                updated = WhatsappMessageRecord(
                    message_id=existing.message_id,
                    tenant_id=existing.tenant_id,
                    direction=existing.direction,
                    card_type=existing.card_type,
                    peer_e164=existing.peer_e164,
                    template_name=existing.template_name,
                    provider=existing.provider,
                    provider_message_id=existing.provider_message_id,
                    payload=existing.payload,
                    status=status,
                    call_id=existing.call_id,
                    escalation_id=existing.escalation_id,
                    created_at=existing.created_at,
                )
                self.rows[index] = updated
                return updated
        return None

    async def list_messages(
        self, tenant_id: uuid.UUID, direction: WhatsappDirection | None, limit: int
    ) -> list[WhatsappMessageRecord]:
        matching = [
            row
            for row in self.rows
            if row.tenant_id == tenant_id and (direction is None or row.direction == direction)
        ]
        return sorted(matching, key=lambda row: row.created_at, reverse=True)[:limit]

    async def aclose(self) -> None:
        return None


def _text_message(to_e164: str, body: str) -> dict[str, object]:
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_e164,
        "type": "text",
        "text": {"body": body},
    }


def build_cloud_api_request(card: WhatsappCard) -> dict[str, object]:
    """The JSON the Cloud API ``/messages`` endpoint would receive. Sent nowhere."""
    if isinstance(card, NeedsYouOwnerCard):
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": card.to_e164,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": card.summary_line},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": reply.id, "title": reply.title}}
                        for reply in card.quick_replies
                    ]
                },
            },
        }
    if isinstance(card, MissedCallCard):
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": card.to_e164,
            "type": "template",
            "template": {
                "name": card.template_name,
                "language": {"code": "en"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": card.business_name},
                            {"type": "text", "text": card.context_line},
                        ],
                    },
                ]
                + [
                    {
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": str(index),
                        "parameters": [{"type": "payload", "payload": button.id}],
                    }
                    for index, button in enumerate(card.buttons)
                ],
            },
        }
    if isinstance(card, CustomerConfirmation):
        return _text_message(card.to_e164, card.body)
    if isinstance(card, PostCallSummaryCard):
        return _text_message(card.to_e164, f"{card.summary_line}\n{card.detail_url}")
    if isinstance(card, WalletAlertCard):
        return _text_message(
            card.to_e164, f"Wallet empty, a call could not start. Caller: {card.caller_masked}"
        )
    raise ProviderRejectedError(f"not a WhatsApp card: {type(card).__name__}")


def _wamid(tenant_id: uuid.UUID, key: str) -> str:
    digest = hashlib.sha256(f"{tenant_id}:{key}".encode()).hexdigest()
    return f"wamid.mock-{digest[:32]}"


class LocalWhatsappMock:
    """Logs WhatsApp cards to the ``whatsapp_messages`` table instead of sending them (FR-09)."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "local_whatsapp_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        store: WhatsappMessageStore,
        *,
        chaos: ChaosProfile | None = None,
        app_secret: str | None = None,
        verify_token: str | None = None,
    ) -> None:
        self._store = store
        self._chaos = chaos or ChaosProfile()
        # These stand in for secrets; a random value per process is never mistaken for a real one.
        self._app_secret = app_secret if app_secret is not None else secrets.token_hex(32)
        self._verify_token = verify_token if verify_token is not None else secrets.token_hex(16)

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        database_url = environ.get("DATABASE_URL", "")
        if not database_url:
            raise ValueError("DATABASE_URL is required by the local WhatsApp mock")
        return cls(PostgresWhatsappMessageStore(database_url))

    @property
    def store(self) -> WhatsappMessageStore:
        return self._store

    async def send_card(
        self, card: WhatsappCard, *, idempotency_key: str | None = None
    ) -> WhatsappSendResult:
        await self._chaos.before_call("send_card")
        api_request = build_cloud_api_request(card)
        key = idempotency_key or uuid.uuid4().hex
        row = NewMessageRow(
            message_id=uuid.uuid4(),
            tenant_id=card.tenant_id,
            direction="OUTBOUND",
            card_type=card.card_type,
            peer_e164=card.to_e164,
            template_name=card.template_name if isinstance(card, MissedCallCard) else None,
            provider=MOCK_TAG,
            provider_message_id=_wamid(card.tenant_id, key),
            payload=card.model_dump(mode="json", exclude_none=True),
            status="SENT",
            call_id=getattr(card, "call_id", None),
            escalation_id=getattr(card, "escalation_id", None),
        )
        record, created = await self._store.insert_or_get(row)
        self._chaos.after_effect("send_card")
        return WhatsappSendResult(
            message_id=record.message_id,
            provider_message_id=str(record.provider_message_id),
            status=record.status,
            duplicate=not created,
            api_request=api_request,
        )

    async def record_owner_reply(
        self, reply: OwnerReply, *, from_e164: str, provider_message_id: str | None = None
    ) -> WhatsappMessageRecord:
        await self._chaos.before_call("record_owner_reply")
        row = NewMessageRow(
            message_id=uuid.uuid4(),
            tenant_id=reply.tenant_id,
            direction="INBOUND",
            card_type="OWNER_REPLY",
            peer_e164=from_e164,
            template_name=None,
            provider=MOCK_TAG,
            provider_message_id=provider_message_id or _wamid(reply.tenant_id, uuid.uuid4().hex),
            payload=reply.model_dump(mode="json"),
            status="RECEIVED",
            call_id=None,
            escalation_id=reply.escalation_id,
        )
        record, _created = await self._store.insert_or_get(row)
        return record

    async def apply_status_update(
        self, tenant_id: uuid.UUID, update: WhatsappStatusUpdate
    ) -> WhatsappMessageRecord | None:
        await self._chaos.before_call("apply_status_update")
        return await self._store.update_status(tenant_id, update.provider_message_id, update.status)

    async def list_messages(
        self,
        tenant_id: uuid.UUID,
        *,
        direction: WhatsappDirection | None = None,
        limit: int = 50,
    ) -> list[WhatsappMessageRecord]:
        if not 1 <= limit <= 500:
            raise ProviderRejectedError("limit must be between 1 and 500")
        await self._chaos.before_call("list_messages")
        return await self._store.list_messages(tenant_id, direction, limit)

    def sign_webhook_body(self, raw_body: bytes) -> str:
        """The ``X-Hub-Signature-256`` value, for tests and the simulated inspector."""
        return f"sha256={hmac.new(self._app_secret.encode(), raw_body, hashlib.sha256).hexdigest()}"

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        if not signature_header or not signature_header.startswith("sha256="):
            return False
        return hmac.compare_digest(self.sign_webhook_body(raw_body), signature_header)

    def verify_subscription_challenge(self, mode: str, verify_token: str, challenge: str) -> str | None:
        if mode == "subscribe" and hmac.compare_digest(verify_token, self._verify_token):
            return challenge
        return None

    def webhook_verify_token(self) -> str:
        """The token the simulated subscription handshake must present."""
        return self._verify_token

    async def aclose(self) -> None:
        await self._store.aclose()


def validate_inbound_webhook(
    mock: LocalWhatsappMock, raw_body: bytes, signature_header: str | None
) -> Sequence[Mapping[str, object]]:
    """Parse a signed Cloud API webhook body into its ``entry[].changes[].value`` objects."""
    if not mock.verify_webhook_signature(raw_body, signature_header):
        raise ProviderRejectedError("webhook signature did not verify", vendor_code=401)
    try:
        body = json.loads(raw_body)
        return [change["value"] for entry in body["entry"] for change in entry["changes"]]
    except (ValueError, KeyError, TypeError) as error:
        raise ProviderRejectedError(f"malformed webhook body ({type(error).__name__})") from error


__all__ = [
    "InMemoryWhatsappMessageStore",
    "LocalWhatsappMock",
    "NewMessageRow",
    "PostgresWhatsappMessageStore",
    "ProviderError",
    "WhatsappMessageStore",
    "build_cloud_api_request",
    "validate_inbound_webhook",
]
