"""The KMS mock: data keys, context binding, crypto-erasure, ap-south-1 only (ADR-007, FR-02, FR-10)."""

from __future__ import annotations

import datetime as dt

import pytest
from mocks.chaos import ChaosProfile
from mocks.key_management import LocalKmsMock

from arohha_contracts.providers import (
    KeyManagementProvider,
    KmsInvalidCiphertextError,
    KmsInvalidStateError,
    KmsKeyNotFoundError,
    ProviderDataResidencyError,
    ProviderRejectedError,
    ProviderUnavailableError,
)

CONTEXT = {"tenant_id": "t1", "data_principal_key_id": "p1"}


def test_mock_conforms_to_the_port() -> None:
    adapter: KeyManagementProvider = LocalKmsMock()
    assert isinstance(adapter, KeyManagementProvider)


async def test_generate_data_key_returns_plaintext_and_an_openable_blob() -> None:
    mock = LocalKmsMock()
    key_id = mock.create_key()
    key = await mock.generate_data_key(key_id, encryption_context=CONTEXT)
    assert key.key_id == key_id
    assert len(key.plaintext) == 32
    assert key.ciphertext_blob != key.plaintext
    assert await mock.decrypt(key.ciphertext_blob, encryption_context=CONTEXT) == key.plaintext


async def test_aes_128_data_keys_are_sixteen_bytes() -> None:
    mock = LocalKmsMock()
    key = await mock.generate_data_key(mock.create_key(), encryption_context=CONTEXT, key_spec="AES_128")
    assert len(key.plaintext) == 16


async def test_the_encryption_context_must_match_exactly() -> None:
    mock = LocalKmsMock()
    key_id = mock.create_key()
    blob = await mock.encrypt(key_id, b"per-principal-key", encryption_context=CONTEXT)
    assert await mock.decrypt(blob, encryption_context=CONTEXT) == b"per-principal-key"
    with pytest.raises(KmsInvalidCiphertextError):
        await mock.decrypt(blob, encryption_context={"tenant_id": "t2", "data_principal_key_id": "p1"})
    with pytest.raises(KmsInvalidCiphertextError):
        await mock.decrypt(blob, encryption_context={})


async def test_tampered_ciphertext_is_rejected() -> None:
    mock = LocalKmsMock()
    key_id = mock.create_key()
    blob = bytearray(await mock.encrypt(key_id, b"secret", encryption_context=CONTEXT))
    blob[-40] ^= 0x01
    with pytest.raises(KmsInvalidCiphertextError):
        await mock.decrypt(bytes(blob), encryption_context=CONTEXT)
    with pytest.raises(KmsInvalidCiphertextError):
        await mock.decrypt(b"garbage", encryption_context=CONTEXT)


async def test_crypto_erasure_makes_ciphertext_unreadable_forever() -> None:
    now = [dt.datetime(2026, 11, 9, tzinfo=dt.UTC)]
    mock = LocalKmsMock(now=lambda: now[0])
    key_id = mock.create_key()
    blob = await mock.encrypt(key_id, b"wrapped", encryption_context=CONTEXT)

    description = await mock.schedule_key_deletion(key_id, pending_window_days=7)
    assert description.state == "PendingDeletion"
    assert description.deletion_date == now[0] + dt.timedelta(days=7)

    with pytest.raises(KmsInvalidStateError):
        await mock.decrypt(blob, encryption_context=CONTEXT)
    with pytest.raises(KmsInvalidStateError):
        await mock.generate_data_key(key_id, encryption_context=CONTEXT)

    now[0] += dt.timedelta(days=7, seconds=1)
    with pytest.raises(KmsKeyNotFoundError):
        await mock.decrypt(blob, encryption_context=CONTEXT)
    with pytest.raises(KmsKeyNotFoundError):
        await mock.describe_key(key_id)


async def test_a_key_already_pending_deletion_cannot_be_scheduled_again() -> None:
    mock = LocalKmsMock()
    key_id = mock.create_key()
    await mock.schedule_key_deletion(key_id, pending_window_days=7)
    with pytest.raises(KmsInvalidStateError):
        await mock.schedule_key_deletion(key_id, pending_window_days=30)


@pytest.mark.parametrize("window", [6, 31])
async def test_the_deletion_window_is_seven_to_thirty_days(window: int) -> None:
    mock = LocalKmsMock()
    with pytest.raises(ProviderRejectedError):
        await mock.schedule_key_deletion(mock.create_key(), pending_window_days=window)


async def test_describe_key_reports_state() -> None:
    mock = LocalKmsMock()
    key_id = mock.create_key()
    assert (await mock.describe_key(key_id)).state == "Enabled"
    with pytest.raises(KmsKeyNotFoundError):
        await mock.describe_key("arn:aws:kms:ap-south-1:000000000000:key/does-not-exist")


def test_regions_outside_india_are_refused() -> None:
    with pytest.raises(ProviderDataResidencyError):
        LocalKmsMock(region="us-east-1")
    mock = LocalKmsMock()
    with pytest.raises(ProviderDataResidencyError):
        mock.add_key("arn:aws:kms:eu-west-1:000000000000:key/abc")
    with pytest.raises(ProviderDataResidencyError):
        LocalKmsMock.from_environ({"AWS_REGION": "eu-west-1"})


def test_a_configured_key_arn_is_available_and_placeholders_are_ignored() -> None:
    arn = "arn:aws:kms:ap-south-1:000000000000:key/11111111-1111-4111-8111-111111111111"
    mock = LocalKmsMock.from_environ({"AWS_KMS_DPDP_KEY_ARN": arn})
    assert arn in mock._keys
    assert LocalKmsMock.from_environ({"AWS_KMS_DPDP_KEY_ARN": "<kms-key-arn>"})._keys == {}


async def test_chaos_failure_is_reported() -> None:
    mock = LocalKmsMock(chaos=ChaosProfile(fail_next=1))
    with pytest.raises(ProviderUnavailableError):
        await mock.generate_data_key(mock.create_key(), encryption_context=CONTEXT)
