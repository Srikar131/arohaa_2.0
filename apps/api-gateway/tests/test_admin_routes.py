"""The admin plane's routes: who may call them, and what they pass on from the store."""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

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
