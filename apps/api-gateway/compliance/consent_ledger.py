"""Consent evidence and crypto-erasure primitives (ADR-007).

They live in ``arohha_contracts.consent_chain``, because the voice worker writes the consent rows
this app verifies and erases, and both must produce the same bytes. This module keeps the old
import path.
"""

from __future__ import annotations

from arohha_contracts.consent_chain import (
    CHAIN_FIELDS,
    CHAIN_PAYLOAD_VERSION,
    ZERO_SIGNATURE,
    ChainReport,
    ConsentCryptoUnavailableError,
    PhoneDecryptionError,
    PrincipalKeyDestroyedError,
    PrincipalKeys,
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
