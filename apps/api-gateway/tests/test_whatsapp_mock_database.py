"""Acceptance test 6: the WhatsApp mock writes the real table and opens no outbound socket.

Needs the local data partial stack: `corepack pnpm stack:up data`. Run from this directory with
`uv run --frozen pytest -m stack tests/test_whatsapp_mock_database.py -v`. In a git worktree, point
AROHHA_STACK_ENV_FILE at the main checkout's infra/docker/.env.local-stack. All data is synthetic.
"""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import asyncpg
import pytest
import pytest_asyncio
from mocks.whatsapp import LocalWhatsappMock, PostgresWhatsappMessageStore

from arohha_contracts.generated.whatsapp_cards_v1 import NeedsYouOwnerCard, OwnerReply, QuickReply
from arohha_contracts.providers import ProviderRejectedError, WhatsappStatusUpdate

REPO_ROOT = Path(__file__).resolve().parents[3]
DATABASE_TESTS = REPO_ROOT / "packages" / "database" / "tests"
MIGRATION_FILE = REPO_ROOT / "packages" / "database" / "migrations" / "001_init_arohha_schema.sql"
if str(DATABASE_TESTS) not in sys.path:
    sys.path.insert(0, str(DATABASE_TESTS))

import seed  # type: ignore[import-not-found]  # noqa: E402
import stack_access  # type: ignore[import-not-found]  # noqa: E402

pytestmark = pytest.mark.stack


@dataclass(frozen=True)
class Scratch:
    name: str
    app_dsn: str
    superuser: asyncpg.Connection
    tenant_id: uuid.UUID
    call_id: uuid.UUID
    escalation_id: uuid.UUID


@pytest_asyncio.fixture
async def scratch() -> AsyncIterator[Scratch]:
    credentials = stack_access.read_stack_credentials()
    name = f"arohha_test_{uuid.uuid4().hex}"
    admin = await stack_access.connect_as(credentials, "postgres", "postgres")
    try:
        await admin.execute(f'CREATE DATABASE "{name}" OWNER arohha_owner')
        await admin.execute(
            f'GRANT CONNECT ON DATABASE "{name}" TO arohha_owner, arohha_app, arohha_platform'
        )
    finally:
        await admin.close()

    owner = await stack_access.connect_as(credentials, "arohha_owner", name)
    try:
        await owner.execute(MIGRATION_FILE.read_text(encoding="utf-8"))
    finally:
        await owner.close()

    superuser = await stack_access.connect_as(credentials, "postgres", name)
    world = await seed.build_world(superuser)
    password = quote(stack_access.role_password(credentials, "arohha_app"), safe="")
    app_dsn = (
        f"postgresql://arohha_app:{password}@{stack_access.POSTGRES_HOST}:{stack_access.POSTGRES_PORT}/{name}"
    )
    try:
        yield Scratch(
            name=name,
            app_dsn=app_dsn,
            superuser=superuser,
            tenant_id=world.tenant_id,
            call_id=world.pk("call_sessions"),
            escalation_id=world.pk("needs_you_escalations"),
        )
    finally:
        await superuser.close()
        admin = await stack_access.connect_as(credentials, "postgres", "postgres")
        try:
            await admin.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        finally:
            await admin.close()


def card(scratch: Scratch) -> NeedsYouOwnerCard:
    return NeedsYouOwnerCard(
        card_type="NEEDS_YOU_OWNER",
        tenant_id=scratch.tenant_id,
        escalation_id=scratch.escalation_id,
        call_id=scratch.call_id,
        to_e164="+919876543210",
        summary_line="Caller +91 XXXXX XXX23 asked about cashless insurance. Reply needed.",
        caller_masked="+91 XXXXX XXX23",
        caller_language="te-IN",
        quick_replies=[QuickReply(id="approve", title="Yes"), QuickReply(id="decline", title="No")],
        detail_url="https://app.arohha.ai/calls/123",
    )


class SocketGuard:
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


async def test_sending_a_card_writes_a_real_row_and_opens_no_socket(
    scratch: Scratch, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = PostgresWhatsappMessageStore(scratch.app_dsn)
    mock = LocalWhatsappMock(store)
    # The pool's connection to the local database is opened before the guard goes up, so
    # anything that opens a socket after this point, to anywhere, fails the test.
    await store.ping()
    try:
        with monkeypatch.context() as patch:
            guard = install_socket_guard(patch)
            result = await mock.send_card(card(scratch), idempotency_key="outbox-event-1")
        assert guard.attempts == [], f"sockets were opened: {guard.attempts}"
        assert result.status == "SENT"
        assert result.duplicate is False

        row = await scratch.superuser.fetchrow(
            "SELECT direction, card_type, peer_e164, provider, provider_message_id, payload, status, "
            "call_id, escalation_id FROM whatsapp_messages WHERE message_id = $1",
            result.message_id,
        )
        assert row is not None
        assert row["direction"] == "OUTBOUND"
        assert row["card_type"] == "NEEDS_YOU_OWNER"
        assert row["peer_e164"] == "+919876543210"
        assert row["provider"] == "MOCK_PROVIDER_NOT_FOR_PROD"
        assert row["provider_message_id"] == result.provider_message_id
        assert row["status"] == "SENT"
        assert row["call_id"] == scratch.call_id
        assert row["escalation_id"] == scratch.escalation_id
        payload = row["payload"]
        decoded = json.loads(payload) if isinstance(payload, str) else payload
        assert decoded["summary_line"].startswith("Caller +91 XXXXX XXX23")
        assert decoded["card_type"] == "NEEDS_YOU_OWNER"
    finally:
        await mock.aclose()


async def test_duplicate_delivery_does_not_write_twice_and_rls_scopes_the_listing(scratch: Scratch) -> None:
    store = PostgresWhatsappMessageStore(scratch.app_dsn)
    mock = LocalWhatsappMock(store)
    try:
        first = await mock.send_card(card(scratch), idempotency_key="outbox-event-2")
        second = await mock.send_card(card(scratch), idempotency_key="outbox-event-2")
        assert second.duplicate is True
        assert second.message_id == first.message_id

        # The tenant sees this card (RLS scopes the listing), and a different tenant sees nothing.
        listed = await mock.list_messages(scratch.tenant_id)
        assert any(row.provider_message_id == first.provider_message_id for row in listed)
        other_tenant = uuid.uuid4()
        assert await mock.list_messages(other_tenant) == []
    finally:
        await mock.aclose()


async def test_owner_reply_and_delivery_status_are_logged(scratch: Scratch) -> None:
    store = PostgresWhatsappMessageStore(scratch.app_dsn)
    mock = LocalWhatsappMock(store)
    try:
        sent = await mock.send_card(card(scratch), idempotency_key="outbox-event-3")
        updated = await mock.apply_status_update(
            scratch.tenant_id, WhatsappStatusUpdate(sent.provider_message_id, "DELIVERED")
        )
        assert updated is not None
        assert updated.status == "DELIVERED"
        reply = OwnerReply(
            tenant_id=scratch.tenant_id,
            escalation_id=scratch.escalation_id,
            reply_text="Yes, cashless is accepted.",
            save_to_fact_graph=True,
            source="WEB_UI",
        )
        inbound = await mock.record_owner_reply(reply, from_e164="+919876543210")
        assert inbound.direction == "INBOUND"
        assert inbound.status == "RECEIVED"
        assert inbound.card_type == "OWNER_REPLY"
        replies = await mock.list_messages(scratch.tenant_id, direction="INBOUND")
        assert [row.message_id for row in replies if row.card_type == "OWNER_REPLY"] == [inbound.message_id]
    finally:
        await mock.aclose()


async def test_a_card_for_a_call_that_does_not_exist_is_refused_not_ignored(scratch: Scratch) -> None:
    store = PostgresWhatsappMessageStore(scratch.app_dsn)
    mock = LocalWhatsappMock(store)
    try:
        bad = card(scratch).model_copy(update={"call_id": uuid.uuid4()})
        with pytest.raises(ProviderRejectedError):
            await mock.send_card(bad)
    finally:
        await mock.aclose()
