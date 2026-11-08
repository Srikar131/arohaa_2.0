"""The liveness and readiness HTTP endpoints."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient
from main import create_app
from pydantic import SecretStr
from settings import Settings


class FakeProbe:
    def __init__(
        self,
        name: str,
        *,
        detail: dict[str, Any] | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
    ):
        self.name = name
        self.detail = detail or {}
        self.error = error
        self.delay = delay
        self.closed = False

    async def check(self) -> dict[str, Any]:
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.detail

    async def aclose(self) -> None:
        self.closed = True


def make_settings() -> Settings:
    return Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "database_url": SecretStr("postgresql://arohha_app:pw@db:5432/arohha_local"),
            "redis_cluster_url": SecretStr("redis://redis-1:7001"),
        }
    )


@pytest.fixture
def ok_probes() -> list[FakeProbe]:
    return [
        FakeProbe("postgresql", detail={"server_version": "16.15"}),
        FakeProbe("redis_cluster", detail={"cluster_state": "ok"}),
    ]


def test_healthz_reports_liveness(ok_probes: list[FakeProbe]) -> None:
    with TestClient(create_app(make_settings(), ok_probes)) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "api-gateway", "environment": "development"}


def test_healthz_does_not_touch_dependencies() -> None:
    probes = [
        FakeProbe("postgresql", error=ConnectionError()),
        FakeProbe("redis_cluster", error=ConnectionError()),
    ]
    with TestClient(create_app(make_settings(), probes)) as client:
        assert client.get("/healthz").status_code == 200


def test_readyz_is_200_when_all_dependencies_answer(ok_probes: list[FakeProbe]) -> None:
    with TestClient(create_app(make_settings(), ok_probes)) as client:
        response = client.get("/readyz")
    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "ready"
    assert body["checks"]["postgresql"]["status"] == "ok"
    assert body["checks"]["postgresql"]["server_version"] == "16.15"
    assert body["checks"]["redis_cluster"]["status"] == "ok"


def test_readyz_is_503_and_names_the_failing_dependency(ok_probes: list[FakeProbe]) -> None:
    ok_probes[1] = FakeProbe("redis_cluster", error=ConnectionError("redis://secret@internal"))
    with TestClient(create_app(make_settings(), ok_probes)) as client:
        response = client.get("/readyz")
    body = response.json()
    assert response.status_code == 503
    assert body["status"] == "not_ready"
    assert body["checks"]["postgresql"]["status"] == "ok"
    assert body["checks"]["redis_cluster"]["status"] == "failed"
    assert body["checks"]["redis_cluster"]["error"] == "ConnectionError"
    assert "secret" not in response.text


def test_readyz_reports_a_dependency_timeout() -> None:
    probes = [FakeProbe("postgresql", delay=2.0), FakeProbe("redis_cluster", detail={"cluster_state": "ok"})]
    with TestClient(create_app(make_settings(), probes, check_timeout_seconds=0.05)) as client:
        response = client.get("/readyz")
    body = response.json()
    assert response.status_code == 503
    assert body["checks"]["postgresql"]["status"] == "timeout"
    assert body["checks"]["redis_cluster"]["status"] == "ok"


def test_probes_are_closed_when_the_application_stops(ok_probes: list[FakeProbe]) -> None:
    with TestClient(create_app(make_settings(), ok_probes)):
        pass
    assert all(probe.closed for probe in ok_probes)


def test_interactive_docs_are_not_exposed(ok_probes: list[FakeProbe]) -> None:
    with TestClient(create_app(make_settings(), ok_probes)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
