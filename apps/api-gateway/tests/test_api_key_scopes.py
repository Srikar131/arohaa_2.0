"""A key made in the portal can only send leads, and the portal is told exactly that."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from auth import issue_customer_token
from customer_store import CustomerStore
from fastapi import FastAPI
from fastapi.testclient import TestClient
from lead_store import LEADS_SCOPE, ApiKeyOwner, LeadStore
from main import create_app
from pydantic import SecretStr
from settings import Settings

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
SESSION_SECRET = "cust_secret_" + "k" * 32


def _app() -> FastAPI:
    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        customer_session_secret=SecretStr(SESSION_SECRET),
    )
    return create_app(settings=settings, probes=())


@asynccontextmanager
async def _no_transaction() -> AsyncIterator[None]:
    yield


class _Connection:
    """Keeps the scopes of each api_keys row the real LeadStore writes."""

    def __init__(self) -> None:
        self.stored_scopes: list[list[str]] = []

    def transaction(self) -> Any:
        return _no_transaction()

    async def execute(self, sql: str, *_args: Any) -> str:
        return "SELECT 1"

    async def fetchval(self, sql: str, *args: Any) -> uuid.UUID:
        assert "INSERT INTO api_keys" in sql
        self.stored_scopes.append(args[-1])
        return uuid.uuid4()


class _Pool:
    def __init__(self, connection: _Connection) -> None:
        self._connection = connection

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Connection]:
        yield self._connection


def test_portal_keys_are_stored_and_reported_with_leads_write_only() -> None:
    app = _app()
    connection = _Connection()
    lead_store = LeadStore("postgresql://unused")
    lead_store._pool = _Pool(connection)  # type: ignore[assignment]
    app.state.lead_store = lead_store
    app.state.customer_store = CustomerStore("postgresql://unused")
    token = issue_customer_token(secret=SESSION_SECRET, tenant_id=TENANT, user_id=TENANT, role="TENANT_OWNER")
    auth = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        # What both the current and the redesigned Integrations page send today.
        asked_for_calls = client.post(
            "/customer/v1/api-keys",
            headers=auth,
            json={"name": "Website form", "scopes": [LEADS_SCOPE, "calls:write"]},
        )
        default = client.post("/customer/v1/api-keys", headers=auth, json={"name": "Zapier"})
        refused = client.post(
            "/customer/v1/api-keys", headers=auth, json={"name": "Login key", "scopes": ["portal:session"]}
        )

    assert asked_for_calls.status_code == 201
    assert asked_for_calls.json()["scopes"] == [LEADS_SCOPE]
    assert asked_for_calls.json()["key"].startswith("arohha_live_")
    assert default.status_code == 201
    assert default.json()["scopes"] == [LEADS_SCOPE]
    assert refused.status_code == 422
    assert refused.json()["detail"] == "An API key can only send leads, so its only scope is leads:write."
    assert connection.stored_scopes == [[LEADS_SCOPE], [LEADS_SCOPE]]


class _Keys:
    async def key_owner(self, key: str) -> ApiKeyOwner | None:
        scopes = {"arohha_live_leads": (LEADS_SCOPE,), "arohha_live_noscope": ()}.get(key)
        return None if scopes is None else ApiKeyOwner(TENANT, uuid.uuid4(), scopes)


class _Crm:
    def __init__(self) -> None:
        self.ingested: list[dict[str, Any]] = []

    async def ingest_webhook(self, **kwargs: Any) -> dict[str, Any]:
        self.ingested.append(kwargs)
        return {"accepted": True}


def test_the_lead_webhook_takes_a_key_only_when_it_may_send_leads() -> None:
    app = _app()
    crm = _Crm()
    app.state.lead_store = _Keys()
    app.state.crm_service = crm
    url = f"/v1/crm/WEBSITE_WIDGET/webhook?tenant_id={TENANT}"
    lead = {"name": "Ananya", "phone": "+919876543212"}

    with TestClient(app) as client:
        no_scope = client.post(url, headers={"Authorization": "Bearer arohha_live_noscope"}, json=lead)
        leads_key = client.post(url, headers={"Authorization": "Bearer arohha_live_leads"}, json=lead)

    assert no_scope.status_code == 403
    assert leads_key.status_code == 202
    assert len(crm.ingested) == 1
    assert crm.ingested[0]["authenticated_via_api_key"] is True
