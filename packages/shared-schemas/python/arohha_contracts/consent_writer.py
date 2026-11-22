"""Writing consent rows: find or create a caller's key, and append one row to a tenant's chain.

Two apps write and read the consent ledger. The voice worker appends a row on every call, and the
API gateway verifies the chain and runs erasure. Both use these functions, so there is one writer
and the bytes the signature covers are the same everywhere (ADR-007 sections 4 and 7).

The connection is an ``asyncpg`` connection logged in as the tenant-scoped runtime role. It is
typed loosely here because this package does not depend on a database driver.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from arohha_contracts.consent_chain import (
    ZERO_SIGNATURE,
    PrincipalKeys,
    canonical_chain_payload,
    chain_signature,
    derive_principal_keys,
    encrypt_phone,
    phone_lookup_hash,
    phone_token,
)
from arohha_contracts.providers import KeyManagementProvider

__all__ = [
    "CONSENT_COLUMNS",
    "Principal",
    "PrincipalVanishedError",
    "append_consent_row",
    "encryption_context",
    "find_or_create_principal",
    "tenant_scope",
]

CONSENT_COLUMNS = (
    "consent_id, tenant_id, data_principal_phone_hash, data_principal_phone_encrypted, "
    "data_principal_key_id, call_id, direction, trai_series_used, dl_template_id, a2p_declaration_ref, "
    "ai_disclosure_played, disclosure_timestamp_ms, consent_purpose, chain_seq, prev_signature, "
    "chain_key_version, consent_artifact_signature, retention_expires_at, created_at"
)


class PrincipalVanishedError(RuntimeError):
    """The principal's key row disappeared between the insert that lost a race and the re-read."""


@dataclass(frozen=True, slots=True)
class Principal:
    """One active pairing of tenant and phone number, with its working keys in memory."""

    tenant_id: uuid.UUID
    data_principal_key_id: uuid.UUID
    keys: PrincipalKeys


@asynccontextmanager
async def tenant_scope(connection: Any, tenant_id: uuid.UUID) -> AsyncIterator[None]:
    """A transaction with the tenant set for its lifetime only (ADR-006, ``SET LOCAL`` semantics)."""
    async with connection.transaction():
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        yield


def encryption_context(tenant_id: uuid.UUID, principal_id: uuid.UUID) -> dict[str, str]:
    """What a principal's key is bound to when the key service wraps it."""
    return {
        "tenant_id": str(tenant_id),
        "data_principal_key_id": str(principal_id),
        "purpose": "dpdp-consent-principal-key",
    }


async def _active_principal_row(
    connection: Any, tenant_id: uuid.UUID, lookup: str
) -> Mapping[str, Any] | None:
    async with tenant_scope(connection, tenant_id):
        row: Mapping[str, Any] | None = await connection.fetchrow(
            """
            SELECT data_principal_key_id, wrapped_key
            FROM data_principal_keys
            WHERE tenant_id = $1 AND phone_lookup_hash = $2 AND status = 'ACTIVE'
            """,
            tenant_id,
            lookup,
        )
    return row


async def _load(
    kms: KeyManagementProvider, tenant_id: uuid.UUID, principal_id: uuid.UUID, wrapped_key: bytes
) -> Principal:
    plaintext = await kms.decrypt(wrapped_key, encryption_context=encryption_context(tenant_id, principal_id))
    return Principal(tenant_id, principal_id, derive_principal_keys(plaintext))


async def find_or_create_principal(
    connection: Any,
    tenant_id: uuid.UUID,
    e164: str,
    *,
    kms: KeyManagementProvider,
    kms_key_id: str,
    lookup_key: bytes,
) -> Principal:
    """The active principal for this number, or a new one with a new key (runtime role)."""
    lookup = phone_lookup_hash(lookup_key, e164)
    existing = await _active_principal_row(connection, tenant_id, lookup)
    if existing is not None:
        return await _load(kms, tenant_id, existing["data_principal_key_id"], existing["wrapped_key"])

    # The key service is called outside the transaction, so a slow call holds no lock. If a
    # concurrent call for the same number wins the insert, its key is used and this one is dropped.
    principal_id = uuid.uuid4()
    data_key = await kms.generate_data_key(
        kms_key_id, encryption_context=encryption_context(tenant_id, principal_id)
    )
    async with tenant_scope(connection, tenant_id):
        inserted = await connection.fetchval(
            """
            INSERT INTO data_principal_keys
                (data_principal_key_id, tenant_id, phone_lookup_hash, wrapped_key, kms_key_ref)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (tenant_id, phone_lookup_hash) WHERE status = 'ACTIVE' DO NOTHING
            RETURNING data_principal_key_id
            """,
            principal_id,
            tenant_id,
            lookup,
            data_key.ciphertext_blob,
            data_key.key_id,
        )
    if inserted is not None:
        return Principal(tenant_id, principal_id, derive_principal_keys(data_key.plaintext))
    winner = await _active_principal_row(connection, tenant_id, lookup)
    if winner is None:
        raise PrincipalVanishedError("the principal disappeared while it was being created")
    return await _load(kms, tenant_id, winner["data_principal_key_id"], winner["wrapped_key"])


async def append_consent_row(
    connection: Any,
    tenant_id: uuid.UUID,
    *,
    chain_key: bytes,
    chain_key_version: int,
    principal: Principal | None,
    e164: str | None,
    call_id: uuid.UUID,
    direction: str,
    trai_series_used: str,
    ai_disclosure_played: bool,
    disclosure_timestamp_ms: int,
    consent_purpose: str,
    retention_expires_at: dt.datetime,
    created_at: dt.datetime,
    a2p_declaration_ref: str | None = None,
    dl_template_id: str | None = None,
) -> dict[str, Any]:
    """Append one row to the tenant's chain. ``principal`` and ``e164`` are None when withheld.

    ``created_at`` is passed in, not defaulted, because the signature covers it. Each tenant's
    chain is written one row at a time under a transaction-scoped advisory lock, and the
    ``UNIQUE (tenant_id, chain_seq)`` constraint stops a fork even if the lock is ever skipped.
    """
    if (principal is None) != (e164 is None):
        raise ValueError("a principal and a number must be given together, or neither")
    consent_id = uuid.uuid4()
    token: str | None = None
    ciphertext: bytes | None = None
    principal_id: uuid.UUID | None = None
    if principal is not None and e164 is not None:
        token = phone_token(principal.keys, e164)
        ciphertext = encrypt_phone(principal.keys, e164, tenant_id=tenant_id, consent_id=consent_id)
        principal_id = principal.data_principal_key_id

    async with tenant_scope(connection, tenant_id):
        await connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))", f"arohha-consent-chain:{tenant_id}"
        )
        head = await connection.fetchrow(
            """
            SELECT chain_seq, consent_artifact_signature
            FROM dpdp_consent_audit_ledger
            WHERE tenant_id = $1
            ORDER BY chain_seq DESC
            LIMIT 1
            """,
            tenant_id,
        )
        chain_seq = 1 if head is None else head["chain_seq"] + 1
        prev_signature = ZERO_SIGNATURE if head is None else head["consent_artifact_signature"]
        row: dict[str, Any] = {
            "consent_id": consent_id,
            "tenant_id": tenant_id,
            "data_principal_phone_hash": token,
            "data_principal_phone_encrypted": ciphertext,
            "data_principal_key_id": principal_id,
            "call_id": call_id,
            "direction": direction,
            "trai_series_used": trai_series_used,
            "dl_template_id": dl_template_id,
            "a2p_declaration_ref": a2p_declaration_ref,
            "ai_disclosure_played": ai_disclosure_played,
            "disclosure_timestamp_ms": disclosure_timestamp_ms,
            "consent_purpose": consent_purpose,
            "chain_seq": chain_seq,
            "prev_signature": prev_signature,
            "chain_key_version": chain_key_version,
            "retention_expires_at": retention_expires_at,
            "created_at": created_at,
        }
        row["consent_artifact_signature"] = chain_signature(
            chain_key, prev_signature, canonical_chain_payload(row)
        )
        await connection.execute(
            f"""
            INSERT INTO dpdp_consent_audit_ledger ({CONSENT_COLUMNS})
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19)
            """,  # noqa: S608 - fixed column list, values are bound parameters
            consent_id,
            tenant_id,
            token,
            ciphertext,
            principal_id,
            call_id,
            direction,
            trai_series_used,
            dl_template_id,
            a2p_declaration_ref,
            ai_disclosure_played,
            disclosure_timestamp_ms,
            consent_purpose,
            chain_seq,
            prev_signature,
            chain_key_version,
            row["consent_artifact_signature"],
            retention_expires_at,
            created_at,
        )
        if principal_id is not None:
            await connection.execute(
                """
                UPDATE data_principal_keys
                SET last_processing_at = GREATEST(last_processing_at, $3)
                WHERE tenant_id = $1 AND data_principal_key_id = $2
                """,
                tenant_id,
                principal_id,
                created_at,
            )
    return row
