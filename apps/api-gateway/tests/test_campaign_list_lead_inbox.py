"""The campaign list says which campaign is the lead inbox, so the portal can show it apart."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from auth import issue_customer_token
from customer_store import CustomerStore
from fastapi.testclient import TestClient
from main import create_app
from pydantic import SecretStr
from settings import Settings

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
INBOX = uuid.UUID("44444444-4444-4444-8444-444444444444")
BULK = uuid.UUID("55555555-5555-4555-8555-555555555555")
SESSION_SECRET = "cust_secret_" + "c" * 32


@asynccontextmanager
async def _no_transaction() -> AsyncIterator[None]:
    yield


class _Connection:
    """One tenant with its lead inbox and one CSV campaign."""

    def __init__(self) -> None:
        self.sql = ""

    def transaction(self) -> Any:
        return _no_transaction()

    async def execute(self, sql: str, *_args: Any) -> str:
        return "SELECT 1"

    async def fetch(self, sql: str, *_args: Any) -> list[dict[str, Any]]:
        self.sql = sql
        common = {"call_category": "SERVICE", "agent_id": None, "calling_window": "TRAI_09_21_IST"}
        return [
            {**common, "campaign_id": INBOX, "name": "Leads", "status": "RUNNING", "is_lead_inbox": True},
            {
                **common,
                "campaign_id": BULK,
                "name": "November list",
                "status": "DRAFT",
                "is_lead_inbox": False,
            },
        ]


class _Pool:
    def __init__(self, connection: _Connection) -> None:
        self._connection = connection

    @asynccontextmanager
    async def acquire(self) -> AsyncIterator[_Connection]:
        yield self._connection


def test_the_lead_inbox_comes_back_flagged_and_other_campaigns_do_not() -> None:
    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        customer_session_secret=SecretStr(SESSION_SECRET),
    )
    app = create_app(settings=settings, probes=())
    connection = _Connection()
    store = CustomerStore("postgresql://unused")
    store._pool = _Pool(connection)  # type: ignore[assignment]
    app.state.customer_store = store
    token = issue_customer_token(secret=SESSION_SECRET, tenant_id=TENANT, user_id=TENANT, role="TENANT_OWNER")

    with TestClient(app) as client:
        res = client.get("/customer/v1/campaigns", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 200
    assert "c.is_lead_inbox" in connection.sql
    flags = {c["campaign_id"]: c["is_lead_inbox"] for c in res.json()["campaigns"]}
    assert flags == {str(INBOX): True, str(BULK): False}
