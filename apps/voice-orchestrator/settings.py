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
    default_asr_model: str = "saaras:v3-realtime"
    max_call_seconds: float = Field(default=600.0, gt=0, le=3600)
    max_concurrent_calls: int = Field(default=2, ge=1, le=200)

    # The phone line (phone_calls.py). Unset: the worker takes no phone calls. The number is
    # the one Plivo delivers, in +91 form, and every call to it is answered for this tenant
    # until numbers are mapped to tenants in the database.
    phone_number_e164: str | None = None
    phone_tenant_slug: str = "arohha"
    sip_inbound_allowed_cidrs: str | None = None
    # Outbound calls go out through Plivo's outbound trunk. All three are needed, with the
    # phone number above, for the worker to be able to dial.
    plivo_outbound_address: str | None = None
    plivo_outbound_username: str | None = None
    plivo_outbound_password: SecretStr | None = None

    # Live billing (call_billing.py): the Redis Cluster that holds each tenant's spendable
    # balance. Unset: calls are not metered, which production refuses.
    redis_cluster_url: str | None = None
    redis_cluster_remap_host: str | None = None

    # Consent rows (consent_record.py). Three 256-bit keys as 64 hex characters each: the root
    # key that wraps each caller's own key, and the masters the per-tenant lookup and chain keys
    # are derived from. Unset: no consent row is written, which production refuses.
    consent_root_key: SecretStr | None = None
    consent_lookup_master: SecretStr | None = None
    consent_chain_master: SecretStr | None = None

    # Where call recordings are written. Unset: calls are not recorded.
    recordings_dir: str | None = None

    # The Control Room routes (control_api.py). Off unless asked for: they have no login.
    browser_call_enabled: bool = False
    browser_livekit_url: str = "ws://localhost:7880"
    browser_call_tenant_slug: str = "arohha"
    worker_logs_token: SecretStr | None = None
    admin_api_token: SecretStr | None = None

    @field_validator("livekit_url")
    @classmethod
    def _livekit_url_is_websocket_or_http(cls, value: str) -> str:
        if not value.startswith(("ws://", "wss://", "http://", "https://")):
            raise ValueError("must start with ws://, wss://, http:// or https://")
        return value

    @field_validator("phone_number_e164")
    @classmethod
    def _phone_number_is_e164(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        number = value.strip()
        if not number.startswith("+") or not number[1:].isdigit() or not 8 <= len(number) <= 16:
            raise ValueError("must look like +918012345678")
        return number

    @field_validator("gemini_primary_model")
    @classmethod
    def _model_is_served_from_india(cls, value: str) -> str:
        if value not in VERTEX_INDIA_MODELS:
            raise ValueError(f"must be one of {', '.join(sorted(VERTEX_INDIA_MODELS))} (SC-133)")
        return value

    @field_validator("consent_root_key", "consent_lookup_master", "consent_chain_master")
    @classmethod
    def _consent_key_is_256_bits(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value().strip():
            return None
        text = value.get_secret_value().strip()
        try:
            valid = len(bytes.fromhex(text)) == 32
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("must be 64 hex characters (a 256-bit key)")
        return SecretStr(text)

    @model_validator(mode="after")
    def _production_calls_are_metered_and_recorded(self) -> Settings:
        # A production worker that takes calls (it has a database) must meter every one and
        # write its consent row. Better to refuse to start than to find out on a call.
        if self.app_env != "production" or self.database_url is None:
            return self
        missing = [
            name.upper()
            for name in (
                "redis_cluster_url",
                "consent_root_key",
                "consent_lookup_master",
                "consent_chain_master",
            )
            if not getattr(self, name)
        ]
        if missing:
            raise ValueError(f"a production worker with a database also needs {', '.join(missing)}")
        return self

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
