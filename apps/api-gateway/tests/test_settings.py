"""Start-up configuration validation."""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from settings import Settings, load_settings

SECRET_DSN = "postgresql://arohha_app:s3cr3t-value@db.local:5432/arohha_local"


@pytest.fixture
def valid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "true")
    monkeypatch.setenv("DATABASE_URL", SECRET_DSN)
    monkeypatch.setenv("REDIS_CLUSTER_URL", "redis://redis-1:7001")


@pytest.mark.usefixtures("valid_environment")
def test_valid_environment_is_accepted() -> None:
    settings = Settings()
    assert settings.app_env == "development"
    assert settings.allow_mock_providers is True
    assert settings.redis_cluster_remap_host is None


@pytest.mark.usefixtures("valid_environment")
def test_secret_values_are_not_shown_in_repr() -> None:
    assert "s3cr3t-value" not in repr(Settings())


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize("missing", ["APP_ENV", "ALLOW_MOCK_PROVIDERS", "DATABASE_URL", "REDIS_CLUSTER_URL"])
def test_each_required_variable_is_enforced(monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    monkeypatch.delenv(missing)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_unknown_environment_name_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "prod")
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize(
    "bad_url",
    ["mysql://user:pass@host:3306/db", "not a url", "postgresql://host:5432"],
)
def test_bad_database_url_is_refused(monkeypatch: pytest.MonkeyPatch, bad_url: str) -> None:
    monkeypatch.setenv("DATABASE_URL", bad_url)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize("bad_url", ["http://redis:7001", "redis-1:7001", "redis://"])
def test_bad_redis_url_is_refused(monkeypatch: pytest.MonkeyPatch, bad_url: str) -> None:
    monkeypatch.setenv("REDIS_CLUSTER_URL", bad_url)
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_production_refuses_mock_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "true")
    with pytest.raises(ValidationError, match="ALLOW_MOCK_PROVIDERS"):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_production_accepts_no_mock_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "false")
    assert Settings().app_env == "production"


@pytest.mark.usefixtures("valid_environment")
def test_load_settings_exits_nonzero_and_hides_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", "mysql://arohha_app:s3cr3t-value@db.local:3306/arohha")
    with pytest.raises(SystemExit) as exit_info:
        load_settings()
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert "DATABASE_URL" in captured.err
    assert "s3cr3t-value" not in captured.err
    assert "s3cr3t-value" not in captured.out


# ---------------------------------------------------------------------------------------------
# RT2-10 (SC-270, SC-014): in production the gateway refuses a login that is not arohha_app.
# ---------------------------------------------------------------------------------------------

PRODUCTION = {"APP_ENV": "production", "ALLOW_MOCK_PROVIDERS": "false"}


def dsn_for(user: str) -> str:
    return f"postgresql://{user}:synthetic@db.internal:5432/arohha"


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize(
    "database_url",
    [
        dsn_for("arohha_app"),
        dsn_for("arohha%5Fapp"),  # ``%5F`` is ``_``: the login that reaches PostgreSQL is arohha_app
        "postgresql://db.internal:5432/arohha?user=arohha_app",  # the driver logs in as this user
    ],
    ids=["user-part", "percent-encoded", "query-parameter"],
)
def test_production_accepts_the_runtime_role(monkeypatch: pytest.MonkeyPatch, database_url: str) -> None:
    for name, value in PRODUCTION.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DATABASE_URL", database_url)
    settings = Settings()
    assert settings.app_env == "production"


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize(
    "database_url",
    [
        dsn_for("arohha_platform"),
        dsn_for("arohha_owner"),
        dsn_for("postgres"),
        dsn_for("Arohha_App"),  # a login name is exact: this is a different role
        "postgresql://db.internal:5432/arohha",  # no login named at all
        "postgresql://db.internal:5432/arohha?user=arohha_platform",  # the driver would log in as this
        "postgresql://arohha_app:synthetic@db.internal:5432/arohha?user=arohha_platform",
    ],
    ids=[
        "platform",
        "owner",
        "postgres",
        "case-mismatch",
        "no-login",
        "query-other-role",
        "conflicting-query",
    ],
)
def test_production_refuses_any_other_database_login(
    monkeypatch: pytest.MonkeyPatch, database_url: str
) -> None:
    for name, value in PRODUCTION.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DATABASE_URL", database_url)
    with pytest.raises(ValidationError, match="DATABASE_URL must log in as arohha_app"):
        Settings()


@pytest.mark.usefixtures("valid_environment")
def test_production_login_refusal_does_not_show_the_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, value in PRODUCTION.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("DATABASE_URL", "postgresql://arohha_platform:s3cr3t-value@db.internal:5432/arohha")
    with pytest.raises(SystemExit) as exit_info:
        load_settings()
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    assert "arohha_app" in captured.err
    assert "s3cr3t-value" not in captured.err + captured.out
    assert "db.internal" not in captured.err + captured.out


@pytest.mark.usefixtures("valid_environment")
@pytest.mark.parametrize("environment", ["development", "test", "staging"])
def test_other_environments_are_not_held_to_the_production_login_rule(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    """The ruling is production's. The billing workers use their own URL, BILLING_DATABASE_URL."""
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "false")
    monkeypatch.setenv("DATABASE_URL", dsn_for("arohha_platform"))
    assert Settings().app_env == environment
