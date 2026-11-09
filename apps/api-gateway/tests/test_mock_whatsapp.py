"""The local WhatsApp mock: card logging, idempotency, inspector data, no network (FR-09, FR-13)."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import hmac
import json
import socket
import uuid
from pathlib import Path
from typing import Any

import pytest
from mocks.chaos import ChaosProfile
from mocks.whatsapp import (
    InMemoryWhatsappMessageStore,
    LocalWhatsappMock,
    build_cloud_api_request,
    validate_inbound_webhook,
)

from arohha_contracts.generated.whatsapp_cards_v1 import (
    CustomerConfirmation,
    MissedCallCard,
    NeedsYouOwnerCard,
    OwnerReply,
    PostCallSummaryCard,
    QuickReply,
    WalletAlertCard,
)
from arohha_contracts.providers import ProviderRejectedError, ProviderTimeoutError, WhatsappStatusUpdate

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
CALL = uuid.UUID("22222222-2222-4222-8222-222222222222")
ESCALATION = uuid.UUID("33333333-3333-4333-8333-333333333333")
OWNER = "+919876543210"


def owner_card() -> NeedsYouOwnerCard:
    return NeedsYouOwnerCard(
        card_type="NEEDS_YOU_OWNER",
        tenant_id=TENANT,
        escalation_id=ESCALATION,
        call_id=CALL,
        to_e164=OWNER,
        summary_line="Caller +91 XXXXX XXX23 asked about cashless insurance. Reply needed.",
        caller_masked="+91 XXXXX XXX23",
        caller_language="te-IN",
        quick_replies=[QuickReply(id="approve", title="Yes"), QuickReply(id="decline", title="No")],
        detail_url="https://app.arohha.ai/calls/123",
    )


@pytest.fixture
def store() -> InMemoryWhatsappMessageStore:
    return InMemoryWhatsappMessageStore()


@pytest.fixture
def mock(store: InMemoryWhatsappMessageStore) -> LocalWhatsappMock:
    return LocalWhatsappMock(store)


class SocketGuard:
    """Records and refuses every attempt to open a connection or resolve a name."""

    def __init__(self) -> None:
        self.attempts: list[str] = []

    def refuse(self, name: str) -> Any:
        def blocked(*args: object, **_kwargs: object) -> None:
            self.attempts.append(f"{name}{args!r}")
            raise AssertionError(f"network use is forbidden: {name}")

        return blocked


def install_socket_guard(monkeypatch: pytest.MonkeyPatch) -> SocketGuard:
    guard = SocketGuard()
    monkeypatch.setattr(socket.socket, "connect", guard.refuse("connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", guard.refuse("connect_ex"))
    monkeypatch.setattr(socket, "create_connection", guard.refuse("create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", guard.refuse("getaddrinfo"))
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(type(loop), "create_connection", guard.refuse("loop.create_connection"))
    monkeypatch.setattr(type(loop), "sock_connect", guard.refuse("loop.sock_connect"))
    monkeypatch.setattr(type(loop), "getaddrinfo", guard.refuse("loop.getaddrinfo"))
    return guard


async def test_sending_a_card_writes_one_outbound_row(
    mock: LocalWhatsappMock, store: InMemoryWhatsappMessageStore
) -> None:
    result = await mock.send_card(owner_card())
    assert result.status == "SENT"
    assert result.duplicate is False
    assert result.provider_message_id.startswith("wamid.mock-")
    assert len(store.rows) == 1
    row = store.rows[0]
    assert row.direction == "OUTBOUND"
    assert row.card_type == "NEEDS_YOU_OWNER"
    assert row.peer_e164 == OWNER
    assert row.provider == "MOCK_PROVIDER_NOT_FOR_PROD"
    assert row.call_id == CALL
    assert row.escalation_id == ESCALATION
    assert row.status == "SENT"
    assert str(row.payload["summary_line"]).startswith("Caller +91 XXXXX XXX23")


async def test_the_same_idempotency_key_never_writes_twice(
    mock: LocalWhatsappMock, store: InMemoryWhatsappMessageStore
) -> None:
    first = await mock.send_card(owner_card(), idempotency_key="outbox-1")
    second = await mock.send_card(owner_card(), idempotency_key="outbox-1")
    assert second.duplicate is True
    assert second.provider_message_id == first.provider_message_id
    assert len(store.rows) == 1


async def test_a_lost_acknowledgement_is_safe_to_retry() -> None:
    store = InMemoryWhatsappMessageStore()
    mock = LocalWhatsappMock(store, chaos=ChaosProfile(lose_ack_next=1))
    with pytest.raises(ProviderTimeoutError):
        await mock.send_card(owner_card(), idempotency_key="outbox-2")
    assert len(store.rows) == 1, "the effect happened before the acknowledgement was lost"
    retried = await mock.send_card(owner_card(), idempotency_key="outbox-2")
    assert retried.duplicate is True
    assert len(store.rows) == 1


async def test_chaos_failure_writes_nothing() -> None:
    store = InMemoryWhatsappMessageStore()
    mock = LocalWhatsappMock(
        store, chaos=ChaosProfile(fail_next=1, failure_kind="rate_limited", failure_vendor_code=429)
    )
    from arohha_contracts.providers import ProviderRateLimitedError

    with pytest.raises(ProviderRateLimitedError):
        await mock.send_card(owner_card())
    assert store.rows == []
    await mock.send_card(owner_card())
    assert len(store.rows) == 1


async def test_owner_reply_is_logged_as_an_inbound_row_and_listed_for_the_inspector(
    mock: LocalWhatsappMock,
) -> None:
    await mock.send_card(owner_card())
    reply = OwnerReply(
        tenant_id=TENANT,
        escalation_id=ESCALATION,
        reply_text="Yes, cashless is accepted.",
        save_to_fact_graph=True,
        source="WEB_UI",
    )
    inbound = await mock.record_owner_reply(reply, from_e164=OWNER)
    assert inbound.direction == "INBOUND"
    assert inbound.card_type == "OWNER_REPLY"
    assert inbound.status == "RECEIVED"
    assert inbound.provider == "MOCK_PROVIDER_NOT_FOR_PROD"

    everything = await mock.list_messages(TENANT)
    assert len(everything) == 2
    only_inbound = await mock.list_messages(TENANT, direction="INBOUND")
    assert [row.card_type for row in only_inbound] == ["OWNER_REPLY"]


async def test_replayed_inbound_webhooks_do_not_duplicate(
    mock: LocalWhatsappMock, store: InMemoryWhatsappMessageStore
) -> None:
    reply = OwnerReply(
        tenant_id=TENANT,
        escalation_id=ESCALATION,
        reply_text="ok",
        save_to_fact_graph=False,
        source="WHATSAPP",
    )
    await mock.record_owner_reply(reply, from_e164=OWNER, provider_message_id="wamid.INBOUND1")
    await mock.record_owner_reply(reply, from_e164=OWNER, provider_message_id="wamid.INBOUND1")
    assert len(store.rows) == 1


async def test_status_updates_move_forward_only(mock: LocalWhatsappMock) -> None:
    result = await mock.send_card(owner_card())
    delivered = await mock.apply_status_update(
        TENANT, WhatsappStatusUpdate(result.provider_message_id, "DELIVERED")
    )
    assert delivered is not None
    assert delivered.status == "DELIVERED"
    read = await mock.apply_status_update(TENANT, WhatsappStatusUpdate(result.provider_message_id, "READ"))
    assert read is not None
    assert read.status == "READ"
    regressed = await mock.apply_status_update(
        TENANT, WhatsappStatusUpdate(result.provider_message_id, "DELIVERED")
    )
    assert regressed is not None
    assert regressed.status == "READ"


async def test_a_status_for_an_unknown_message_returns_nothing(mock: LocalWhatsappMock) -> None:
    assert await mock.apply_status_update(TENANT, WhatsappStatusUpdate("wamid.nope", "READ")) is None


async def test_list_limit_is_enforced(mock: LocalWhatsappMock) -> None:
    with pytest.raises(ProviderRejectedError):
        await mock.list_messages(TENANT, limit=0)


def test_webhook_signature_uses_hmac_sha256_over_the_raw_body() -> None:
    mock = LocalWhatsappMock(InMemoryWhatsappMessageStore(), app_secret="synthetic-secret")
    body = b'{"object":"whatsapp_business_account"}'
    expected = "sha256=" + hmac.new(b"synthetic-secret", body, hashlib.sha256).hexdigest()
    assert mock.sign_webhook_body(body) == expected
    assert mock.verify_webhook_signature(body, expected) is True
    assert mock.verify_webhook_signature(body + b" ", expected) is False
    assert mock.verify_webhook_signature(body, None) is False
    assert mock.verify_webhook_signature(body, "sha256=deadbeef") is False


def test_subscription_challenge_requires_the_exact_token() -> None:
    mock = LocalWhatsappMock(InMemoryWhatsappMessageStore(), verify_token="synthetic-token")
    assert mock.verify_subscription_challenge("subscribe", "synthetic-token", "12345") == "12345"
    assert mock.verify_subscription_challenge("subscribe", "wrong", "12345") is None
    assert mock.verify_subscription_challenge("unsubscribe", "synthetic-token", "12345") is None


def test_parsing_a_signed_webhook_returns_its_values() -> None:
    mock = LocalWhatsappMock(InMemoryWhatsappMessageStore(), app_secret="synthetic-secret")
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": "1",
                    "changes": [
                        {"field": "messages", "value": {"statuses": [{"id": "wamid.x", "status": "read"}]}}
                    ],
                }
            ],
        }
    ).encode()
    signature = mock.sign_webhook_body(body)
    values = validate_inbound_webhook(mock, body, signature)
    assert values == [{"statuses": [{"id": "wamid.x", "status": "read"}]}]
    with pytest.raises(ProviderRejectedError):
        validate_inbound_webhook(mock, body, "sha256=bad")


def test_the_cloud_api_request_matches_meta_s_documented_shape() -> None:
    request = build_cloud_api_request(owner_card())
    assert request["messaging_product"] == "whatsapp"
    assert request["type"] == "interactive"
    interactive = request["interactive"]
    assert isinstance(interactive, dict)
    buttons = interactive["action"]["buttons"]
    assert len(buttons) == 2
    assert buttons[0] == {"type": "reply", "reply": {"id": "approve", "title": "Yes"}}

    confirmation = CustomerConfirmation(
        card_type="CUSTOMER_CONFIRMATION",
        tenant_id=TENANT,
        escalation_id=ESCALATION,
        to_e164="+919812345678",
        language="te-IN",
        body="మీ ప్రశ్నకు సమాధానం సిద్ధంగా ఉంది.",
    )
    assert build_cloud_api_request(confirmation)["type"] == "text"

    missed = MissedCallCard(
        card_type="MISSED_SERVICE_CALL",
        tenant_id=TENANT,
        call_id=CALL,
        to_e164="+919812345678",
        template_name="missed_service_call_v1",
        business_name="Synthetic Clinic",
        context_line="Your appointment reminder call could not reach you.",
        buttons=[QuickReply(id="callback", title="Call back"), QuickReply(id="confirm", title="Confirm")],
    )
    request = build_cloud_api_request(missed)
    assert request["type"] == "template"

    summary = PostCallSummaryCard(
        card_type="POST_CALL_SUMMARY",
        tenant_id=TENANT,
        call_id=CALL,
        to_e164=OWNER,
        summary_line="Caller +91 XXXXX XXX23 booked a cleaning.",
        caller_masked="+91 XXXXX XXX23",
        detail_url="https://app.arohha.ai/calls/123",
    )
    assert build_cloud_api_request(summary)["type"] == "text"

    wallet = WalletAlertCard(
        card_type="WALLET_EMPTY_ALERT",
        tenant_id=TENANT,
        to_e164=OWNER,
        balance_paise=0,
        caller_masked="+91 XXXXX XXX23",
    )
    assert build_cloud_api_request(wallet)["type"] == "text"


async def test_no_socket_is_opened_while_sending_replying_and_listing(
    mock: LocalWhatsappMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = install_socket_guard(monkeypatch)
    result = await mock.send_card(owner_card())
    await mock.apply_status_update(TENANT, WhatsappStatusUpdate(result.provider_message_id, "DELIVERED"))
    reply = OwnerReply(
        tenant_id=TENANT, escalation_id=ESCALATION, reply_text="ok", save_to_fact_graph=False, source="WEB_UI"
    )
    await mock.record_owner_reply(reply, from_e164=OWNER)
    await mock.list_messages(TENANT)
    assert guard.attempts == []


def test_the_mock_module_imports_no_network_library() -> None:
    source = Path(__file__).resolve().parents[1] / "mocks" / "whatsapp.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not imported & {
        "socket",
        "http",
        "urllib",
        "httpx",
        "aiohttp",
        "requests",
        "websockets",
        "ssl",
        "smtplib",
    }
