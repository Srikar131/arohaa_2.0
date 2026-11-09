"""Shared fixtures for the API gateway tests."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _development_gate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """``create_app`` runs the provider gate first, so tests start from the documented dev defaults.

    The values are synthetic and nothing connects to them. Tests about other settings set their own.
    """
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "true")
    monkeypatch.setenv("DATABASE_URL", "postgresql://arohha_app:synthetic@127.0.0.1:1/arohha_local")
    monkeypatch.setenv("REDIS_CLUSTER_URL", "redis://127.0.0.1:1")
