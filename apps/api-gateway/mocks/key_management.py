"""Local stand-in for AWS KMS in ``ap-south-1`` (FR-02, FR-10, ADR-007). MOCK_PROVIDER_NOT_FOR_PROD.

Behaviour carried over from the AWS KMS API reference, checked 2026-11-09: ``GenerateDataKey`` with
``KeySpec`` or an encryption context, ``Decrypt`` that fails with an invalid-ciphertext error when
the context differs, and ``ScheduleKeyDeletion`` with a 7 to 30 day window after which the key is
gone. Crypto-erasure (ADR-007) is tested against this: once the window passes, ciphertext
wrapped under the key can never be opened again.

Ciphertext here is an HMAC-SHA256 stream with an encrypt-then-MAC tag over the key id, nonce,
ciphertext and encryption context. It uses only the standard library because it is a mock.
It is not a claim about real KMS internals, and no network connection is opened.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import ClassVar, Self

from arohha_contracts.providers import (
    AWS_INDIA_REGION,
    KMS_DEFAULT_PENDING_WINDOW_DAYS,
    KMS_MAX_PENDING_WINDOW_DAYS,
    KMS_MIN_PENDING_WINDOW_DAYS,
    DataKey,
    DataResidency,
    KeyDescription,
    KmsInvalidCiphertextError,
    KmsInvalidStateError,
    KmsKeyNotFoundError,
    KmsKeySpec,
    KmsKeyState,
    ProviderDataResidencyError,
    ProviderRejectedError,
)
from mocks.chaos import ChaosProfile

_KEY_SPEC_BYTES: Mapping[KmsKeySpec, int] = {"AES_256": 32, "AES_128": 16}
_ENVELOPE_VERSION = 1
_NONCE_BYTES = 16
_TAG_BYTES = 32


def _context_bytes(encryption_context: Mapping[str, str]) -> bytes:
    return json.dumps(dict(encryption_context), sort_keys=True, separators=(",", ":")).encode()


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    stream = bytearray()
    counter = 0
    while len(stream) < length:
        stream += hmac.new(key, b"enc" + nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(stream[:length])


def _seal(key_id: str, key: bytes, plaintext: bytes, encryption_context: Mapping[str, str]) -> bytes:
    key_id_bytes = key_id.encode()
    header = bytes([_ENVELOPE_VERSION]) + len(key_id_bytes).to_bytes(2, "big") + key_id_bytes
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = bytes(a ^ b for a, b in zip(plaintext, _keystream(key, nonce, len(plaintext)), strict=True))
    tag = hmac.new(
        key, b"mac" + header + nonce + ciphertext + _context_bytes(encryption_context), hashlib.sha256
    )
    return header + nonce + ciphertext + tag.digest()


def _parse(blob: bytes) -> tuple[str, bytes, bytes, bytes, bytes]:
    if len(blob) < 3 + _NONCE_BYTES + _TAG_BYTES or blob[0] != _ENVELOPE_VERSION:
        raise KmsInvalidCiphertextError(
            "the ciphertext is not a valid envelope", vendor_code="InvalidCiphertextException"
        )
    key_id_length = int.from_bytes(blob[1:3], "big")
    header_end = 3 + key_id_length
    if len(blob) < header_end + _NONCE_BYTES + _TAG_BYTES:
        raise KmsInvalidCiphertextError(
            "the ciphertext is truncated", vendor_code="InvalidCiphertextException"
        )
    key_id = blob[3:header_end].decode()
    nonce = blob[header_end : header_end + _NONCE_BYTES]
    ciphertext = blob[header_end + _NONCE_BYTES : -_TAG_BYTES]
    tag = blob[-_TAG_BYTES:]
    return key_id, blob[:header_end], nonce, ciphertext, tag


@dataclass(slots=True)
class _Key:
    material: bytes
    state: KmsKeyState = "Enabled"
    deletion_date: dt.datetime | None = None
    pending_window_days: int | None = None


class LocalKmsMock:
    """A KMS with in-memory keys. Key material never leaves this object."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "local_kms_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        region: str = AWS_INDIA_REGION,
        chaos: ChaosProfile | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        if region != AWS_INDIA_REGION:
            raise ProviderDataResidencyError(f"KMS must be in {AWS_INDIA_REGION}, got {region!r} (FR-02)")
        self._region = region
        self._chaos = chaos or ChaosProfile()
        self._now = now
        self._keys: dict[str, _Key] = {}
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        mock = cls(region=environ.get("AWS_REGION", "").strip() or AWS_INDIA_REGION)
        configured_key = environ.get("AWS_KMS_DPDP_KEY_ARN", "").strip()
        if configured_key and not configured_key.startswith("<"):
            mock.add_key(configured_key)
        return mock

    def create_key(self) -> str:
        """Create a key and return its ARN."""
        key_id = f"arn:aws:kms:{self._region}:000000000000:key/{uuid.uuid4()}"
        self.add_key(key_id)
        return key_id

    def add_key(self, key_id: str) -> None:
        """Register a key under a given ARN. ARNs outside ``ap-south-1`` are refused (FR-02)."""
        self._require_india(key_id)
        self._keys.setdefault(key_id, _Key(material=secrets.token_bytes(32)))

    def _require_india(self, key_id: str) -> None:
        if key_id.startswith("arn:") and not key_id.startswith(f"arn:aws:kms:{AWS_INDIA_REGION}:"):
            raise ProviderDataResidencyError(f"the key is outside {AWS_INDIA_REGION} (FR-02)")

    def _usable_key(self, key_id: str) -> _Key:
        self._require_india(key_id)
        key = self._keys.get(key_id)
        if key is None:
            raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")
        self._retire_if_due(key_id, key)
        if key.state != "Enabled":
            raise KmsInvalidStateError(
                f"key is {key.state}: {key_id}", vendor_code="KMSInvalidStateException"
            )
        return key

    def _retire_if_due(self, key_id: str, key: _Key) -> None:
        if (
            key.state == "PendingDeletion"
            and key.deletion_date is not None
            and self._now() >= key.deletion_date
        ):
            del self._keys[key_id]
            raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")

    async def generate_data_key(
        self,
        key_id: str,
        *,
        encryption_context: Mapping[str, str],
        key_spec: KmsKeySpec = "AES_256",
    ) -> DataKey:
        await self._chaos.before_call("generate_data_key")
        key = self._usable_key(key_id)
        if key_spec not in _KEY_SPEC_BYTES:
            raise ProviderRejectedError(f"unknown key spec {key_spec!r}", vendor_code="ValidationException")
        plaintext = secrets.token_bytes(_KEY_SPEC_BYTES[key_spec])
        blob = _seal(key_id, key.material, plaintext, encryption_context)
        self._chaos.after_effect("generate_data_key")
        return DataKey(key_id=key_id, plaintext=plaintext, ciphertext_blob=blob)

    async def encrypt(self, key_id: str, plaintext: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        await self._chaos.before_call("encrypt")
        return _seal(key_id, self._usable_key(key_id).material, plaintext, encryption_context)

    async def decrypt(self, ciphertext_blob: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        await self._chaos.before_call("decrypt")
        key_id, header, nonce, ciphertext, tag = _parse(ciphertext_blob)
        key = self._usable_key(key_id)
        expected = hmac.new(
            key.material,
            b"mac" + header + nonce + ciphertext + _context_bytes(encryption_context),
            hashlib.sha256,
        ).digest()
        if not hmac.compare_digest(tag, expected):
            raise KmsInvalidCiphertextError(
                "the ciphertext or the encryption context does not match",
                vendor_code="InvalidCiphertextException",
            )
        return bytes(
            a ^ b for a, b in zip(ciphertext, _keystream(key.material, nonce, len(ciphertext)), strict=True)
        )

    async def schedule_key_deletion(
        self, key_id: str, *, pending_window_days: int = KMS_DEFAULT_PENDING_WINDOW_DAYS
    ) -> KeyDescription:
        await self._chaos.before_call("schedule_key_deletion")
        if not KMS_MIN_PENDING_WINDOW_DAYS <= pending_window_days <= KMS_MAX_PENDING_WINDOW_DAYS:
            raise ProviderRejectedError(
                "PendingWindowInDays must be between 7 and 30", vendor_code="ValidationException"
            )
        self._require_india(key_id)
        key = self._keys.get(key_id)
        if key is None:
            raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")
        self._retire_if_due(key_id, key)
        if key.state == "PendingDeletion":
            raise KmsInvalidStateError(
                f"key is already PendingDeletion: {key_id}", vendor_code="KMSInvalidStateException"
            )
        key.state = "PendingDeletion"
        key.deletion_date = self._now() + dt.timedelta(days=pending_window_days)
        key.pending_window_days = pending_window_days
        self._chaos.after_effect("schedule_key_deletion")
        return KeyDescription(
            key_id=key_id,
            state="PendingDeletion",
            deletion_date=key.deletion_date,
            pending_window_days=pending_window_days,
        )

    async def describe_key(self, key_id: str) -> KeyDescription:
        await self._chaos.before_call("describe_key")
        self._require_india(key_id)
        key = self._keys.get(key_id)
        if key is None:
            raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")
        self._retire_if_due(key_id, key)
        return KeyDescription(
            key_id=key_id,
            state=key.state,
            deletion_date=key.deletion_date,
            pending_window_days=key.pending_window_days,
        )

    async def aclose(self) -> None:
        self.closed = True
