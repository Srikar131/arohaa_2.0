"""GCP Cloud Storage in Mumbai (asia-south1) with CMEK and V4 signed URLs (ObjectStorageProvider)."""

from __future__ import annotations

import datetime as dt
import hashlib
import urllib.parse
from collections.abc import Callable, Mapping
from typing import Any, ClassVar, Self

from arohha_contracts.providers import (
    S3_MAX_KEY_BYTES,
    S3_MAX_PRESIGN_SECONDS,
    DataResidency,
    ObjectInfo,
    ProviderDataResidencyError,
    ProviderRejectedError,
    ProviderUnavailableError,
    PutObjectRequest,
    PutObjectResult,
    StoredObject,
)
from providers.gcp_auth import (
    GCP_INDIA_REGION,
    GcpTokenSource,
    HttpJsonResponse,
    http_request,
    require_gcp_india_region,
)

_GCS_API_BASE = "https://storage.googleapis.com/storage/v1"
_GCS_UPLOAD_BASE = "https://storage.googleapis.com/upload/storage/v1"


def _require_india_kms_key(kms_key_id: str) -> None:
    if "/locations/" in kms_key_id and f"/locations/{GCP_INDIA_REGION}/" not in kms_key_id:
        raise ProviderDataResidencyError(
            f"CMEK key must reside in GCP {GCP_INDIA_REGION}, got {kms_key_id!r}"
        )


def _parse_rfc3339(value: object) -> dt.datetime:
    if isinstance(value, str) and value:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt.datetime.now(dt.UTC)


class GcsObjectStorageProvider:
    """GCS JSON API adapter pinned to GCP Mumbai (``asia-south1``) with Cloud KMS CMEK."""

    adapter_name: ClassVar[str] = "gcp_gcs"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        token_source: GcpTokenSource,
        location: str = GCP_INDIA_REGION,
        transport: Callable[..., Any] | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._location = require_gcp_india_region(location)
        self._tokens = token_source
        self._transport = transport or http_request
        self._now = now

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        location = environ.get("GCP_REGION") or environ.get("GCS_LOCATION") or GCP_INDIA_REGION
        require_gcp_india_region(location)
        return cls(token_source=GcpTokenSource.from_environ(environ), location=location)

    @staticmethod
    def _validate_location(bucket: str, key: str) -> None:
        if not bucket:
            raise ProviderRejectedError("bucket is required", vendor_code="InvalidBucketName")
        if not key or len(key.encode("utf-8")) > S3_MAX_KEY_BYTES:
            raise ProviderRejectedError(
                f"the object key must be 1 to {S3_MAX_KEY_BYTES} bytes", vendor_code="KeyTooLongError"
            )

    async def _authed_headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        token = await self._tokens.get_token()
        headers = {"Authorization": f"Bearer {token}"}
        if extra:
            headers.update(extra)
        return headers

    @staticmethod
    def _raise_for_status(resp: HttpJsonResponse, bucket: str, key: str = "") -> None:
        if resp.status == 404:
            raise ProviderRejectedError(f"no such key: {bucket}/{key}", vendor_code="NoSuchKey")
        if resp.status >= 500 or resp.status == 429:
            raise ProviderUnavailableError(f"GCS upstream error ({resp.status})", vendor_code=resp.status)
        if resp.status >= 400:
            raise ProviderRejectedError(f"GCS rejected request ({resp.status})", vendor_code=resp.status)

    @staticmethod
    def _info_from_meta(bucket: str, meta: Mapping[str, Any]) -> ObjectInfo:
        raw_meta = meta.get("metadata") or {}
        return ObjectInfo(
            bucket=str(meta.get("bucket", bucket)),
            key=str(meta["name"]),
            etag=str(meta.get("etag", "")),
            version_id=str(meta.get("generation", "1")),
            size_bytes=int(meta.get("size", 0)),
            content_type=str(meta.get("contentType", "application/octet-stream")),
            last_modified=_parse_rfc3339(meta.get("updated") or meta.get("timeCreated")),
            metadata={str(k): str(v) for k, v in raw_meta.items()} if isinstance(raw_meta, Mapping) else {},
        )

    async def put_object(self, request: PutObjectRequest) -> PutObjectResult:
        self._validate_location(request.bucket, request.key)
        if not request.kms_key_id:
            raise ProviderRejectedError(
                "CMEK kms_key_id is required for every put", vendor_code="AccessDenied"
            )
        _require_india_kms_key(request.kms_key_id)

        query = urllib.parse.urlencode(
            {
                "uploadType": "media",
                "name": request.key,
                "kmsKeyName": request.kms_key_id,
            }
        )
        headers = await self._authed_headers({"Content-Type": request.content_type})
        body = bytes(request.body)
        resp: HttpJsonResponse = await self._transport(
            "POST",
            f"{_GCS_UPLOAD_BASE}/b/{urllib.parse.quote(request.bucket, safe='')}/o?{query}",
            headers=headers,
            body=body,
        )
        self._raise_for_status(resp, request.bucket, request.key)
        meta = resp.json()
        if request.metadata:
            patch_headers = await self._authed_headers({"Content-Type": "application/json"})
            b_q = urllib.parse.quote(request.bucket, safe="")
            k_q = urllib.parse.quote(request.key, safe="")
            await self._transport(
                "PATCH",
                f"{_GCS_API_BASE}/b/{b_q}/o/{k_q}",
                headers=patch_headers,
                body=json_bytes({"metadata": dict(request.metadata)}),
            )
        return PutObjectResult(
            bucket=request.bucket,
            key=request.key,
            etag=str(meta.get("etag", f'"{hashlib.sha256(body).hexdigest()[:32]}"')),
            version_id=str(meta.get("generation", "1")),
            size_bytes=int(meta.get("size", len(body))),
            kms_key_id=str(meta.get("kmsKeyName") or request.kms_key_id),
        )

    async def get_object(self, bucket: str, key: str) -> StoredObject:
        info = await self.head_object(bucket, key)
        headers = await self._authed_headers()
        b_q = urllib.parse.quote(bucket, safe="")
        k_q = urllib.parse.quote(key, safe="")
        resp: HttpJsonResponse = await self._transport(
            "GET",
            f"{_GCS_API_BASE}/b/{b_q}/o/{k_q}?alt=media",
            headers=headers,
        )
        self._raise_for_status(resp, bucket, key)
        return StoredObject(info=info, body=resp.body)

    async def head_object(self, bucket: str, key: str) -> ObjectInfo:
        self._validate_location(bucket, key)
        headers = await self._authed_headers()
        resp: HttpJsonResponse = await self._transport(
            "GET",
            f"{_GCS_API_BASE}/b/{urllib.parse.quote(bucket, safe='')}/o/{urllib.parse.quote(key, safe='')}",
            headers=headers,
        )
        self._raise_for_status(resp, bucket, key)
        return self._info_from_meta(bucket, resp.json())

    async def delete_object(self, bucket: str, key: str) -> None:
        self._validate_location(bucket, key)
        headers = await self._authed_headers()
        resp: HttpJsonResponse = await self._transport(
            "DELETE",
            f"{_GCS_API_BASE}/b/{urllib.parse.quote(bucket, safe='')}/o/{urllib.parse.quote(key, safe='')}",
            headers=headers,
        )
        if resp.status == 404:
            return None
        self._raise_for_status(resp, bucket, key)

    async def list_objects(self, bucket: str, prefix: str = "", limit: int = 1000) -> list[ObjectInfo]:
        if not bucket:
            raise ProviderRejectedError("bucket is required", vendor_code="InvalidBucketName")
        headers = await self._authed_headers()
        query = urllib.parse.urlencode({"prefix": prefix, "maxResults": str(max(1, limit))})
        resp: HttpJsonResponse = await self._transport(
            "GET",
            f"{_GCS_API_BASE}/b/{urllib.parse.quote(bucket, safe='')}/o?{query}",
            headers=headers,
        )
        self._raise_for_status(resp, bucket)
        payload = resp.json()
        items = payload.get("items") or []
        return [self._info_from_meta(bucket, item) for item in items[:limit]]

    def presign_get_url(self, bucket: str, key: str, expires_in_seconds: int) -> str:
        self._validate_location(bucket, key)
        if not 1 <= expires_in_seconds <= S3_MAX_PRESIGN_SECONDS:
            raise ProviderRejectedError(
                f"expires_in_seconds must be 1 to {S3_MAX_PRESIGN_SECONDS}", vendor_code="InvalidArgument"
            )
        client_email = self._tokens.client_email
        if not client_email:
            raise ProviderRejectedError(
                "GCP service account client_email required for GCS V4 signed URLs",
                vendor_code="MissingServiceAccount",
            )
        now = self._now().astimezone(dt.UTC)
        datestamp = now.strftime("%Y%m%d")
        timestamp = now.strftime("%Y%m%dT%H%M%SZ")
        scope = f"{datestamp}/auto/storage/goog4_request"
        credential = f"{client_email}/{scope}"
        canonical_uri = f"/{urllib.parse.quote(bucket, safe='')}/{urllib.parse.quote(key, safe='/')}"
        params = sorted(
            [
                ("X-Goog-Algorithm", "GOOG4-RSA-SHA256"),
                ("X-Goog-Credential", credential),
                ("X-Goog-Date", timestamp),
                ("X-Goog-Expires", str(expires_in_seconds)),
                ("X-Goog-SignedHeaders", "host"),
            ]
        )
        canonical_query = "&".join(
            f"{urllib.parse.quote(k, safe='')}={urllib.parse.quote(v, safe='')}" for k, v in params
        )
        canonical_request = (
            f"GET\n{canonical_uri}\n{canonical_query}\nhost:storage.googleapis.com\n\nhost\nUNSIGNED-PAYLOAD"
        )
        req_hash = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
        string_to_sign = f"GOOG4-RSA-SHA256\n{timestamp}\n{scope}\n{req_hash}"
        signature_hex = self._tokens.sign_bytes_rs256(string_to_sign.encode("utf-8")).hex()
        return f"https://storage.googleapis.com{canonical_uri}?{canonical_query}&X-Goog-Signature={signature_hex}"

    async def aclose(self) -> None:
        return None


def json_bytes(data: Mapping[str, object]) -> bytes:
    import json

    return json.dumps(data, separators=(",", ":")).encode("utf-8")
