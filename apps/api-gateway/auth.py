"""Stateless HMAC-SHA256 customer session tokens with strict tenant isolation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from dataclasses import dataclass

CUSTOMER_ROLES: frozenset[str] = frozenset({"TENANT_OWNER", "TENANT_OPERATOR", "TENANT_DEVELOPER"})
_DEFAULT_TTL_SECONDS = 8 * 3600
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32


def hash_password(password: str) -> str:
    """Hash a user password with a random 16-byte salt using scrypt."""
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Verify a plaintext password against a stored ``scrypt$...`` hash in constant time."""
    if not stored_hash or not password:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False
    try:
        salt = bytes.fromhex(parts[1])
        expected = bytes.fromhex(parts[2])
    except ValueError:
        return False
    computed = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(computed, expected)


class CustomerAuthError(ValueError):
    """Raised when a customer session token is missing, malformed, or expired."""


@dataclass(frozen=True, slots=True)
class CustomerSession:
    tenant_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    issued_at: int
    expires_at: int


def _b64_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64_decode(raw: str) -> bytes:
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(raw + padding)


def extract_bearer_token(header: str | None) -> str | None:
    """Extract the bearer token from an Authorization header, case-insensitive."""
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    cleaned = token.strip()
    return cleaned or None


def issue_customer_token(
    *,
    secret: str,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str = "TENANT_OWNER",
    ttl_seconds: int = _DEFAULT_TTL_SECONDS,
    now: int | None = None,
) -> str:
    if not secret:
        raise CustomerAuthError("customer session secret is not configured")
    if role not in CUSTOMER_ROLES:
        raise CustomerAuthError(f"unsupported customer role: {role!r}")
    iat = int(time.time()) if now is None else now
    exp = iat + max(60, ttl_seconds)
    header = _b64_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = _b64_encode(
        json.dumps(
            {
                "tenant_id": str(tenant_id),
                "sub": str(user_id),
                "role": role,
                "iat": iat,
                "exp": exp,
            },
            separators=(",", ":"),
        ).encode()
    )
    signing_input = f"{header}.{claims}".encode("ascii")
    sig = _b64_encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{header}.{claims}.{sig}"


def verify_customer_token(token: str, *, secret: str, now: int | None = None) -> CustomerSession:
    if not secret:
        raise CustomerAuthError("customer session secret is not configured")
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise CustomerAuthError("malformed session token")
    header_b64, claims_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{claims_b64}".encode("ascii")
    expected_sig = _b64_encode(hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(expected_sig, sig_b64):
        raise CustomerAuthError("invalid session token signature")
    try:
        claims = json.loads(_b64_decode(claims_b64).decode("utf-8"))
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
        user_id = uuid.UUID(str(claims["sub"]))
        role = str(claims["role"])
        iat = int(claims["iat"])
        exp = int(claims["exp"])
    except (ValueError, KeyError, TypeError) as err:
        raise CustomerAuthError("invalid session token claims") from err
    if role not in CUSTOMER_ROLES:
        raise CustomerAuthError("invalid session role")
    current = int(time.time()) if now is None else now
    if current >= exp:
        raise CustomerAuthError("session token expired")
    return CustomerSession(
        tenant_id=tenant_id,
        user_id=user_id,
        role=role,
        issued_at=iat,
        expires_at=exp,
    )
