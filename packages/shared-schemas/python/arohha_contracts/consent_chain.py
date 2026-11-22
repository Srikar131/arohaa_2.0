"""Consent evidence and crypto-erasure primitives (ADR-007). No database and no network here.

Keys. Each principal (one pairing of tenant and phone number) has one random 256-bit key, held
wrapped by the key service. Two working keys are derived from it with HKDF-SHA256: one encrypts
the phone number (AES-256-GCM) and one produces the opaque token stored in the immutable ledger
(HMAC-SHA256). Destroying the wrapped key makes both unreachable, so neither can be turned back
into a phone number by anyone.

Chain. Each tenant's consent rows form an HMAC-SHA256 chain (SC-081). A row's signature covers its
metadata, the opaque token and the principal's key id, never the phone number or its ciphertext, so
erasure changes nothing the chain covers and the chain keeps verifying.

Nothing in this module returns or logs a phone number except ``decrypt_phone``. Errors hold no
caller data.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import importlib
import json
import secrets
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

__all__ = [
    "CHAIN_FIELDS",
    "CHAIN_PAYLOAD_VERSION",
    "ZERO_SIGNATURE",
    "ChainReport",
    "ConsentCryptoUnavailableError",
    "PhoneDecryptionError",
    "PrincipalKeyDestroyedError",
    "PrincipalKeys",
    "canonical_chain_payload",
    "chain_signature",
    "decrypt_phone",
    "derive_principal_keys",
    "encrypt_phone",
    "hkdf_sha256",
    "phone_lookup_hash",
    "phone_token",
    "tenant_chain_key",
    "tenant_lookup_key",
    "verify_chain",
]

ZERO_SIGNATURE = "0" * 64
# Version 2 added ``data_principal_key_id`` (SC-269, RT2-05). Nothing is in production yet, so no
# version 1 chain exists anywhere that would need migrating (brief P0-B5-F2).
CHAIN_PAYLOAD_VERSION = 2
# ADR-007 section 7. The token and the principal's key id are included so that a record stays bound
# to one principal: erasure and reads reach a person through the key id, so a row must not be movable
# to someone else unnoticed. The phone number and its ciphertext are deliberately absent.
CHAIN_FIELDS: tuple[str, ...] = (
    "tenant_id",
    "consent_id",
    "chain_seq",
    "chain_key_version",
    "call_id",
    "direction",
    "trai_series_used",
    "dl_template_id",
    "a2p_declaration_ref",
    "ai_disclosure_played",
    "disclosure_timestamp_ms",
    "consent_purpose",
    "retention_expires_at",
    "created_at",
    "data_principal_phone_hash",
    "data_principal_key_id",
)

_PRINCIPAL_KEY_BYTES = 32
_GCM_NONCE_BYTES = 12


class ConsentCryptoUnavailableError(RuntimeError):
    """AES-256-GCM needs the ``cryptography`` package, which is not installed."""


class PrincipalKeyDestroyedError(RuntimeError):
    """The per-principal key has been destroyed. The phone number can no longer be read."""


class PhoneDecryptionError(RuntimeError):
    """The ciphertext does not open under this key and these identifiers."""


@dataclass(frozen=True, slots=True)
class PrincipalKeys:
    encryption_key: bytes
    token_key: bytes


@dataclass(frozen=True, slots=True)
class ChainReport:
    """What a chain check found. Problems name sequence numbers only, never caller data."""

    rows_checked: int
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


def hkdf_sha256(key_material: bytes, *, info: bytes, length: int = 32, salt: bytes = b"") -> bytes:
    """HKDF-SHA256 extract and expand (RFC 5869)."""
    if not key_material:
        raise ValueError("key material must not be empty")
    if not 0 < length <= 255 * 32:
        raise ValueError("HKDF output length is out of range")
    pseudo_random_key = hmac.new(salt or bytes(32), key_material, hashlib.sha256).digest()
    output = b""
    block = b""
    for counter in range(1, 256):
        if len(output) >= length:
            break
        block = hmac.new(pseudo_random_key, block + info + bytes([counter]), hashlib.sha256).digest()
        output += block
    return output[:length]


def derive_principal_keys(principal_key: bytes) -> PrincipalKeys:
    """The two working keys of one principal. Fixed labels keep them independent of each other."""
    if len(principal_key) != _PRINCIPAL_KEY_BYTES:
        raise ValueError("the per-principal key must be 32 bytes")
    return PrincipalKeys(
        encryption_key=hkdf_sha256(principal_key, info=b"arohha/consent/phone-encrypt/v1"),
        token_key=hkdf_sha256(principal_key, info=b"arohha/consent/phone-token/v1"),
    )


def tenant_lookup_key(lookup_master: bytes, tenant_id: uuid.UUID) -> bytes:
    """``K_lookup`` for one tenant (ADR-007 section 4)."""
    return hkdf_sha256(lookup_master, info=b"arohha/consent/lookup/v1|" + tenant_id.bytes)


def tenant_chain_key(chain_master: bytes, tenant_id: uuid.UUID) -> bytes:
    """``K_chain`` for one tenant (ADR-007 section 4)."""
    return hkdf_sha256(chain_master, info=b"arohha/consent/chain/v1|" + tenant_id.bytes)


def phone_lookup_hash(lookup_key: bytes, e164: str) -> str:
    """``HMAC(K_lookup, E.164)``: stored in the mutable key table, deleted on erasure."""
    return hmac.new(lookup_key, e164.encode("ascii"), hashlib.sha256).hexdigest()


def phone_token(keys: PrincipalKeys, e164: str) -> str:
    """``HMAC(K_P_mac, E.164)``: the opaque token in the ledger (SC-041). Dies with the key."""
    return hmac.new(keys.token_key, e164.encode("ascii"), hashlib.sha256).hexdigest()


def _aes_gcm(key: bytes) -> Any:
    try:
        module = importlib.import_module("cryptography.hazmat.primitives.ciphers.aead")
    except ImportError as error:
        raise ConsentCryptoUnavailableError(
            "AES-256-GCM needs the cryptography package, which is not installed"
        ) from error
    return module.AESGCM(key)


def _phone_aad(tenant_id: uuid.UUID, consent_id: uuid.UUID) -> bytes:
    return b"arohha/consent/phone/v1|" + tenant_id.bytes + consent_id.bytes


def encrypt_phone(keys: PrincipalKeys, e164: str, *, tenant_id: uuid.UUID, consent_id: uuid.UUID) -> bytes:
    """AES-256-GCM with a random 96-bit nonce, bound to this tenant and consent record.

    The stored value is nonce, ciphertext and tag together. A ciphertext copied to another row
    or tenant will not decrypt.
    """
    nonce = secrets.token_bytes(_GCM_NONCE_BYTES)
    sealed: bytes = _aes_gcm(keys.encryption_key).encrypt(
        nonce, e164.encode("ascii"), _phone_aad(tenant_id, consent_id)
    )
    return nonce + sealed


def decrypt_phone(keys: PrincipalKeys, sealed: bytes, *, tenant_id: uuid.UUID, consent_id: uuid.UUID) -> str:
    """Open a stored phone number, or raise ``PhoneDecryptionError``. The error holds no data."""
    nonce, ciphertext = sealed[:_GCM_NONCE_BYTES], sealed[_GCM_NONCE_BYTES:]
    try:
        plaintext: bytes = _aes_gcm(keys.encryption_key).decrypt(
            nonce, ciphertext, _phone_aad(tenant_id, consent_id)
        )
    except ConsentCryptoUnavailableError:
        raise
    except Exception as error:
        raise PhoneDecryptionError("the phone ciphertext could not be opened") from error
    return plaintext.decode("ascii")


def _canonical_value(value: object) -> object:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            raise TypeError("chain timestamps must carry a timezone")
        return value.astimezone(dt.UTC).isoformat(timespec="microseconds")
    raise TypeError(f"{type(value).__name__} is not a canonical chain value")


def canonical_chain_payload(row: Mapping[str, Any]) -> bytes:
    """The exact bytes the signature covers: sorted keys, no spaces, UTC microsecond timestamps."""
    payload: dict[str, object] = {"payload_version": CHAIN_PAYLOAD_VERSION}
    for name in CHAIN_FIELDS:
        payload[name] = _canonical_value(row[name])
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def chain_signature(chain_key: bytes, prev_signature: str, payload: bytes) -> str:
    """``HMAC-SHA256(K_chain, prev_signature + newline + payload)`` as lowercase hex (SC-081)."""
    return hmac.new(chain_key, prev_signature.encode("ascii") + b"\n" + payload, hashlib.sha256).hexdigest()


def verify_chain(
    rows: Iterable[Mapping[str, Any]],
    chain_key_for_version: Callable[[int], bytes],
) -> ChainReport:
    """Check sequence, links and signatures of one tenant's rows, in ``chain_seq`` order.

    Catches an edited row, a reordered row, a row removed from the middle and a forged row. It
    cannot catch deletion of the newest rows on its own: that needs the anchored chain head.
    """
    problems: list[str] = []
    expected_seq = 1
    expected_prev = ZERO_SIGNATURE
    checked = 0
    for row in rows:
        checked += 1
        seq = row["chain_seq"]
        if seq != expected_seq:
            problems.append(f"chain_seq {seq}: expected {expected_seq}")
        if row["prev_signature"] != expected_prev:
            problems.append(f"chain_seq {seq}: previous signature does not match")
        computed = chain_signature(
            chain_key_for_version(row["chain_key_version"]),
            row["prev_signature"],
            canonical_chain_payload(row),
        )
        if not hmac.compare_digest(computed, row["consent_artifact_signature"]):
            problems.append(f"chain_seq {seq}: signature does not match")
        expected_seq = seq + 1
        expected_prev = row["consent_artifact_signature"]
    return ChainReport(rows_checked=checked, problems=tuple(problems))
