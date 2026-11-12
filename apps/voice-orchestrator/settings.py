"""Configuration for the voice worker, read from the environment and validated at start-up."""

from __future__ import annotations

import sys
from typing import Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from arohha_contracts.providers import VERTEX_INDIA_MODELS

AppEnvironment = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True, hide_input_in_errors=True)

    app_env: AppEnvironment
    allow_mock_providers: bool

    livekit_url: str
    livekit_api_key: SecretStr
    livekit_api_secret: SecretStr

    worker_health_host: str = "0.0.0.0"  # noqa: S104 - the container must accept the healthcheck
    worker_health_port: int = Field(default=8080, ge=1, le=65535)
    livekit_probe_interval_seconds: float = Field(default=5.0, gt=0, le=300)
    livekit_probe_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    # The call path. The database settings are needed only once a call is taken.
    database_url: SecretStr | None = None
    billing_database_url: SecretStr | None = None
    gemini_primary_model: str = "gemini-3.5-flash"
    max_call_seconds: float = Field(default=600.0, gt=0, le=3600)
    max_concurrent_calls: int = Field(default=2, ge=1, le=20)

    # Where call recordings are written. Unset: calls are not recorded.
    recordings_dir: str | None = None

    # The Control Room routes (control_api.py). Off unless asked for: they have no login.
    browser_call_enabled: bool = False
    browser_livekit_url: str = "ws://localhost:7880"
    browser_call_tenant_slug: str = "arohha"

    @field_validator("livekit_url")
    @classmethod
    def _livekit_url_is_websocket_or_http(cls, value: str) -> str:
        if not value.startswith(("ws://", "wss://", "http://", "https://")):
            raise ValueError("must start with ws://, wss://, http:// or https://")
        return value

    @field_validator("gemini_primary_model")
    @classmethod
    def _model_is_served_from_india(cls, value: str) -> str:
        if value not in VERTEX_INDIA_MODELS:
            raise ValueError(f"must be one of {', '.join(sorted(VERTEX_INDIA_MODELS))} (SC-133)")
        return value

    @model_validator(mode="after")
    def _production_never_allows_mocks(self) -> Settings:
        # SC-117: APP_ENV is the production signal, whatever ALLOW_MOCK_PROVIDERS says.
        if self.app_env == "production" and self.allow_mock_providers:
            raise ValueError("ALLOW_MOCK_PROVIDERS must be false when APP_ENV is production")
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
