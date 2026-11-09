"""The S3 mock: ap-south-1 only, SSE-KMS, key limits, presigned URLs, chaos (FR-02, FR-10)."""

from __future__ import annotations

import pytest
from mocks.chaos import ChaosProfile
from mocks.object_storage import LocalObjectStorageMock

from arohha_contracts.providers import (
    ObjectStorageProvider,
    ProviderDataResidencyError,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    PutObjectRequest,
)

BUCKET = "arohha-prod-mumbai-call-vault"
KMS_KEY = "arn:aws:kms:ap-south-1:000000000000:key/11111111-1111-4111-8111-111111111111"


def put(
    key: str = "recordings/t1/2026/11/call/caller.wav", body: bytes = b"audio", **overrides: object
) -> PutObjectRequest:
    values: dict[str, object] = {"bucket": BUCKET, "key": key, "body": body, "kms_key_id": KMS_KEY}
    values.update(overrides)
    return PutObjectRequest(**values)  # type: ignore[arg-type]


def test_mock_conforms_to_the_port() -> None:
    adapter: ObjectStorageProvider = LocalObjectStorageMock()
    assert isinstance(adapter, ObjectStorageProvider)


async def test_put_get_head_delete_round_trip() -> None:
    mock = LocalObjectStorageMock()
    result = await mock.put_object(put(body=b"hello", content_type="audio/wav", metadata={"call": "c1"}))
    assert result.size_bytes == 5
    assert result.kms_key_id == KMS_KEY
    assert result.etag.startswith('"')
    assert result.etag.endswith('"')

    stored = await mock.get_object(BUCKET, "recordings/t1/2026/11/call/caller.wav")
    assert stored.body == b"hello"
    assert stored.info.content_type == "audio/wav"
    assert stored.info.metadata == {"call": "c1"}

    head = await mock.head_object(BUCKET, "recordings/t1/2026/11/call/caller.wav")
    assert head.etag == result.etag

    await mock.delete_object(BUCKET, "recordings/t1/2026/11/call/caller.wav")
    with pytest.raises(ProviderRejectedError) as gone:
        await mock.get_object(BUCKET, "recordings/t1/2026/11/call/caller.wav")
    assert gone.value.vendor_code == "NoSuchKey"


async def test_listing_filters_by_prefix_and_limit() -> None:
    mock = LocalObjectStorageMock()
    await mock.put_object(put(key="recordings/t1/a"))
    await mock.put_object(put(key="recordings/t1/b"))
    await mock.put_object(put(key="uploads/t1/c"))
    listed = await mock.list_objects(BUCKET, prefix="recordings/")
    assert [info.key for info in listed] == ["recordings/t1/a", "recordings/t1/b"]
    assert len(await mock.list_objects(BUCKET, limit=1)) == 1


async def test_sse_kms_is_mandatory_and_must_be_an_india_key() -> None:
    mock = LocalObjectStorageMock()
    with pytest.raises(ProviderRejectedError, match="SSE-KMS"):
        await mock.put_object(put(kms_key_id=""))
    with pytest.raises(ProviderDataResidencyError):
        await mock.put_object(put(kms_key_id="arn:aws:kms:us-east-1:000000000000:key/abc"))


async def test_object_key_length_limit() -> None:
    mock = LocalObjectStorageMock()
    with pytest.raises(ProviderRejectedError) as too_long:
        await mock.put_object(put(key="k" * 1025))
    assert too_long.value.vendor_code == "KeyTooLongError"
    await mock.put_object(put(key="k" * 1024))


def test_a_region_outside_india_stops_the_adapter() -> None:
    with pytest.raises(ProviderDataResidencyError):
        LocalObjectStorageMock(region="us-east-1")
    with pytest.raises(ProviderDataResidencyError):
        LocalObjectStorageMock.from_environ({"AWS_REGION": "ap-southeast-1"})
    assert LocalObjectStorageMock.from_environ({"AWS_REGION": "ap-south-1"}) is not None


def test_presigned_urls_are_short_lived_and_unfetchable() -> None:
    mock = LocalObjectStorageMock()
    url = mock.presign_get_url(BUCKET, "recordings/t1/x y.wav", 3600)
    assert url.startswith(f"https://{BUCKET}.s3.ap-south-1.mock.invalid/recordings/t1/x%20y.wav")
    assert "X-Amz-Expires=3600" in url
    with pytest.raises(ProviderRejectedError):
        mock.presign_get_url(BUCKET, "k", 604_801)
    with pytest.raises(ProviderRejectedError):
        mock.presign_get_url(BUCKET, "k", 0)


async def test_chaos_failure_and_lost_acknowledgement_on_put() -> None:
    mock = LocalObjectStorageMock(chaos=ChaosProfile(fail_next=1))
    with pytest.raises(ProviderUnavailableError):
        await mock.put_object(put())

    mock = LocalObjectStorageMock(chaos=ChaosProfile(lose_ack_next=1))
    with pytest.raises(ProviderTimeoutError):
        await mock.put_object(put())
    assert (await mock.get_object(BUCKET, "recordings/t1/2026/11/call/caller.wav")).body == b"audio"
