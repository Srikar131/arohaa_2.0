"""Unit tests for the consent chain and per-principal keys (ADR-007). No database needed.

AES-256-GCM needs the ``cryptography`` package, which the API gateway does not declare yet (reported
to the Chief Architect). Tests that use it are skipped, visibly, when the package is absent. All
data is synthetic.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from compliance.consent_ledger import (
    CHAIN_FIELDS,
    ZERO_SIGNATURE,
    PhoneDecryptionError,
    canonical_chain_payload,
    chain_signature,
    decrypt_phone,
    derive_principal_keys,
    encrypt_phone,
    hkdf_sha256,
    phone_lookup_hash,
    phone_token,
    tenant_chain_key,
    tenant_lookup_key,
    verify_chain,
)

TENANT = uuid.UUID("11111111-1111-4111-8111-111111111111")
OTHER_TENANT = uuid.UUID("22222222-2222-4222-8222-222222222222")
CONSENT = uuid.UUID("33333333-3333-4333-8333-333333333333")
OTHER_CONSENT = uuid.UUID("44444444-4444-4444-8444-444444444444")
PHONE = "+919000000123"
MOMENT = dt.datetime(2026, 11, 9, 10, 30, 0, 123456, tzinfo=dt.UTC)
CHAIN_KEY = b"c" * 32
PRINCIPAL = uuid.UUID("55555555-5555-4555-8555-555555555555")
OTHER_PRINCIPAL = uuid.UUID("66666666-6666-4666-8666-666666666666")


def test_hkdf_matches_rfc_5869_test_case_1() -> None:
    okm = hkdf_sha256(
        bytes.fromhex("0b" * 22),
        info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"),
        length=42,
        salt=bytes.fromhex("000102030405060708090a0b0c"),
    )
    assert okm.hex() == (
        "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
    )


def test_hkdf_matches_rfc_5869_test_case_3_with_empty_salt_and_info() -> None:
    okm = hkdf_sha256(bytes.fromhex("0b" * 22), info=b"", length=42)
    assert okm.hex() == (
        "8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d9d201395faa4b61a96c8"
    )


def test_the_two_working_keys_are_different_and_depend_on_the_principal_key() -> None:
    first = derive_principal_keys(b"a" * 32)
    second = derive_principal_keys(b"b" * 32)
    assert first.encryption_key != first.token_key
    assert first.encryption_key != second.encryption_key
    assert first.token_key != second.token_key


@pytest.mark.parametrize("bad", [b"", b"short", b"x" * 33], ids=["empty", "short", "long"])
def test_a_principal_key_must_be_32_bytes(bad: bytes) -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        derive_principal_keys(bad)


def test_tenant_keys_are_separated_by_tenant_and_by_use() -> None:
    master = b"m" * 32
    assert tenant_lookup_key(master, TENANT) != tenant_lookup_key(master, OTHER_TENANT)
    assert tenant_chain_key(master, TENANT) != tenant_chain_key(master, OTHER_TENANT)
    assert tenant_lookup_key(master, TENANT) != tenant_chain_key(master, TENANT)


def test_a_token_is_deterministic_for_a_key_and_unrelated_across_keys() -> None:
    first = derive_principal_keys(b"a" * 32)
    second = derive_principal_keys(b"b" * 32)
    token = phone_token(first, PHONE)
    assert len(token) == 64
    assert token == phone_token(first, PHONE)
    assert token != phone_token(second, PHONE)
    assert token != phone_token(first, "+919000000124")
    assert PHONE not in token


def test_the_lookup_hash_uses_a_different_key_from_the_token() -> None:
    keys = derive_principal_keys(b"a" * 32)
    lookup_key = tenant_lookup_key(b"m" * 32, TENANT)
    assert phone_lookup_hash(lookup_key, PHONE) != phone_token(keys, PHONE)


def _encrypt(keys: Any, consent: uuid.UUID = CONSENT) -> bytes:
    return encrypt_phone(keys, PHONE, tenant_id=TENANT, consent_id=consent)


def test_a_sealed_phone_opens_only_with_its_key_tenant_and_consent() -> None:
    pytest.importorskip("cryptography")
    keys = derive_principal_keys(b"a" * 32)
    sealed = _encrypt(keys)
    assert PHONE.encode() not in sealed
    assert decrypt_phone(keys, sealed, tenant_id=TENANT, consent_id=CONSENT) == PHONE

    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(derive_principal_keys(b"b" * 32), sealed, tenant_id=TENANT, consent_id=CONSENT)
    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(keys, sealed, tenant_id=OTHER_TENANT, consent_id=CONSENT)
    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(keys, sealed, tenant_id=TENANT, consent_id=OTHER_CONSENT)


def test_two_seals_of_the_same_number_differ() -> None:
    pytest.importorskip("cryptography")
    keys = derive_principal_keys(b"a" * 32)
    assert _encrypt(keys) != _encrypt(keys)


def test_a_tampered_ciphertext_does_not_open() -> None:
    pytest.importorskip("cryptography")
    keys = derive_principal_keys(b"a" * 32)
    sealed = bytearray(_encrypt(keys))
    sealed[-1] ^= 0x01
    with pytest.raises(PhoneDecryptionError):
        decrypt_phone(keys, bytes(sealed), tenant_id=TENANT, consent_id=CONSENT)


def _row(sequence: int, prev: str, consent_id: uuid.UUID | None = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "tenant_id": TENANT,
        "consent_id": consent_id or uuid.uuid5(uuid.NAMESPACE_OID, str(sequence)),
        "chain_seq": sequence,
        "chain_key_version": 1,
        "call_id": uuid.uuid5(uuid.NAMESPACE_DNS, str(sequence)),
        "direction": "INBOUND",
        "trai_series_used": "INBOUND_DEDICATED_DID",
        "dl_template_id": None,
        "a2p_declaration_ref": None,
        "ai_disclosure_played": True,
        "disclosure_timestamp_ms": 2500,
        "consent_purpose": "INBOUND_SERVICE_ENQUIRY",
        "retention_expires_at": MOMENT + dt.timedelta(days=366),
        "created_at": MOMENT,
        "data_principal_phone_hash": f"{sequence:064x}",
        "data_principal_key_id": PRINCIPAL,
        "prev_signature": prev,
    }
    row["consent_artifact_signature"] = chain_signature(CHAIN_KEY, prev, canonical_chain_payload(row))
    return row


def _chain(length: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    prev = ZERO_SIGNATURE
    for sequence in range(1, length + 1):
        row = _row(sequence, prev)
        rows.append(row)
        prev = row["consent_artifact_signature"]
    return rows


def _key_for(_version: int) -> bytes:
    return CHAIN_KEY


def test_a_chain_verifies() -> None:
    report = verify_chain(_chain(5), _key_for)
    assert report.ok
    assert report.rows_checked == 5


def test_an_empty_chain_verifies() -> None:
    assert verify_chain([], _key_for).ok


def test_the_chain_covers_no_phone_number_or_ciphertext() -> None:
    assert "data_principal_phone_encrypted" not in CHAIN_FIELDS
    assert "caller_e164" not in CHAIN_FIELDS
    assert "data_principal_phone_hash" in CHAIN_FIELDS


def test_the_chain_binds_a_row_to_its_principal() -> None:
    """SC-269 (RT2-05): reads and erasure reach a person through this column, so it is covered."""
    assert "data_principal_key_id" in CHAIN_FIELDS


def test_the_payload_is_independent_of_dictionary_order_and_timezone() -> None:
    row = _chain(1)[0]
    shuffled = dict(reversed(list(row.items())))
    assert canonical_chain_payload(shuffled) == canonical_chain_payload(row)
    in_ist = dict(row)
    in_ist["created_at"] = MOMENT.astimezone(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    assert canonical_chain_payload(in_ist) == canonical_chain_payload(row)


def test_a_naive_timestamp_is_refused() -> None:
    row = _chain(1)[0]
    row["created_at"] = dt.datetime(2026, 11, 9, 10, 30)  # noqa: DTZ001 - the case under test
    with pytest.raises(TypeError, match="timezone"):
        canonical_chain_payload(row)


def test_a_withheld_callers_row_signs_and_verifies_with_a_null_token() -> None:
    row = _row(1, ZERO_SIGNATURE)
    row["data_principal_phone_hash"] = None
    row["data_principal_key_id"] = None
    row["consent_artifact_signature"] = chain_signature(
        CHAIN_KEY, ZERO_SIGNATURE, canonical_chain_payload(row)
    )
    assert verify_chain([row], _key_for).ok


@pytest.mark.parametrize(
    "field",
    [
        "direction",
        "trai_series_used",
        "disclosure_timestamp_ms",
        "consent_purpose",
        "retention_expires_at",
        "created_at",
        "data_principal_phone_hash",
        "data_principal_key_id",
        "call_id",
        "ai_disclosure_played",
        "chain_key_version",
    ],
)
def test_changing_any_covered_field_breaks_the_chain(field: str) -> None:
    rows = _chain(4)
    original = rows[2][field]
    if isinstance(original, bool):
        rows[2][field] = not original
    elif isinstance(original, int):
        rows[2][field] = original + 1
    elif isinstance(original, dt.datetime):
        rows[2][field] = original + dt.timedelta(seconds=1)
    elif isinstance(original, uuid.UUID):
        rows[2][field] = uuid.uuid4()
    else:
        rows[2][field] = f"{original}-changed"
    report = verify_chain(rows, _key_for)
    assert not report.ok
    assert any("chain_seq 3" in problem for problem in report.problems)


def test_moving_a_row_to_another_principal_breaks_the_chain() -> None:
    """ADR-007 section 7: a row cannot be re-pointed at another person unnoticed (RT2-05)."""
    rows = _chain(3)
    rows[1]["data_principal_key_id"] = OTHER_PRINCIPAL
    report = verify_chain(rows, _key_for)
    assert not report.ok
    assert any("chain_seq 2" in problem for problem in report.problems)


def test_a_removed_row_is_caught() -> None:
    rows = _chain(4)
    del rows[1]
    report = verify_chain(rows, _key_for)
    assert not report.ok
    assert any("expected 2" in problem for problem in report.problems)


def test_swapped_rows_are_caught() -> None:
    rows = _chain(4)
    rows[1], rows[2] = rows[2], rows[1]
    assert not verify_chain(rows, _key_for).ok


def test_a_row_forged_without_the_key_is_caught() -> None:
    rows = _chain(3)
    forged = _row(3, rows[1]["consent_artifact_signature"], consent_id=uuid.uuid4())
    forged["consent_artifact_signature"] = chain_signature(
        b"wrong key padding padding padding", forged["prev_signature"], canonical_chain_payload(forged)
    )
    rows[2] = forged
    assert not verify_chain(rows, _key_for).ok


def test_erasure_style_changes_outside_the_chain_do_not_affect_it() -> None:
    """The fields erasure changes are not chain fields, so verification gives the same answer."""
    rows = _chain(3)
    for row in rows:
        row["data_principal_phone_encrypted"] = b"anything at all"
        row["wrapped_key"] = None
    assert verify_chain(rows, _key_for).ok
