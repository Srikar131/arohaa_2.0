"""Start-up configuration validation for the voice worker."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from settings import Settings, load_settings


@pytest.fixture
def valid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "true")
    monkeypatch.setenv("LIVEKIT_URL", "ws://livekit-server:7880")
    monkeypatch.setenv("LIVEKIT_API_KEY", "key-value")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "s3cr3t-value")


@pytest.mark.usefixtures("valid_environment")
def test_valid_environment_is_accepted() -> None:
    settings = Settings()
    assert settings.app_env == "development"
    assert settings.worker_health_port == 8080


@pytest.mark.usefixtures("valid_environment")
def test_secret_values_are_not_shown_in_repr() -> None:
    assert "s3cr3t-value" not in repr(Settings())


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize(
    "missing", ["APP_ENV", "ALLOW_MOCK_PROVIDERS", "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"]
)
def test_each_required_variable_is_enforced(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    monkeypatch.delenv(missing)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_bad_livekit_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIVEKIT_URL", "livekit-server:7880")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_production_refuses_mock_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ValidationError, match="ALLOW_MOCK_PROVIDERS"):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_load_settings_exits_nonzero_and_hides_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LIVEKIT_URL", "nonsense-s3cr3t")
    with pytest.raises(SystemExit) as exit_info:
        load_settings()
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert "LIVEKIT_URL" in captured.err
    assert "s3cr3t" not in captured.err
