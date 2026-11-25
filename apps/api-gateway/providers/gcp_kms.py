"""GCP Cloud KMS in Mumbai (asia-south1) for envelope encryption & crypto-erasure (KeyManagementProvider)."""

from __future__ import annotations

import base64
import datetime as dt
import json
import secrets
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Self

from arohha_contracts.providers import (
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
    ProviderUnavailableError,
)
from providers.gcp_auth import (
    GCP_INDIA_REGION,
    GcpTokenSource,
    HttpJsonResponse,
    http_request,
    require_gcp_india_region,
)

_KMS_API_BASE = "https://cloudkms.googleapis.com/v1"
_KEY_SPEC_BYTES: Mapping[KmsKeySpec, int] = {"AES_256": 32, "AES_128": 16}
_ENVELOPE_TAG = b"\x02"


def _canonical_aad(encryption_context: Mapping[str, str]) -> str:
    aad = json.dumps(dict(encryption_context), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(aad).decode("ascii")


def _wrap_blob(key_id: str, kms_ciphertext: bytes) -> bytes:
    key_bytes = key_id.encode("utf-8")
    return _ENVELOPE_TAG + len(key_bytes).to_bytes(2, "big") + key_bytes + kms_ciphertext


def _unwrap_blob(blob: bytes) -> tuple[str, bytes]:
    if len(blob) < 4 or blob[:1] != _ENVELOPE_TAG:
        raise KmsInvalidCiphertextError(
            "invalid KMS ciphertext envelope", vendor_code="InvalidCiphertextException"
        )
    key_len = int.from_bytes(blob[1:3], "big")
    end = 3 + key_len
    if key_len == 0 or len(blob) <= end:
        raise KmsInvalidCiphertextError(
            "truncated KMS ciphertext envelope", vendor_code="InvalidCiphertextException"
        )
    try:
        key_id = blob[3:end].decode("utf-8")
    except UnicodeDecodeError as err:
        raise KmsInvalidCiphertextError(
            "corrupted key identifier in ciphertext", vendor_code="InvalidCiphertextException"
        ) from err
    return key_id, blob[end:]


def _require_india_kms_resource(key_id: str) -> None:
    if not key_id:
        raise ProviderRejectedError("key_id is required", vendor_code="ValidationException")
    if "/locations/" in key_id and f"/locations/{GCP_INDIA_REGION}/" not in key_id:
        raise ProviderDataResidencyError(f"Cloud KMS key must be in {GCP_INDIA_REGION}, got {key_id!r}")


def _map_kms_http_error(resp: HttpJsonResponse, key_id: str, *, for_decrypt: bool = False) -> None:
    if resp.status == 404:
        raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")
    if resp.status in (409, 412):
        raise KmsInvalidStateError(
            f"key state prevents operation ({resp.status}): {key_id}",
            vendor_code="KMSInvalidStateException",
        )
    if resp.status == 400:
        if for_decrypt:
            raise KmsInvalidCiphertextError(
                "ciphertext or encryption_context failed verification",
                vendor_code="InvalidCiphertextException",
            )
        raise ProviderRejectedError(f"Cloud KMS rejected request ({resp.status})", vendor_code=400)
    if resp.status >= 500 or resp.status == 429:
        raise ProviderUnavailableError(f"Cloud KMS upstream error ({resp.status})", vendor_code=resp.status)
    if resp.status >= 400:
        raise ProviderRejectedError(f"Cloud KMS error ({resp.status})", vendor_code=resp.status)


class GcpKmsProvider:
    """GCP Cloud KMS adapter pinned to Mumbai (``asia-south1``) for DPDP crypto-erasure."""

    adapter_name: ClassVar[str] = "gcp_kms"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        token_source: GcpTokenSource,
        location: str = GCP_INDIA_REGION,
        transport: Callable[..., Any] | None = None,
    ) -> None:
        self._location = require_gcp_india_region(location)
        self._tokens = token_source
        self._transport = transport or http_request

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        location = environ.get("GCP_REGION") or environ.get("GCP_KMS_LOCATION") or GCP_INDIA_REGION
        require_gcp_india_region(location)
        return cls(token_source=GcpTokenSource.from_environ(environ), location=location)

    async def _kms_call(
        self,
        method: str,
        path: str,
        key_id: str,
        payload: Mapping[str, object] | None = None,
        *,
        for_decrypt: bool = False,
    ) -> dict[str, Any]:
        token = await self._tokens.get_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        body: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        resp: HttpJsonResponse = await self._transport(
            method, f"{_KMS_API_BASE}/{path.lstrip('/')}", headers=headers, body=body
        )
        _map_kms_http_error(resp, key_id, for_decrypt=for_decrypt)
        return resp.json() if resp.body else {}

    async def generate_data_key(
        self,
        key_id: str,
        *,
        encryption_context: Mapping[str, str],
        key_spec: KmsKeySpec = "AES_256",
    ) -> DataKey:
        _require_india_kms_resource(key_id)
        size = _KEY_SPEC_BYTES.get(key_spec)
        if size is None:
            raise ProviderRejectedError(f"unknown key spec {key_spec!r}", vendor_code="ValidationException")
        plaintext = secrets.token_bytes(size)
        wrapped = await self.encrypt(key_id, plaintext, encryption_context=encryption_context)
        return DataKey(key_id=key_id, plaintext=plaintext, ciphertext_blob=wrapped)

    async def encrypt(self, key_id: str, plaintext: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        _require_india_kms_resource(key_id)
        data = await self._kms_call(
            "POST",
            f"{key_id}:encrypt",
            key_id,
            {
                "plaintext": base64.b64encode(plaintext).decode("ascii"),
                "additionalAuthenticatedData": _canonical_aad(encryption_context),
            },
        )
        kms_ct = base64.b64decode(str(data["ciphertext"]))
        return _wrap_blob(key_id, kms_ct)

    async def decrypt(self, ciphertext_blob: bytes, *, encryption_context: Mapping[str, str]) -> bytes:
        key_id, kms_ct = _unwrap_blob(ciphertext_blob)
        _require_india_kms_resource(key_id)
        data = await self._kms_call(
            "POST",
            f"{key_id}:decrypt",
            key_id,
            {
                "ciphertext": base64.b64encode(kms_ct).decode("ascii"),
                "additionalAuthenticatedData": _canonical_aad(encryption_context),
            },
            for_decrypt=True,
        )
        return base64.b64decode(str(data["plaintext"]))

    async def schedule_key_deletion(
        self, key_id: str, *, pending_window_days: int = KMS_DEFAULT_PENDING_WINDOW_DAYS
    ) -> KeyDescription:
        _require_india_kms_resource(key_id)
        if not KMS_MIN_PENDING_WINDOW_DAYS <= pending_window_days <= KMS_MAX_PENDING_WINDOW_DAYS:
            raise ProviderRejectedError(
                "PendingWindowInDays must be between 7 and 30", vendor_code="ValidationException"
            )
        versions_resp = await self._kms_call("GET", f"{key_id}/cryptoKeyVersions", key_id)
        versions = versions_resp.get("cryptoKeyVersions") or []
        if not versions:
            raise KmsKeyNotFoundError(f"key not found: {key_id}", vendor_code="NotFoundException")
        deletion_date: dt.datetime | None = None
        for ver in versions:
            ver_state = str(ver.get("state", ""))
            if ver_state in ("DESTROY_SCHEDULED", "DESTROYED"):
                raise KmsInvalidStateError(
                    f"key version already pending destruction: {key_id}",
                    vendor_code="KMSInvalidStateException",
                )
            ver_name = str(ver["name"])
            destroyed = await self._kms_call("POST", f"{ver_name}:destroy", key_id, {})
            if destroyed.get("destroyTime"):
                deletion_date = dt.datetime.fromisoformat(
                    str(destroyed["destroyTime"]).replace("Z", "+00:00")
                )
        if deletion_date is None:
            deletion_date = dt.datetime.now(dt.UTC) + dt.timedelta(days=pending_window_days)
        return KeyDescription(
            key_id=key_id,
            state="PendingDeletion",
            deletion_date=deletion_date,
            pending_window_days=pending_window_days,
        )

    async def describe_key(self, key_id: str) -> KeyDescription:
        _require_india_kms_resource(key_id)
        data = await self._kms_call("GET", key_id, key_id)
        primary = data.get("primary") or {}
        raw_state = str(primary.get("state", "ENABLED"))
        state_map: Mapping[str, KmsKeyState] = {
            "ENABLED": "Enabled",
            "DISABLED": "Disabled",
            "DESTROY_SCHEDULED": "PendingDeletion",
            "DESTROYED": "PendingDeletion",
        }
        state: KmsKeyState = state_map.get(raw_state, "Unavailable")
        deletion_date = (
            dt.datetime.fromisoformat(str(primary["destroyTime"]).replace("Z", "+00:00"))
            if primary.get("destroyTime")
            else None
        )
        return KeyDescription(
            key_id=key_id,
            state=state,
            deletion_date=deletion_date,
            pending_window_days=None,
        )

    async def aclose(self) -> None:
        return None
