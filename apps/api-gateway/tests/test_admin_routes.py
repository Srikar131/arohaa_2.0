"""The admin plane's routes: who may call them, and what they pass on from the store."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from admin_store import recording_file
from fastapi import FastAPI
from fastapi.testclient import TestClient
from main import create_app
from pydantic import SecretStr, ValidationError
from settings import Settings

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CALL_ID = uuid.UUID("11111111-2222-4333-8444-555555555555")


class FakeStore:
    def __init__(self, recording_uri: str | None = None) -> None:
        self.recording = recording_uri
        self.asked: list[tuple[Any, ...]] = []

    async def aclose(self) -> None:
        return None

    async def overview(self, hours: int) -> dict[str, Any]:
        return {"hours": hours, "calls": 3}

    async def tenants(self) -> list[dict[str, Any]]:
        return [{"slug": "arohha"}]

    async def tenant_agents(self, slug: str) -> list[dict[str, Any]] | None:
        if slug != "arohha":
            return None
        return [{"agent_id": str(CALL_ID), "name": "Receptionist", "primary_language": "te-IN"}]

    async def agents(self) -> list[dict[str, Any]]:
        return [{"agent_id": str(CALL_ID), "tenant": "arohha", "persona_name": "Sunny", "phone_lines": []}]

    async def tenant_detail(self, tenant_id: uuid.UUID) -> dict[str, Any] | None:
        if tenant_id != CALL_ID:
            return None
        return {"tenant": {"tenant_id": str(tenant_id), "slug": "arohha"}, "agents": []}

    async def update_tenant_agent(
        self, tenant_id: uuid.UUID, agent_id: uuid.UUID, body: dict[str, Any]
    ) -> dict[str, Any] | None:
        if tenant_id != CALL_ID or agent_id != CALL_ID:
            return None
        return {"agent_id": str(agent_id), "is_active": bool(body.get("is_active", True))}

    async def create_tenant_agent(self, tenant_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
        if tenant_id != CALL_ID:
            raise LookupError("Tenant not found.")
        return {"agent_id": str(CALL_ID), "name": str(body.get("name", "AI Voice Specialist"))}

    async def sovereign_unlock_tenant(
        self,
        tenant_id: uuid.UUID,
        *,
        credit_paise: int = 0,
        operation_id: uuid.UUID | None = None,
        redis_cluster_url: str | None = None,
        redis_remap_host: str | None = None,
    ) -> dict[str, Any]:
        del operation_id, redis_cluster_url, redis_remap_host
        if tenant_id != CALL_ID:
            raise LookupError("Tenant not found.")
        return {
            "tenant_id": str(tenant_id),
            "kyc_status": "VERIFIED",
            "account_status": "ACTIVE",
            "a2p_declaration_ref": "ADMIN_SOVEREIGN_APPROVED",
            "active_fact_graph_id": str(CALL_ID),
            "credited_paise": credit_paise,
        }

    async def launch_tenant_campaign(
        self,
        tenant_id: uuid.UUID,
        *,
        name: str,
        agent_id: uuid.UUID | None,
        calling_window: str,
        call_category: str,
        trai_route: str,
        leads_input: list[dict[str, Any]],
        start_immediately: bool,
        lead_store: Any = None,
    ) -> dict[str, Any]:
        del call_category, trai_route, lead_store
        if tenant_id != CALL_ID:
            raise LookupError("Tenant not found.")
        return {
            "campaign_id": str(CALL_ID),
            "name": name,
            "agent_id": str(agent_id) if agent_id else None,
            "calling_window": calling_window,
            "status": "RUNNING" if start_immediately else "DRAFT",
            "added": len(leads_input),
            "updated": 0,
            "invalid": [],
        }

    async def set_tenant_campaign_status(
        self,
        tenant_id: uuid.UUID,
        campaign_id: uuid.UUID,
        *,
        status: str,
        calling_window: str | None = None,
        lead_store: Any = None,
    ) -> dict[str, Any] | None:
        del lead_store
        if tenant_id != CALL_ID or campaign_id != CALL_ID:
            return None
        return {
            "campaign_id": str(campaign_id),
            "status": status,
            "calling_window": calling_window or "ANYTIME_24X7",
        }

    async def assign_tenant_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> dict[str, Any]:
        return {"number_id": str(number_id), "assigned_tenant_id": str(tenant_id)}

    async def release_tenant_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> bool:
        return tenant_id == CALL_ID and number_id == CALL_ID

    async def tenant_impersonation_target(self, tenant_id: uuid.UUID) -> dict[str, Any] | None:
        if tenant_id != CALL_ID:
            return None
        return {"tenant_id": str(tenant_id), "slug": "arohha", "user_id": str(CALL_ID)}

    async def call_business_summary(self) -> list[dict[str, Any]]:
        return [
            {
                "tenant_id": str(uuid.uuid4()),
                "slug": "arohha",
                "spoken_brand_name": "Arohha",
                "plan_name": "Pilot Pay-As-You-Go",
                "total_calls": 3,
                "inbound_calls": 1,
                "outbound_calls": 2,
                "total_seconds": 180,
                "resolved_calls": 2,
                "failed_calls": 0,
                "last_call_at": "2026-11-13T10:00:00+05:30",
            }
        ]

    async def calls(
        self, tenant: str | None, status: str | None, before: datetime | None, limit: int
    ) -> list[dict[str, Any]]:
        self.asked.append((tenant, status, before, limit))
        return [{"call_id": str(CALL_ID), "started_at": "2026-11-13T10:00:00+05:30"}][:limit]

    async def call(self, call_id: uuid.UUID) -> dict[str, Any] | None:
        return {"call_id": str(call_id), "transcript": []} if call_id == CALL_ID else None

    async def recent_audit_logs(self, limit: int = 40) -> list[dict[str, Any]]:
        return [
            {
                "id": "a-1",
                "seq": 1,
                "ts": datetime.now(UTC).isoformat(),
                "source": "audit",
                "level": "INFO",
                "logger": "PLATFORM",
                "message": "KYC_SUBMITTED on tenant (arohha)",
                "fields": {"tenant": "arohha"},
            }
        ][:limit]

    async def escalations(self, status: str | None, limit: int) -> list[dict[str, Any]]:
        self.asked.append(("escalations", status, limit))
        return [{"escalation_id": str(CALL_ID), "status": status}]

    async def close_escalation(self, escalation_id: uuid.UUID) -> bool:
        return escalation_id == CALL_ID

    async def recording_uri(self, call_id: uuid.UUID) -> str | None:
        return self.recording if call_id == CALL_ID else None


def settings(**extra: Any) -> Settings:
    return Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "database_url": SecretStr("postgresql://arohha_app:pw@db:5432/arohha_local"),
            "redis_cluster_url": SecretStr("redis://redis-1:7001"),
            **extra,
        }
    )


def app_with(store: FakeStore | None, **extra: Any) -> FastAPI:
    app = create_app(settings(**extra), probes=[])
    app.state.admin_store = store
    return app


def test_routes_do_not_exist_without_a_token_or_a_store() -> None:
    with TestClient(app_with(FakeStore())) as client:
        assert client.get("/admin/v1/tenants", headers=AUTH).status_code == 404
    with TestClient(app_with(None, admin_api_token=SecretStr(TOKEN))) as client:
        assert client.get("/admin/v1/tenants", headers=AUTH).status_code == 404


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {TOKEN}"}, {"Authorization": TOKEN}],
)
def test_a_missing_or_wrong_token_is_refused(headers: dict[str, str]) -> None:
    with TestClient(app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))) as client:
        for path in (
            "/admin/v1/overview",
            "/admin/v1/tenants",
            "/admin/v1/calls",
            f"/admin/v1/calls/{CALL_ID}",
        ):
            assert client.get(path, headers=headers).status_code == 401


def test_a_short_token_is_refused_at_start_up() -> None:
    with pytest.raises(ValidationError):
        settings(admin_api_token=SecretStr("short"))


def test_calls_pass_filters_on_and_page_by_start_time() -> None:
    store = FakeStore()
    with TestClient(app_with(store, admin_api_token=SecretStr(TOKEN))) as client:
        page = client.get("/admin/v1/calls?tenant=arohha&status=FAILED&limit=1", headers=AUTH)
        assert page.status_code == 200
        assert page.json()["next_before"] == "2026-11-13T10:00:00+05:30"
        assert store.asked == [("arohha", "FAILED", None, 1)]
        assert client.get("/admin/v1/calls?limit=50", headers=AUTH).json()["next_before"] is None
        assert client.get("/admin/v1/calls?status=NOPE", headers=AUTH).status_code == 422
        assert client.get("/admin/v1/calls?limit=1000", headers=AUTH).status_code == 422


def test_one_call_and_an_unknown_call() -> None:
    with TestClient(app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))) as client:
        assert client.get(f"/admin/v1/calls/{CALL_ID}", headers=AUTH).json()["call_id"] == str(CALL_ID)
        assert client.get(f"/admin/v1/calls/{uuid.uuid4()}", headers=AUTH).status_code == 404
        assert client.get("/admin/v1/calls/not-a-uuid", headers=AUTH).status_code == 422
        assert client.get("/admin/v1/overview?hours=168", headers=AUTH).json() == {"hours": 168, "calls": 3}
        summary = client.get("/admin/v1/calls/summary", headers=AUTH)
        assert summary.status_code == 200
        assert summary.json()["businesses"][0]["outbound_calls"] == 2


def test_recording_is_served_only_from_the_recordings_folder(tmp_path: Path) -> None:
    recordings = tmp_path / "recordings"
    inside = recordings / "tenant" / f"{CALL_ID}.wav"
    inside.parent.mkdir(parents=True)
    inside.write_bytes(b"RIFF0000WAVE")
    outside = tmp_path / "secret.wav"
    outside.write_bytes(b"RIFFnope")

    def get(uri: str | None) -> int:
        app = app_with(FakeStore(uri), admin_api_token=SecretStr(TOKEN), recordings_dir=str(recordings))
        with TestClient(app) as client:
            return client.get(f"/admin/v1/calls/{CALL_ID}/recording", headers=AUTH).status_code

    assert get(inside.as_uri()) == 200
    assert get(outside.as_uri()) == 404
    assert get((recordings / "tenant" / ".." / ".." / "secret.wav").as_uri()) == 404
    assert get("s3://bucket/key.wav") == 404
    assert get(None) == 404
    assert recording_file(inside.as_uri(), None) is None


def test_open_questions_are_listed_and_closed_once() -> None:
    store = FakeStore()
    with TestClient(app_with(store, admin_api_token=SecretStr(TOKEN))) as client:
        assert client.get("/admin/v1/escalations").status_code == 401
        listed = client.get("/admin/v1/escalations", headers=AUTH)
        assert listed.json() == {"escalations": [{"escalation_id": str(CALL_ID), "status": "PENDING"}]}
        assert store.asked == [("escalations", "PENDING", 100)]
        assert client.get("/admin/v1/escalations?status=NOPE", headers=AUTH).status_code == 422
        assert client.post(f"/admin/v1/escalations/{CALL_ID}/close", headers=AUTH).json() == {
            "status": "CLOSED"
        }
        assert client.post(f"/admin/v1/escalations/{uuid.uuid4()}/close", headers=AUTH).status_code == 404
        assert client.post(f"/admin/v1/escalations/{CALL_ID}/close").status_code == 401


def test_escalation_reply_records_owner_answer_and_callback() -> None:
    class FakeEscalationService:
        def __init__(self) -> None:
            self.calls: list[tuple[uuid.UUID, Any]] = []

        async def aclose(self) -> None:
            return None

        async def reply_to_escalation(self, escalation_id: uuid.UUID, req: Any) -> dict[str, Any] | None:
            self.calls.append((escalation_id, req))
            if escalation_id != CALL_ID:
                return None
            return {
                "escalation_id": str(escalation_id),
                "status": "OWNER_REPLIED",
                "promoted_to_fact_graph": req.save_to_fact_graph,
                "callback_scheduled": req.schedule_callback,
            }

    app = app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))
    svc = FakeEscalationService()
    app.state.escalation_service = svc
    with TestClient(app) as client:
        missing = client.post(
            f"/admin/v1/escalations/{CALL_ID}/reply",
            headers=AUTH,
            json={"reply_text": "   "},
        )
        assert missing.status_code == 422

        ok = client.post(
            f"/admin/v1/escalations/{CALL_ID}/reply",
            headers=AUTH,
            json={
                "reply_text": "Weekend parking is free for 2 hours.",
                "save_to_fact_graph": True,
                "schedule_callback": True,
            },
        )
        assert ok.status_code == 200
        assert ok.json() == {
            "escalation_id": str(CALL_ID),
            "status": "OWNER_REPLIED",
            "promoted_to_fact_graph": True,
            "callback_scheduled": True,
        }
        assert (
            client.post(
                f"/admin/v1/escalations/{uuid.uuid4()}/reply",
                headers=AUTH,
                json={"reply_text": "Answered"},
            ).status_code
            == 404
        )


def test_tenant_agents_and_fleet_seed_pool_routes() -> None:
    class FakeFinOps:
        async def seed_default_did_pool(self) -> list[dict[str, Any]]:
            return [{"number_id": str(CALL_ID), "e164_number": "+914048501101"}]

        async def aclose(self) -> None:
            return None

    app = app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))
    app.state.finops_store = FakeFinOps()
    with TestClient(app) as client:
        assert client.get("/admin/v1/tenants/arohha/agents").status_code == 401
        ok = client.get("/admin/v1/tenants/arohha/agents", headers=AUTH)
        assert ok.status_code == 200
        assert ok.json()["agents"][0]["primary_language"] == "te-IN"
        assert client.get("/admin/v1/tenants/missing/agents", headers=AUTH).status_code == 404

        # The AI employees page lists every business's employees in one read.
        assert client.get("/admin/v1/agents").status_code == 401
        everyone = client.get("/admin/v1/agents", headers=AUTH)
        assert everyone.status_code == 200
        assert everyone.json()["agents"][0]["tenant"] == "arohha"

        seeded = client.post("/admin/v1/fleet/seed-pool", headers=AUTH)
        assert seeded.status_code == 201
        assert seeded.json()["seeded"] == 1
        assert len(seeded.json()["numbers"]) == 1

    dockerfile = (
        Path(__file__).resolve().parents[3] / "infra" / "docker" / "api-gateway.Dockerfile"
    ).read_text(encoding="utf-8")
    assert dockerfile.count("COPY packages/database/redis_lua /srv/lib/redis_lua") == 2
    dockerignore = (
        Path(__file__).resolve().parents[3] / "infra" / "docker" / "api-gateway.Dockerfile.dockerignore"
    ).read_text(encoding="utf-8")
    assert "!packages/database/redis_lua" in dockerignore


def test_tenant_360_and_impersonation_routes() -> None:
    app = app_with(
        FakeStore(),
        admin_api_token=SecretStr(TOKEN),
        customer_session_secret=SecretStr("cust_secret_" + "z" * 32),
    )
    with TestClient(app) as client:
        detail = client.get(f"/admin/v1/tenants/{CALL_ID}", headers=AUTH)
        assert detail.status_code == 200
        assert detail.json()["tenant"]["slug"] == "arohha"
        assert client.get(f"/admin/v1/tenants/{uuid.uuid4()}", headers=AUTH).status_code == 404

        agent_upd = client.patch(
            f"/admin/v1/tenants/{CALL_ID}/agents/{CALL_ID}",
            headers=AUTH,
            json={"is_active": False},
        )
        assert agent_upd.status_code == 200
        assert agent_upd.json()["is_active"] is False

        assigned = client.post(
            f"/admin/v1/tenants/{CALL_ID}/numbers/assign",
            headers=AUTH,
            json={"number_id": str(CALL_ID)},
        )
        assert assigned.status_code == 200
        assert assigned.json()["assigned_tenant_id"] == str(CALL_ID)

        released = client.post(
            f"/admin/v1/tenants/{CALL_ID}/numbers/{CALL_ID}/release",
            headers=AUTH,
        )
        assert released.status_code == 200
        assert released.json()["released"] is True

        imp = client.post(f"/admin/v1/tenants/{CALL_ID}/impersonate", headers=AUTH)
        assert imp.status_code == 200
        assert imp.json()["slug"] == "arohha"
        assert imp.json()["access_token"]


@pytest.mark.asyncio
async def test_manual_wallet_credit_uses_ledger_and_outbox_ignores_wallet_credit() -> None:
    from billing.journal import (
        ACCOUNT_CUSTOMER_WALLET,
        ACCOUNT_PLATFORM_CREDIT,
        REFERENCE_MANUAL_ADJUSTMENT,
        post_manual_wallet_credit,
    )
    from outbox_relay import OutboxRelay

    executed: list[tuple[str, tuple[Any, ...]]] = []
    ev_id = uuid.uuid4()

    class _Tx:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *_: Any) -> None:
            return None

    class _FakeConn:
        def transaction(self) -> _Tx:
            return _Tx()

        async def execute(self, sql: str, *args: Any) -> str:
            executed.append((sql, args))
            return "UPDATE 1"

        async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any]:
            executed.append((sql, args))
            return {"tenant_id": CALL_ID}

        async def fetchval(self, sql: str, *args: Any) -> Any:
            executed.append((sql, args))
            if "SELECT balance_after_paise" in sql:
                return 0
            if "INSERT INTO ledger_journal_entries" in sql:
                return uuid.uuid4()
            if "INSERT INTO outbox_events" in sql:
                return ev_id
            return None

    returned_ev = await post_manual_wallet_credit(
        cast(Any, _FakeConn()),
        tenant_id=CALL_ID,
        adjustment_id=uuid.uuid4(),
        amount_paise=50000,
    )
    assert returned_ev == ev_id
    all_sql = "\n".join(sql for sql, _ in executed)
    assert "INSERT INTO payments" not in all_sql
    assert "INSERT INTO billing_accounts" in all_sql
    ledger_call = next(args for sql, args in executed if "INSERT INTO ledger_journal_entries" in sql)
    assert REFERENCE_MANUAL_ADJUSTMENT in ledger_call
    assert ACCOUNT_PLATFORM_CREDIT in ledger_call
    assert ACCOUNT_CUSTOMER_WALLET in ledger_call
    assert 50000 in ledger_call

    captured_fetch: list[str] = []

    class _FakeRelayPool:
        def acquire(self) -> _Tx:
            return _Tx()

    class _AcquireConn:
        async def fetch(self, sql: str, *_: Any) -> list[Any]:
            captured_fetch.append(sql)
            return []

    relay = OutboxRelay("postgresql://u:p@127.0.0.1:5432/db")

    class _AcqCtx:
        async def __aenter__(self) -> _AcquireConn:
            return _AcquireConn()

        async def __aexit__(self, *_: Any) -> None:
            return None

    class _Pool:
        def acquire(self) -> _AcqCtx:
            return _AcqCtx()

    relay._pool = _Pool()  # type: ignore[assignment]
    await relay.dispatch_pending_batch(limit=10)
    assert "event_type <> 'WALLET_CREDIT'" in captured_fetch[0]


def test_admin_logs_merges_gateway_and_audit_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    import routes.admin as admin_routes

    monkeypatch.setattr(admin_routes, "_fetch_worker_logs", lambda *args, **kwargs: ([], False))
    app = app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))
    client = TestClient(app)
    assert client.get("/admin/v1/tenants", headers=AUTH).status_code == 200
    response = client.get("/admin/v1/logs?limit=50", headers=AUTH)
    assert response.status_code == 200
    payload = response.json()
    assert payload["worker_reachable"] is False
    sources = {item["source"] for item in payload["logs"]}
    assert "api-gateway" in sources
    assert "audit" in sources
    assert any("/admin/v1/tenants" in str(item["message"]) for item in payload["logs"])
    audit_only = client.get("/admin/v1/logs?source=audit&limit=10", headers=AUTH)
    assert audit_only.status_code == 200
    assert {item["source"] for item in audit_only.json()["logs"]} == {"audit"}


def test_sovereign_admin_unlock_agent_create_and_campaign_launch() -> None:
    app = app_with(FakeStore(), admin_api_token=SecretStr(TOKEN))
    client = TestClient(app)

    unlock = client.post(
        f"/admin/v1/tenants/{CALL_ID}/unlock-all", headers=AUTH, json={"credit_paise": 50000}
    )
    assert unlock.status_code == 200
    assert unlock.json()["kyc_status"] == "VERIFIED"
    assert unlock.json()["credited_paise"] == 50000

    agent_resp = client.post(
        f"/admin/v1/tenants/{CALL_ID}/agents",
        headers=AUTH,
        json={"name": "Sales Pro", "persona_name": "Kavya", "primary_language": "te-IN"},
    )
    assert agent_resp.status_code == 201
    assert agent_resp.json()["name"] == "Sales Pro"

    launch = client.post(
        f"/admin/v1/tenants/{CALL_ID}/campaigns/launch",
        headers=AUTH,
        json={
            "name": "Festival Bulk Call",
            "agent_id": str(CALL_ID),
            "calling_window": "ANYTIME_24X7",
            "leads": [{"phone": "+919848012345", "name": "Ravi"}],
            "start_immediately": True,
        },
    )
    assert launch.status_code == 201
    assert launch.json()["status"] == "RUNNING"
    assert launch.json()["added"] == 1

    bad_start = client.post(
        f"/admin/v1/tenants/{CALL_ID}/campaigns/launch",
        headers=AUTH,
        json={
            "name": "Bad Boolean",
            "leads": [{"phone": "+919848012345"}],
            "start_immediately": "false",
        },
    )
    assert bad_start.status_code == 422

    bad_leads = client.post(
        f"/admin/v1/tenants/{CALL_ID}/campaigns/launch",
        headers=AUTH,
        json={"name": "Null Lead", "leads": [None]},
    )
    assert bad_leads.status_code == 422

    pause = client.patch(
        f"/admin/v1/tenants/{CALL_ID}/campaigns/{CALL_ID}",
        headers=AUTH,
        json={"status": "PAUSED", "calling_window": "TRAI_09_21_IST"},
    )
    assert pause.status_code == 200
    assert pause.json()["status"] == "PAUSED"
    assert pause.json()["calling_window"] == "TRAI_09_21_IST"

    bad_window = client.patch(
        f"/admin/v1/tenants/{CALL_ID}/campaigns/{CALL_ID}",
        headers=AUTH,
        json={"status": "PAUSED", "calling_window": 12},
    )
    assert bad_window.status_code == 422
