"""Live Meta WhatsApp Cloud API adapter (WhatsappProvider)."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import uuid
from collections.abc import Callable, Mapping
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
from arohha_contracts.provider_gate import ProviderLoadError
from arohha_contracts.providers import (
    DataResidency,
    ProviderRejectedError,
    ProviderUnavailableError,
    WhatsappCard,
    WhatsappDirection,
    WhatsappMessageRecord,
    WhatsappSendResult,
    WhatsappStatus,
    WhatsappStatusUpdate,
)
from providers.gcp_auth import HttpJsonResponse, http_request

_PROVIDER_TAG = "meta_cloud"
_GRAPH_BASE_URL = "https://graph.facebook.com"
_DEFAULT_API_VERSION = "v21.0"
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
class CloudMessageRow:
    """Message row persisted in ``whatsapp_messages``."""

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


class CloudWhatsappStore(Protocol):
    async def find_by_provider_message_id(
        self, tenant_id: uuid.UUID, provider_message_id: str
    ) -> WhatsappMessageRecord | None: ...

    async def insert_or_get(self, row: CloudMessageRow) -> tuple[WhatsappMessageRecord, bool]: ...

    async def update_status(
        self, tenant_id: uuid.UUID, provider_message_id: str, status: WhatsappStatus
    ) -> WhatsappMessageRecord | None: ...

    async def list_messages(
        self, tenant_id: uuid.UUID, direction: WhatsappDirection | None, limit: int
    ) -> list[WhatsappMessageRecord]: ...

    async def aclose(self) -> None: ...


def _record_from_row(row: Mapping[str, Any]) -> WhatsappMessageRecord:
    raw_payload = row["payload"]
    payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
    return WhatsappMessageRecord(
        message_id=row["message_id"],
        tenant_id=row["tenant_id"],
        direction=row["direction"],
        card_type=row["card_type"],
        peer_e164=row["peer_e164"],
        template_name=row["template_name"],
        provider=row["provider"],
        provider_message_id=row["provider_message_id"],
        payload=payload,
        status=row["status"],
        call_id=row["call_id"],
        escalation_id=row["escalation_id"],
        created_at=row["created_at"],
    )


class PostgresCloudWhatsappStore:
    """Writes/reads ``whatsapp_messages`` under tenant RLS."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._pool: asyncpg.Pool | None = None

    async def _get_pool(self) -> asyncpg.Pool:
        if self._pool is None:
            self._pool = await asyncpg.create_pool(self._database_url, min_size=1, max_size=4)
        return self._pool

    @asynccontextmanager
    async def _tenant_tx(self, tenant_id: uuid.UUID) -> Any:
        try:
            pool = await self._get_pool()
            async with pool.acquire() as conn, conn.transaction():
                await conn.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
                yield conn
        except (asyncpg.ForeignKeyViolationError, asyncpg.CheckViolationError) as err:
            raise ProviderRejectedError(f"row refused ({type(err).__name__})") from err
        except (asyncpg.PostgresError, OSError, TimeoutError) as err:
            raise ProviderUnavailableError(f"database error ({type(err).__name__})") from err

    async def find_by_provider_message_id(
        self, tenant_id: uuid.UUID, provider_message_id: str
    ) -> WhatsappMessageRecord | None:
        async with self._tenant_tx(tenant_id) as conn:
            row = await conn.fetchrow(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608
                "WHERE tenant_id = $1 AND provider_message_id = $2",
                tenant_id,
                provider_message_id,
            )
            return _record_from_row(row) if row is not None else None

    async def insert_or_get(self, row: CloudMessageRow) -> tuple[WhatsappMessageRecord, bool]:
        async with self._tenant_tx(row.tenant_id) as conn:
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", row.provider_message_id
            )
            existing = await conn.fetchrow(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608
                "WHERE tenant_id = $1 AND provider_message_id = $2",
                row.tenant_id,
                row.provider_message_id,
            )
            if existing is not None:
                return _record_from_row(existing), False
            inserted = await conn.fetchrow(
                "INSERT INTO whatsapp_messages (message_id, tenant_id, direction, card_type, peer_e164, "  # noqa: S608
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
        async with self._tenant_tx(tenant_id) as conn:
            current = await conn.fetchrow(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608
                "WHERE tenant_id = $1 AND provider_message_id = $2 AND direction = 'OUTBOUND' FOR UPDATE",
                tenant_id,
                provider_message_id,
            )
            if current is None:
                return None
            if _STATUS_RANK[status] <= _STATUS_RANK[current["status"]]:
                return _record_from_row(current)
            updated = await conn.fetchrow(
                "UPDATE whatsapp_messages SET status = $1 "  # noqa: S608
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
        async with self._tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                f"SELECT {_SELECT_COLUMNS} FROM whatsapp_messages "  # noqa: S608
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


class InMemoryCloudWhatsappStore:
    """Offline test store backing MetaWhatsappCloudProvider unit tests."""

    def __init__(self) -> None:
        self._rows: list[WhatsappMessageRecord] = []

    async def find_by_provider_message_id(
        self, tenant_id: uuid.UUID, provider_message_id: str
    ) -> WhatsappMessageRecord | None:
        return next(
            (
                r
                for r in self._rows
                if r.tenant_id == tenant_id and r.provider_message_id == provider_message_id
            ),
            None,
        )

    async def insert_or_get(self, row: CloudMessageRow) -> tuple[WhatsappMessageRecord, bool]:
        existing = await self.find_by_provider_message_id(row.tenant_id, row.provider_message_id)
        if existing is not None:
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
            payload=dict(row.payload),
            status=row.status,
            call_id=row.call_id,
            escalation_id=row.escalation_id,
            created_at=dt.datetime.now(dt.UTC),
        )
        self._rows.append(record)
        return record, True

    async def update_status(
        self, tenant_id: uuid.UUID, provider_message_id: str, status: WhatsappStatus
    ) -> WhatsappMessageRecord | None:
        for idx, rec in enumerate(self._rows):
            if (
                rec.tenant_id == tenant_id
                and rec.provider_message_id == provider_message_id
                and rec.direction == "OUTBOUND"
            ):
                if _STATUS_RANK[status] <= _STATUS_RANK[rec.status]:
                    return rec
                updated = WhatsappMessageRecord(
                    message_id=rec.message_id,
                    tenant_id=rec.tenant_id,
                    direction=rec.direction,
                    card_type=rec.card_type,
                    peer_e164=rec.peer_e164,
                    template_name=rec.template_name,
                    provider=rec.provider,
                    provider_message_id=rec.provider_message_id,
                    payload=rec.payload,
                    status=status,
                    call_id=rec.call_id,
                    escalation_id=rec.escalation_id,
                    created_at=rec.created_at,
                )
                self._rows[idx] = updated
                return updated
        return None

    async def list_messages(
        self, tenant_id: uuid.UUID, direction: WhatsappDirection | None, limit: int
    ) -> list[WhatsappMessageRecord]:
        matched = [
            rec
            for rec in reversed(self._rows)
            if rec.tenant_id == tenant_id and (direction is None or rec.direction == direction)
        ]
        return matched[:limit]

    async def aclose(self) -> None:
        return None


def build_cloud_api_payload(card: WhatsappCard) -> dict[str, object]:
    """Build Meta Graph API ``/messages`` payload from a typed whatsapp-cards.v1 card."""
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
                    }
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
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": card.to_e164,
            "type": "text",
            "text": {"body": card.body},
        }
    if isinstance(card, PostCallSummaryCard):
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": card.to_e164,
            "type": "text",
            "text": {"body": f"{card.summary_line}\n{card.detail_url}"},
        }
    if isinstance(card, WalletAlertCard):
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": card.to_e164,
            "type": "text",
            "text": {"body": f"Wallet empty, a call could not start. Caller: {card.caller_masked}"},
        }
    raise ProviderRejectedError(f"unsupported WhatsApp card: {type(card).__name__}")


class MetaWhatsappCloudProvider:
    """Production Meta WhatsApp Cloud API adapter with PostgreSQL audit log."""

    adapter_name: ClassVar[str] = _PROVIDER_TAG
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        app_secret: str,
        verify_token: str,
        store: CloudWhatsappStore,
        api_version: str = _DEFAULT_API_VERSION,
        base_url: str = _GRAPH_BASE_URL,
        transport: Callable[..., Any] | None = None,
    ) -> None:
        self._phone_number_id = phone_number_id
        self._access_token = access_token
        self._app_secret = app_secret
        self._verify_token = verify_token
        self._store = store
        self._api_version = api_version
        self._base_url = base_url.rstrip("/")
        self._transport = transport or http_request
        self._idempotency_wamid: dict[tuple[uuid.UUID, str], str] = {}

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        phone_id = environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
        access_token = environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
        app_secret = environ.get("WHATSAPP_APP_SECRET", "").strip()
        verify_token = environ.get("WHATSAPP_VERIFY_TOKEN", "").strip()
        database_url = environ.get("DATABASE_URL", "").strip()
        version = environ.get("WHATSAPP_GRAPH_API_VERSION", "").strip() or _DEFAULT_API_VERSION
        missing = [
            name
            for name, val in (
                ("WHATSAPP_PHONE_NUMBER_ID", phone_id),
                ("WHATSAPP_ACCESS_TOKEN", access_token),
                ("WHATSAPP_APP_SECRET", app_secret),
                ("WHATSAPP_VERIFY_TOKEN", verify_token),
                ("DATABASE_URL", database_url),
            )
            if not val or val.startswith("<")
        ]
        if missing:
            raise ProviderLoadError(f"missing required Meta WhatsApp env vars: {', '.join(missing)}")
        return cls(
            phone_number_id=phone_id,
            access_token=access_token,
            app_secret=app_secret,
            verify_token=verify_token,
            store=PostgresCloudWhatsappStore(database_url),
            api_version=version,
        )

    async def send_card(
        self, card: WhatsappCard, *, idempotency_key: str | None = None
    ) -> WhatsappSendResult:
        api_request = build_cloud_api_payload(card)
        if idempotency_key is not None and (card.tenant_id, idempotency_key) in self._idempotency_wamid:
            prev_wamid = self._idempotency_wamid[(card.tenant_id, idempotency_key)]
            existing = await self._store.find_by_provider_message_id(card.tenant_id, prev_wamid)
            if existing is not None:
                return WhatsappSendResult(
                    message_id=existing.message_id,
                    provider_message_id=str(existing.provider_message_id),
                    status=existing.status,
                    duplicate=True,
                    api_request=api_request,
                )

        url = f"{self._base_url}/{self._api_version}/{self._phone_number_id}/messages"
        headers = {
            "Authorization": f"Bearer {self._access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        body = json.dumps(api_request, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        resp: HttpJsonResponse = await self._transport("POST", url, headers=headers, body=body)
        if resp.status >= 500 or resp.status == 429:
            raise ProviderUnavailableError(
                f"Meta Cloud API upstream error ({resp.status})", vendor_code=resp.status
            )
        if resp.status >= 400:
            raise ProviderRejectedError(
                f"Meta Cloud API rejected message ({resp.status})", vendor_code=resp.status
            )
        try:
            parsed = resp.json()
            wamid = str(parsed["messages"][0]["id"])
        except (ValueError, KeyError, IndexError, TypeError) as err:
            raise ProviderUnavailableError(f"Meta Cloud API unexpected payload ({err})") from err

        if idempotency_key is not None:
            self._idempotency_wamid[(card.tenant_id, idempotency_key)] = wamid

        row = CloudMessageRow(
            message_id=uuid.uuid4(),
            tenant_id=card.tenant_id,
            direction="OUTBOUND",
            card_type=card.card_type,
            peer_e164=card.to_e164,
            template_name=card.template_name if isinstance(card, MissedCallCard) else None,
            provider=_PROVIDER_TAG,
            provider_message_id=wamid,
            payload=card.model_dump(mode="json", exclude_none=True),
            status="SENT",
            call_id=getattr(card, "call_id", None),
            escalation_id=getattr(card, "escalation_id", None),
        )
        record, created = await self._store.insert_or_get(row)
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
        wamid = provider_message_id or f"wamid.in-{uuid.uuid4().hex}"
        row = CloudMessageRow(
            message_id=uuid.uuid4(),
            tenant_id=reply.tenant_id,
            direction="INBOUND",
            card_type="OWNER_REPLY",
            peer_e164=from_e164,
            template_name=None,
            provider=_PROVIDER_TAG,
            provider_message_id=wamid,
            payload=reply.model_dump(mode="json"),
            status="RECEIVED",
            call_id=None,
            escalation_id=reply.escalation_id,
        )
        record, _ = await self._store.insert_or_get(row)
        return record

    async def apply_status_update(
        self, tenant_id: uuid.UUID, update: WhatsappStatusUpdate
    ) -> WhatsappMessageRecord | None:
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
        return await self._store.list_messages(tenant_id, direction, limit)

    def verify_webhook_signature(self, raw_body: bytes, signature_header: str | None) -> bool:
        if not signature_header or not signature_header.startswith("sha256="):
            return False
        expected = (
            f"sha256={hmac.new(self._app_secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()}"
        )
        return hmac.compare_digest(expected, signature_header.strip())

    def verify_subscription_challenge(self, mode: str, verify_token: str, challenge: str) -> str | None:
        if mode == "subscribe" and hmac.compare_digest(verify_token, self._verify_token):
            return challenge
        return None

    async def aclose(self) -> None:
        await self._store.aclose()
