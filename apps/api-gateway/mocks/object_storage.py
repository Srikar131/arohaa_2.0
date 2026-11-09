"""Local stand-in for S3 in ``ap-south-1`` (FR-02, FR-10). MOCK_PROVIDER_NOT_FOR_PROD.

Objects live in memory. Rules carried over from AWS's documentation, checked 2026-11-09:
SSE-KMS names its key per request, object keys are at most 1,024 UTF-8 bytes, presigned URLs
last at most seven days. Any configuration outside ``ap-south-1`` stops the adapter at start-up,
because FR-02 forbids it. Presigned URLs use the ``.invalid`` domain and cannot be fetched.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import ClassVar, Self
from urllib.parse import quote

from arohha_contracts.providers import (
    AWS_INDIA_REGION,
    S3_MAX_KEY_BYTES,
    S3_MAX_PRESIGN_SECONDS,
    DataResidency,
    ObjectInfo,
    ProviderDataResidencyError,
    ProviderRejectedError,
    PutObjectRequest,
    PutObjectResult,
    StoredObject,
)
from mocks.chaos import ChaosProfile


@dataclass(frozen=True, slots=True)
class _Stored:
    info: ObjectInfo
    body: bytes
    kms_key_id: str
    encryption_context: Mapping[str, str]


def _require_india_key(kms_key_id: str) -> None:
    if kms_key_id.startswith("arn:") and not kms_key_id.startswith(f"arn:aws:kms:{AWS_INDIA_REGION}:"):
        raise ProviderDataResidencyError(f"KMS key is outside {AWS_INDIA_REGION} (FR-02)")


class LocalObjectStorageMock:
    """Stores objects in memory, one version per key, last write wins."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "local_object_storage_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        region: str = AWS_INDIA_REGION,
        chaos: ChaosProfile | None = None,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        if region != AWS_INDIA_REGION:
            raise ProviderDataResidencyError(f"object storage must be in {AWS_INDIA_REGION}, got {region!r}")
        self._region = region
        self._chaos = chaos or ChaosProfile()
        self._now = now
        self._objects: dict[tuple[str, str], _Stored] = {}
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls(region=environ.get("AWS_REGION", "").strip() or AWS_INDIA_REGION)

    @staticmethod
    def _validate_location(bucket: str, key: str) -> None:
        if not bucket:
            raise ProviderRejectedError("bucket is required", vendor_code="InvalidBucketName")
        if not key or len(key.encode()) > S3_MAX_KEY_BYTES:
            raise ProviderRejectedError(
                f"the object key must be 1 to {S3_MAX_KEY_BYTES} bytes", vendor_code="KeyTooLongError"
            )

    def _get(self, bucket: str, key: str) -> _Stored:
        stored = self._objects.get((bucket, key))
        if stored is None:
            raise ProviderRejectedError(f"no such key: {bucket}/{key}", vendor_code="NoSuchKey")
        return stored

    async def put_object(self, request: PutObjectRequest) -> PutObjectResult:
        await self._chaos.before_call("put_object")
        self._validate_location(request.bucket, request.key)
        if not request.kms_key_id:
            # Bucket policy in production requires SSE-KMS (SC-112), so an unencrypted put is denied.
            raise ProviderRejectedError("SSE-KMS is required for every put", vendor_code="AccessDenied")
        _require_india_key(request.kms_key_id)
        body = bytes(request.body)
        etag = f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        info = ObjectInfo(
            bucket=request.bucket,
            key=request.key,
            etag=etag,
            version_id=uuid.uuid4().hex,
            size_bytes=len(body),
            content_type=request.content_type,
            last_modified=self._now(),
            metadata=dict(request.metadata),
        )
        self._objects[(request.bucket, request.key)] = _Stored(
            info, body, request.kms_key_id, dict(request.encryption_context)
        )
        self._chaos.after_effect("put_object")
        return PutObjectResult(
            bucket=info.bucket,
            key=info.key,
            etag=info.etag,
            version_id=info.version_id,
            size_bytes=info.size_bytes,
            kms_key_id=request.kms_key_id,
        )

    async def get_object(self, bucket: str, key: str) -> StoredObject:
        await self._chaos.before_call("get_object")
        stored = self._get(bucket, key)
        return StoredObject(info=stored.info, body=stored.body)

    async def head_object(self, bucket: str, key: str) -> ObjectInfo:
        await self._chaos.before_call("head_object")
        return self._get(bucket, key).info

    async def delete_object(self, bucket: str, key: str) -> None:
        await self._chaos.before_call("delete_object")
        self._objects.pop((bucket, key), None)
        self._chaos.after_effect("delete_object")

    async def list_objects(self, bucket: str, prefix: str = "", limit: int = 1000) -> list[ObjectInfo]:
        await self._chaos.before_call("list_objects")
        matching = sorted(
            (
                stored.info
                for (bucket_name, key), stored in self._objects.items()
                if bucket_name == bucket and key.startswith(prefix)
            ),
            key=lambda info: info.key,
        )
        return matching[:limit]

    def presign_get_url(self, bucket: str, key: str, expires_in_seconds: int) -> str:
        self._validate_location(bucket, key)
        if not 1 <= expires_in_seconds <= S3_MAX_PRESIGN_SECONDS:
            raise ProviderRejectedError(
                f"expires_in_seconds must be 1 to {S3_MAX_PRESIGN_SECONDS}", vendor_code="InvalidArgument"
            )
        digest = hashlib.sha256(f"{bucket}/{key}/{expires_in_seconds}".encode()).hexdigest()
        return (
            f"https://{bucket}.s3.{self._region}.mock.invalid/{quote(key)}"
            f"?X-Amz-Expires={expires_in_seconds}&X-Amz-Signature={digest}"
        )

    async def aclose(self) -> None:
        self.closed = True
