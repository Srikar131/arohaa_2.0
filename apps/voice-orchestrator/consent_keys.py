"""The key service the worker wraps each caller's consent key with: a root key held on this server.

Every caller gets a random 256-bit key of their own (ADR-007). That key is stored in the database
only in wrapped form, sealed with AES-256-GCM under the root key and bound to the tenant and the
caller's key id, so a wrapped key copied to another row cannot be opened. Erasure destroys the
wrapped key, after which the caller's number in the consent ledger can never be read again.

The root key is one line of the worker's secrets file (``CONSENT_ROOT_KEY``, 64 hex characters).
It never leaves the Mumbai server and nothing is sent to any vendor (FR-02). The design names a
cloud key service for the root key; moving to one later means unwrapping each stored key with this
class and wrapping it again there, and ``kms_key_ref`` on each row says which root key sealed it.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Mapping
from typing import Final, Self

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from arohha_contracts.providers import (
    KMS_DEFAULT_PENDING_WINDOW_DAYS,
    DataKey,
    DataResidency,
    KeyDescription,
    KmsInvalidCiphertextError,
    KmsInvalidStateError,
    KmsKeyNotFoundError,
    KmsKeySpec,
)

ROOT_KEY_VARIABLE: Final = "CONSENT_ROOT_KEY"
_ROOT_KEY_BYTES: Final = 32
_NONCE_BYTES: Final = 12
_ENVELOPE_VERSION: Final = b"\x01"
_KEY_SPEC_BYTES: Final[Mapping[str, int]] = {"AES_256": 32, "AES_128": 16}


def _context_bytes(encryption_context: Mapping[str, str]) -> bytes:
    return json.dumps(dict(encryption_context), sort_keys=True, separators=(",", ":")).encode()


class ServerKeyring:
    """Envelope encryption under a root key that stays on this server."""

    def __init__(self, root_key: bytes) -> None:
        if len(root_key) != _ROOT_KEY_BYTES:
            raise ValueError(f"{ROOT_KEY_VARIABLE} must be 64 hex characters (a 256-bit key)")
        self._cipher = AESGCM(root_key)
        # Names the root key without revealing it, so a row records which key sealed it.
        fingerprint = hashlib.sha256(b"arohha/server-keyring/v1|" + root_key).hexdigest()[:16]
        self.key_id: Final = f"server-keyring:{fingerprint}"

    @property
    def adapter_name(self) -> str:
        return "server_keyring"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.INDIA

    @classmethod
    def from_hex(cls, value: str) -> Self:
        try:
            return cls(bytes.fromhex(value.strip()))
        except ValueError:
            raise ValueError(f"{ROOT_KEY_VARIABLE} must be 64 hex characters (a 256-bit key)") from None

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        value = environ.get(ROOT_KEY_VARIABLE, "")
        if not value:
            raise ValueError(f"{ROOT_KEY_VARIABLE} is not set")
        return cls.from_hex(value)

    def _check_key(self, key_id: str) -> None:
        if key_id != self.key_id:
            raise KmsKeyNotFoundError("the server keyring holds no such key")

    async def generate_data_key(
        self,
        key_id: str,
        *,
        encryption_context: Mapping[str, str],
        key_spec: KmsKeySpec = "AES_256",
    ) -> DataKey:
        plaintext = secrets.token_bytes(_KEY_SPEC_BYTES[key_spec])
        blob = await self.encrypt(key_id, plaintext, encryption_context=encryption_context)
        return DataKey(key_id=self.key_id, plaintext=plaintext, ciphertext_blob=blob)

    async def encrypt(self, key_id: str, plaintext: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        self._check_key(key_id)
        nonce = secrets.token_bytes(_NONCE_BYTES)
        sealed = self._cipher.encrypt(nonce, plaintext, _context_bytes(encryption_context))
        return _ENVELOPE_VERSION + nonce + sealed

    async def decrypt(self, ciphertext_blob: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        if ciphertext_blob[:1] != _ENVELOPE_VERSION or len(ciphertext_blob) <= 1 + _NONCE_BYTES:
            raise KmsInvalidCiphertextError("the wrapped key is not in the server keyring's format")
        nonce = ciphertext_blob[1 : 1 + _NONCE_BYTES]
        try:
            return self._cipher.decrypt(
                nonce, ciphertext_blob[1 + _NONCE_BYTES :], _context_bytes(encryption_context)
            )
        except InvalidTag:
            # A different root key, a damaged value, or a wrapped key moved to another row.
            raise KmsInvalidCiphertextError("the wrapped key does not open under this context") from None

    async def schedule_key_deletion(
        self, key_id: str, *, pending_window_days: int = KMS_DEFAULT_PENDING_WINDOW_DAYS
    ) -> KeyDescription:
        # Erasure destroys a caller's own wrapped key in the database. The root key seals every
        # caller's key, so it is never deleted through this call.
        raise KmsInvalidStateError("the server keyring's root key is not deleted through the key service")

    async def describe_key(self, key_id: str) -> KeyDescription:
        self._check_key(key_id)
        return KeyDescription(key_id=self.key_id, state="Enabled")

    async def aclose(self) -> None:
        return None
