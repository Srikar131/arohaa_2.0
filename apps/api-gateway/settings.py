"""Configuration for the API gateway.

Everything comes from the process environment and is validated when the process starts,
so a misconfigured deployment stops immediately and says what is wrong. Env files are not
read here on purpose: Compose or the shell provides the environment.
"""

from __future__ import annotations

import sys
from typing import Literal
from urllib.parse import parse_qs, unquote, urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnvironment = Literal["development", "test", "staging", "production"]

# The role row-level security is written for (ADR-006). Every other role sees across tenants.
RUNTIME_DATABASE_ROLE = "arohha_app"


def _database_logins(url: str) -> list[str]:
    """Every database login a connection string names: its user part and any ``user`` parameter."""
    parts = urlsplit(url)
    logins = [unquote(parts.username)] if parts.username else []
    logins.extend(parse_qs(parts.query).get("user", []))
    return logins


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True, hide_input_in_errors=True)

    app_env: AppEnvironment
    allow_mock_providers: bool

    database_url: SecretStr
    database_pool_max_size: int = Field(default=4, ge=1, le=32)

    redis_cluster_url: SecretStr
    # A client running outside Docker must map the cluster's internal node addresses to an
    # address it can reach. Inside Docker this stays unset.
    redis_cluster_remap_host: str | None = None

    # The admin plane (routes/admin.py). All three are needed for its routes to exist: the
    # cross-tenant database role, the token the Control Room's server sends, and where the
    # worker writes call recordings.
    platform_database_url: SecretStr | None = None
    admin_api_token: SecretStr | None = None
    worker_logs_token: SecretStr | None = None
    recordings_dir: str | None = None
    voice_worker_url: str = "http://127.0.0.1:8088"
    # Customer SaaS dashboard session signing secret + optional Cloud KMS resource for CRM secrets.
    customer_session_secret: SecretStr | None = None
    crm_kms_key_id: str | None = None
    signup_starter_credits_paise: int = Field(default=5000, ge=0, le=500_000)

    @field_validator("database_url")
    @classmethod
    def _database_url_is_postgres(cls, value: SecretStr) -> SecretStr:
        parts = urlsplit(value.get_secret_value())
        if parts.scheme not in {"postgres", "postgresql"} or not parts.hostname or parts.path in {"", "/"}:
            raise ValueError("must look like postgresql://user:password@host:port/database")
        return value

    @field_validator("admin_api_token")
    @classmethod
    def _admin_token_is_long(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < 32:
            raise ValueError("must be at least 32 characters")
        return value

    @field_validator("redis_cluster_url")
    @classmethod
    def _redis_url_is_valid(cls, value: SecretStr) -> SecretStr:
        parts = urlsplit(value.get_secret_value())
        if parts.scheme not in {"redis", "rediss"} or not parts.hostname:
            raise ValueError("must look like redis://host:port")
        return value

    @model_validator(mode="after")
    def _production_never_allows_mocks(self) -> Settings:
        # SC-117: APP_ENV is the production signal, whatever ALLOW_MOCK_PROVIDERS says.
        if self.app_env == "production" and self.allow_mock_providers:
            raise ValueError("ALLOW_MOCK_PROVIDERS must be false when APP_ENV is production")
        return self

    @model_validator(mode="after")
    def _production_connects_as_the_runtime_role(self) -> Settings:
        # SC-270, SC-014, ADR-006: tenant isolation rests on the gateway logging in as arohha_app.
        # arohha_platform and arohha_owner are not limited to one tenant, so a wrong production
        # secret would silently remove isolation. The message never repeats the URL.
        if self.app_env != "production":
            return self
        logins = _database_logins(self.database_url.get_secret_value())
        if not logins or any(login != RUNTIME_DATABASE_ROLE for login in logins):
            raise ValueError(
                f"DATABASE_URL must log in as {RUNTIME_DATABASE_ROLE} when APP_ENV is production"
            )
        return self


def load_settings() -> Settings:
    """Read the environment, or stop the process with a readable error."""
    try:
        return Settings()
    except ValidationError as error:
        print("invalid configuration, refusing to start:", file=sys.stderr)
        for problem in error.errors(include_url=False, include_input=False, include_context=False):
            location = ".".join(str(part) for part in problem["loc"]) or "settings"
            print(f"  {location.upper()}: {problem['msg']}", file=sys.stderr)
        raise SystemExit(1) from None
