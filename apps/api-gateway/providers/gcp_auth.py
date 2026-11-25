"""GCP Mumbai (asia-south1) OAuth2 & HTTP helpers without heavy SDK dependencies."""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from arohha_contracts.provider_gate import ProviderLoadError
from arohha_contracts.providers import (
    ProviderDataResidencyError,
    ProviderRejectedError,
    ProviderUnavailableError,
)

GCP_INDIA_REGION = "asia-south1"
_OAUTH_ENDPOINT = "https://oauth2.googleapis.com/token"
_METADATA_ENDPOINT = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
)
_CLOUD_PLATFORM_SCOPE = "https://www.googleapis.com/auth/cloud-platform"


def require_gcp_india_region(location: str | None) -> str:
    resolved = (location or "").strip() or GCP_INDIA_REGION
    if resolved != GCP_INDIA_REGION:
        raise ProviderDataResidencyError(
            f"GCP location must be {GCP_INDIA_REGION} for India data residency, got {resolved!r}"
        )
    return resolved


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


@dataclass(frozen=True, slots=True)
class HttpJsonResponse:
    status: int
    body: bytes
    headers: Mapping[str, str]

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


async def http_request(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    body: bytes | None = None,
    timeout_seconds: float = 15.0,
) -> HttpJsonResponse:
    """Execute an HTTPS/HTTP call off the asyncio event loop using stdlib urllib."""

    def _do() -> HttpJsonResponse:
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ProviderRejectedError(f"unsupported HTTP URL: {url!r}")
        import http.client

        host = parsed.hostname
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        conn: http.client.HTTPConnection
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(host, parsed.port or 443, timeout=timeout_seconds)
        else:
            conn = http.client.HTTPConnection(host, parsed.port or 80, timeout=timeout_seconds)
        try:
            conn.request(method.upper(), path, body=body, headers=dict(headers or {}))
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            return HttpJsonResponse(status=int(resp.status), body=raw, headers=resp_headers)
        except (http.client.HTTPException, TimeoutError, OSError) as err:
            raise ProviderUnavailableError(f"upstream HTTP request failed: {err}") from err
        finally:
            conn.close()

    return await asyncio.to_thread(_do)


class GcpTokenSource:
    """Fetches and caches GCP OAuth2 bearer tokens from SA JSON, static token, or metadata server."""

    def __init__(
        self,
        *,
        client_email: str | None = None,
        private_key_pem: str | None = None,
        static_token: str | None = None,
        use_metadata: bool = False,
        transport: Callable[..., Any] | None = None,
    ) -> None:
        self._client_email = client_email
        self._private_key_pem = private_key_pem
        self._static_token = static_token
        self._use_metadata = use_metadata
        self._transport = transport or http_request
        self._cached_token: str | None = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    @classmethod
    def from_environ(
        cls, environ: Mapping[str, str], *, transport: Callable[..., Any] | None = None
    ) -> GcpTokenSource:
        static_token = environ.get("GCP_ACCESS_TOKEN", "").strip()
        if static_token and not static_token.startswith("<"):
            return cls(static_token=static_token, transport=transport)

        raw_sa = environ.get("GCP_SERVICE_ACCOUNT_JSON", "").strip()
        creds_path = environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if not raw_sa and creds_path:
            path = Path(creds_path)
            if not path.is_file():
                raise ProviderLoadError(f"GOOGLE_APPLICATION_CREDENTIALS file not found: {creds_path}")
            raw_sa = path.read_text(encoding="utf-8")

        if raw_sa:
            try:
                info = json.loads(raw_sa)
                email = str(info["client_email"])
                key_pem = str(info["private_key"])
            except (ValueError, KeyError, TypeError) as err:
                raise ProviderLoadError(f"invalid GCP service account JSON ({type(err).__name__})") from err
            return cls(client_email=email, private_key_pem=key_pem, transport=transport)

        if environ.get("GCP_USE_METADATA_SERVER", "").strip().lower() == "true":
            return cls(use_metadata=True, transport=transport)

        raise ProviderLoadError(
            "GCP credentials required: set GCP_SERVICE_ACCOUNT_JSON, GOOGLE_APPLICATION_CREDENTIALS, "
            "GCP_ACCESS_TOKEN, or GCP_USE_METADATA_SERVER=true"
        )

    @property
    def client_email(self) -> str | None:
        return self._client_email

    @property
    def private_key_pem(self) -> str | None:
        return self._private_key_pem

    def sign_bytes_rs256(self, payload: bytes) -> bytes:
        if not self._private_key_pem:
            raise ProviderRejectedError(
                "service account private key is required to sign GCS URLs", vendor_code="MissingSigningKey"
            )
        key = serialization.load_pem_private_key(self._private_key_pem.encode("utf-8"), password=None)
        if not isinstance(key, rsa.RSAPrivateKey):
            raise ProviderRejectedError("GCP service account key must be RSA", vendor_code="InvalidKeyType")
        return key.sign(payload, padding.PKCS1v15(), hashes.SHA256())

    async def get_token(self) -> str:
        if self._static_token:
            return self._static_token
        now = time.monotonic()
        if self._cached_token and now < self._expires_at - 60:
            return self._cached_token
        async with self._lock:
            now = time.monotonic()
            if self._cached_token and now < self._expires_at - 60:
                return self._cached_token
            if self._use_metadata:
                resp = await self._transport(
                    "GET", _METADATA_ENDPOINT, headers={"Metadata-Flavor": "Google"}
                )
            elif self._client_email and self._private_key_pem:
                iat = int(dt.datetime.now(dt.UTC).timestamp())
                header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
                claims = _b64url(
                    json.dumps(
                        {
                            "iss": self._client_email,
                            "scope": _CLOUD_PLATFORM_SCOPE,
                            "aud": _OAUTH_ENDPOINT,
                            "iat": iat,
                            "exp": iat + 3600,
                        },
                        separators=(",", ":"),
                    ).encode()
                )
                signing_input = f"{header}.{claims}".encode("ascii")
                sig = _b64url(self.sign_bytes_rs256(signing_input))
                assertion = f"{header}.{claims}.{sig}"
                form = urllib.parse.urlencode(
                    {
                        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                        "assertion": assertion,
                    }
                ).encode("utf-8")
                resp = await self._transport(
                    "POST",
                    _OAUTH_ENDPOINT,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    body=form,
                )
            else:
                raise ProviderUnavailableError("no GCP token source configured")

            if resp.status >= 400:
                raise ProviderUnavailableError(
                    f"GCP OAuth token request failed with status {resp.status}",
                    vendor_code=resp.status,
                )
            payload = resp.json()
            token = str(payload["access_token"])
            expires_in = int(payload.get("expires_in", 3600))
            self._cached_token = token
            self._expires_at = time.monotonic() + max(60, expires_in)
            return token
