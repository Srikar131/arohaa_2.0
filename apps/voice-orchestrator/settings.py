"""Configuration for the voice worker, read from the environment and validated at start-up."""

from __future__ import annotations

import sys
from typing import Literal

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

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

    @field_validator("livekit_url")
    @classmethod
    def _livekit_url_is_websocket_or_http(cls, value: str) -> str:
        if not value.startswith(("ws://", "wss://", "http://", "https://")):
            raise ValueError("must start with ws://, wss://, http:// or https://")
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
