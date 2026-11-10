"""The consent ledger and erasure workflow on PostgreSQL (ADR-007 sections 4, 6 and 7).

Who runs what, matching the migration's grants:

- ``arohha_app``, tenant-scoped: creates a principal, appends consent rows, raises an erasure request.
- ``arohha_platform``, the erasure worker: restricts, schedules, destroys and verifies. It is also
  the compliance role, the only one that can read a number an erasure request has locked (SC-269).

Destruction is one database transaction. Personal data in the mutable tables and the wrapped key
go together, so the database can never show one without the other. Stored objects (recordings,
audio slices, the campaign lead files that list the person) are deleted first and outside that
transaction, because deleting an object twice is harmless and a crash before the commit simply
runs the whole step again. The ledger is never touched: it is append-only for every role (SC-015),
and no field the chain covers changes.

What a caller's erasure reaches is decided table by table in ADR-007 section 5 and recorded in
``ERASURE_WIPED_TABLES`` and ``ERASURE_EXCLUDED_TABLES`` below: every table with an erased state is
in exactly one of the two, and a test fails if one is added without a decision.

An erasure request is honoured subject to the one-year floor (Rule 8(3) of the DPDP Rules, SC-207),
and this design is still proposed until a lawyer confirms it (ADR-007 section 12).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

import asyncpg

from arohha_contracts.providers import KeyManagementProvider, ProviderError
from compliance.consent_ledger import (
    ZERO_SIGNATURE,
    ChainReport,
    PhoneDecryptionError,
    PrincipalKeyDestroyedError,
    PrincipalKeys,
    canonical_chain_payload,
    chain_signature,
    decrypt_phone,
    derive_principal_keys,
    encrypt_phone,
    phone_lookup_hash,
    phone_token,
    tenant_chain_key,
    tenant_lookup_key,
    verify_chain,
)
from compliance.number_words import digit_yield
from compliance.summary_vocabulary import canon_word

__all__ = [
    "COMPLIANCE_READ_ROLE",
    "ERASURE_EXCLUDED_TABLES",
    "ERASURE_FLOOR",
    "ERASURE_WIPED_TABLES",
    "ComplianceRoleRequiredError",
    "ConsentStore",
    "ErasureCallInProgressError",
    "ErasureNotDueError",
    "ErasureOnLegalHoldError",
    "ErasureReceipt",
    "ErasureRequestError",
    "ErasureRetryError",
    "ErasureVerification",
    "ErasureVerificationError",
    "Principal",
    "PrincipalRestrictedError",
    "RestrictedReadReasonError",
    "UnreachableRecordingError",
    "tenant_scope",
]

logger = logging.getLogger(__name__)

# Rule 8(3) of the DPDP Rules: at least one year from the date of processing. 366 days, so the
# floor is never a day short in a leap year.
ERASURE_FLOOR = dt.timedelta(days=366)

# ADR-007 section 5: what a caller's erasure reaches, table by table. Every table with an erased
# state (a ``pii_erased_at`` column) is in exactly one of these two mappings, and a test fails if a
# table is added without a decision or if the ADR and this list disagree. The value is the short
# reason; the ADR holds the full one.
ERASURE_WIPED_TABLES: Mapping[str, str] = MappingProxyType(
    {
        "call_sessions": "the caller's number, redacted transcript, extraction, session facts and recording",
        "needs_you_escalations": "the caller's number and the question they asked",
        "campaign_leads": "the person's number, name and session facts, in every campaign of the tenant",
        "whatsapp_messages": "cards about the person's calls and cards sent to the person directly",
        "outbox_events": "webhook and card payloads that carry the person's calls",
        "mcp_tool_invocations": "tool parameters and answers from the person's calls",
        "prosody_finetune_dataset": "text and audio slices cut from the person's calls",
        "recipient_preferences": "the keyed hash of the person's number and their stated preferences",
        "uploads": "the campaign lead files that list the person; other uploads are tenant content",
    }
)
ERASURE_EXCLUDED_TABLES: Mapping[str, str] = MappingProxyType(
    {
        "tenants": "the business's own contact numbers, removed by tenant offboarding, not by a caller",
        "users_rbac": "tenant and Arohha staff accounts, removed by account erasure, not by a caller",
        "loopback_verifications": "the tenant's own numbers in forwarding set-up tests, no caller involved",
    }
)
# Outbound cards sent to the person themselves. Owner-facing cards are reached only through a call
# of theirs, so an owner who is also a caller keeps the cards about other people's calls.
_CALLER_FACING_CARDS = ("CUSTOMER_CONFIRMATION", "MISSED_SERVICE_CALL")

_CONSENT_COLUMNS = (
    "consent_id, tenant_id, data_principal_phone_hash, data_principal_phone_encrypted, "
    "data_principal_key_id, call_id, direction, trai_series_used, dl_template_id, a2p_declaration_ref, "
    "ai_disclosure_played, disclosure_timestamp_ms, consent_purpose, chain_seq, prev_signature, "
    "chain_key_version, consent_artifact_signature, retention_expires_at, created_at"
)
_S3_URI_PREFIX = "s3://"
_CONSENT_KEY_QUERY = """
    SELECT ledger.data_principal_key_id, ledger.data_principal_phone_encrypted,
           keys.wrapped_key, keys.status
    FROM dpdp_consent_audit_ledger AS ledger
    LEFT JOIN data_principal_keys AS keys
      ON keys.tenant_id = ledger.tenant_id
     AND keys.data_principal_key_id = ledger.data_principal_key_id
    WHERE ledger.tenant_id = $1 AND ledger.consent_id = $2
"""
# The compliance path: the only database role allowed to read a number an erasure request has
# locked (SC-269). The erasure worker already logs in as it, and no separate compliance login exists.
COMPLIANCE_READ_ROLE = "arohha_platform"
_REASON_MIN_CHARS = 10
_REASON_MAX_CHARS = 300
# A full phone number has at least ten digits, so a reason holding ten or more, in numerals of any
# script or as number words, is refused rather than written to audit_logs (SC-271).
_REASON_MAX_DIGITS = 9
_REASON_TOKEN_SPLIT_RE = re.compile(r"[\s,.;:/\\()\[\]{}|+=_'\"]+|-")
# A call is in progress while it has not ended and is ringing or answered: the statuses ADR-005
# calls live, the same ones the billing rebuild and the reconciler use. A stuck row leaves them
# when the reconciler closes it.
_CALL_IN_PROGRESS_STATUSES: tuple[str, ...] = ("RINGING", "IN_PROGRESS")


class ErasureRequestError(RuntimeError):
    """The erasure request does not exist or is not in a state this step can act on."""


class ErasureNotDueError(RuntimeError):
    """The one-year floor has not ended. The data stays locked until then (SC-207)."""


class ErasureOnLegalHoldError(RuntimeError):
    """A named legal hold is recorded on this request, so destruction is refused."""


class PrincipalRestrictedError(RuntimeError):
    """An erasure request has locked this principal. Only the compliance path may read it."""


class ComplianceRoleRequiredError(PrincipalRestrictedError):
    """Only the compliance role may read a restricted person (SC-269). The attempt is on the record."""


class RestrictedReadReasonError(ValueError):
    """A restricted read needs a written reason that holds no phone number. Nothing was read."""


class UnreachableRecordingError(RuntimeError):
    """A recording location could not be understood, so it cannot be deleted."""


class ErasureRetryError(RuntimeError):
    """A stored object appeared between deleting objects and locking the rows. Run the step again."""


class ErasureCallInProgressError(ErasureRetryError):
    """A call of this person is in progress (SC-269). Nothing changed. Run the step again later."""


class ErasureVerificationError(RuntimeError):
    """A step 6 check failed (ADR-007 section 6, SC-268). The request stays DESTROYED, unverified.

    ``failures`` says why, in checks and counts only, never caller data. The same reasons are in a
    ``DPDP_ERASURE_VERIFICATION_FAILED`` audit row, and the failure is logged at error level.
    """

    def __init__(self, request_id: uuid.UUID, failures: tuple[str, ...]) -> None:
        super().__init__(f"erasure request {request_id} failed verification: {'; '.join(failures)}")
        self.request_id = request_id
        self.failures = failures


@dataclass(frozen=True, slots=True)
class Principal:
    """One active pairing of tenant and phone number, with its working keys in memory."""

    tenant_id: uuid.UUID
    data_principal_key_id: uuid.UUID
    keys: PrincipalKeys


@dataclass(frozen=True, slots=True)
class ErasureReceipt:
    """What one destruction did. Counts and identifiers only, never caller data.

    ``wiped`` has one entry per table of ``ERASURE_WIPED_TABLES`` once a key is really destroyed,
    and is empty when the key was already gone. ``calls_left_in_progress`` counts calls in progress
    on this number that a returning caller made after the request: the erasure did not touch them
    (SC-269).
    """

    request_id: uuid.UUID
    data_principal_key_id: uuid.UUID
    already_destroyed: bool
    wiped: Mapping[str, int]
    recordings_deleted: int
    audio_slices_deleted: int
    lead_files_deleted: int
    calls_left_in_progress: int = 0


@dataclass(frozen=True, slots=True)
class ErasureVerification:
    """What the step 6 checks found on a request that passed them. References and counts only."""

    request_id: uuid.UUID
    data_principal_key_id: uuid.UUID
    sample_consent_id: uuid.UUID | None
    chain_rows_checked: int


@dataclass(frozen=True, slots=True)
class _PrincipalCalls:
    """The calls one erasure can see, sorted by what it may do with each (SC-269, RT2-04).

    ``reached`` are finished calls of this person: the erasure wipes them. ``waiting`` are this
    person's own calls in progress: destruction stops until they end. ``left_alone`` counts calls
    in progress on this number that started after the request: a returning caller's, not touched.
    """

    reached: list[uuid.UUID]
    waiting: list[uuid.UUID]
    left_alone: int


@dataclass(frozen=True, slots=True)
class _ErasureObjects:
    """Stored objects to delete for one erasure, and the lead-file rows that point at them."""

    recordings: frozenset[str]
    audio_slices: frozenset[str]
    lead_files: frozenset[str]
    lead_file_upload_ids: tuple[uuid.UUID, ...]

    def uris(self) -> frozenset[str]:
        return self.recordings | self.audio_slices | self.lead_files


@asynccontextmanager
async def tenant_scope(connection: asyncpg.Connection, tenant_id: uuid.UUID) -> AsyncIterator[None]:
    """A transaction with the tenant set for its lifetime only (ADR-006, ``SET LOCAL`` semantics)."""
    async with connection.transaction():
        await connection.execute("SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id))
        yield


def _encryption_context(tenant_id: uuid.UUID, principal_id: uuid.UUID) -> dict[str, str]:
    return {
        "tenant_id": str(tenant_id),
        "data_principal_key_id": str(principal_id),
        "purpose": "dpdp-consent-principal-key",
    }


class ConsentStore:
    """Consent chain and erasure. The key service and master keys are injected."""

    def __init__(
        self,
        kms: KeyManagementProvider,
        kms_key_id: str,
        *,
        lookup_master: bytes,
        chain_master: bytes,
        chain_key_version: int = 1,
    ) -> None:
        self._kms = kms
        self._kms_key_id = kms_key_id
        self._lookup_master = lookup_master
        self._chain_master = chain_master
        self._chain_key_version = chain_key_version

    def _lookup_key(self, tenant_id: uuid.UUID) -> bytes:
        return tenant_lookup_key(self._lookup_master, tenant_id)

    def _chain_key(self, tenant_id: uuid.UUID) -> bytes:
        return tenant_chain_key(self._chain_master, tenant_id)

    async def principal_for_number(
        self, connection: asyncpg.Connection, tenant_id: uuid.UUID, e164: str
    ) -> Principal:
        """Find the active principal for this number, or create one with a new key (runtime role)."""
        lookup = phone_lookup_hash(self._lookup_key(tenant_id), e164)
        existing = await self._active_principal_row(connection, tenant_id, lookup)
        if existing is not None:
            return await self._load(tenant_id, existing["data_principal_key_id"], existing["wrapped_key"])

        # The key service is called outside the transaction, so a slow call holds no lock. If a
        # concurrent call for the same number wins the insert, its key is used and this one is dropped.
        principal_id = uuid.uuid4()
        data_key = await self._kms.generate_data_key(
            self._kms_key_id, encryption_context=_encryption_context(tenant_id, principal_id)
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
        winner = await self._active_principal_row(connection, tenant_id, lookup)
        if winner is None:
            raise ErasureRequestError("the principal disappeared while it was being created")
        return await self._load(tenant_id, winner["data_principal_key_id"], winner["wrapped_key"])

    async def _active_principal_row(
        self, connection: asyncpg.Connection, tenant_id: uuid.UUID, lookup: str
    ) -> asyncpg.Record | None:
        async with tenant_scope(connection, tenant_id):
            row: asyncpg.Record | None = await connection.fetchrow(
                """
                SELECT data_principal_key_id, wrapped_key
                FROM data_principal_keys
                WHERE tenant_id = $1 AND phone_lookup_hash = $2 AND status = 'ACTIVE'
                """,
                tenant_id,
                lookup,
            )
        return row

    async def _load(self, tenant_id: uuid.UUID, principal_id: uuid.UUID, wrapped_key: bytes) -> Principal:
        plaintext = await self._kms.decrypt(
            wrapped_key, encryption_context=_encryption_context(tenant_id, principal_id)
        )
        return Principal(tenant_id, principal_id, derive_principal_keys(plaintext))

    async def append_consent(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        *,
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
                "chain_key_version": self._chain_key_version,
                "retention_expires_at": retention_expires_at,
                "created_at": created_at,
            }
            row["consent_artifact_signature"] = chain_signature(
                self._chain_key(tenant_id), prev_signature, canonical_chain_payload(row)
            )
            await connection.execute(
                f"""
                INSERT INTO dpdp_consent_audit_ledger ({_CONSENT_COLUMNS})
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
                self._chain_key_version,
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

    async def read_phone(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        consent_id: uuid.UUID,
        *,
        allow_restricted: bool = False,
    ) -> str | None:
        """Decrypt a consent row's phone number for ordinary use. Returns None for a withheld caller's row.

        Raises ``PrincipalKeyDestroyedError`` once the key is gone and ``PrincipalRestrictedError``
        while an erasure request has the principal locked. A restricted person is readable only
        through ``read_restricted_phone``, with a reason and an audit row (SC-269, RT2-06).
        ``allow_restricted`` opens nothing for anyone any more. It stays accepted so that an
        out-of-date caller is refused on the record rather than crashing: such a call writes a
        refusal to ``audit_logs`` and returns None, never the number.
        """
        async with tenant_scope(connection, tenant_id):
            row = await connection.fetchrow(_CONSENT_KEY_QUERY, tenant_id, consent_id)
        if row is None or row["data_principal_key_id"] is None:
            return None
        if row["wrapped_key"] is None:
            raise PrincipalKeyDestroyedError("this principal's key has been destroyed")
        if row["status"] == "RESTRICTED":
            if allow_restricted:
                await self._record_refused_restricted_read(
                    connection, tenant_id, consent_id, via="read_phone allow_restricted"
                )
                return None
            raise PrincipalRestrictedError("an erasure request has locked this principal")
        principal = await self._load(tenant_id, row["data_principal_key_id"], row["wrapped_key"])
        return decrypt_phone(
            principal.keys,
            row["data_principal_phone_encrypted"],
            tenant_id=tenant_id,
            consent_id=consent_id,
        )

    async def read_restricted_phone(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        consent_id: uuid.UUID,
        *,
        reason: str,
        actor_user_id: uuid.UUID | None = None,
    ) -> str | None:
        """The compliance path: read a number an erasure request has locked (ADR-007 section 6, step 2).

        Only the compliance role may use it (SC-269). ``reason`` is required and is written to
        ``audit_logs`` together with who read and which row; it must hold no phone number (SC-271).
        The audit row is committed before the number is decrypted, so a number is never read without
        its record, and a failure to write the row means the number is never read. Returns None for a
        withheld caller's row or an unknown row, with no audit row, because no person's number exists
        to read. Raises ``ComplianceRoleRequiredError`` for any other role, and
        ``PrincipalKeyDestroyedError`` once the key is gone.
        """
        role: str = await connection.fetchval("SELECT current_user")
        if role != COMPLIANCE_READ_ROLE:
            await self._record_refused_restricted_read(
                connection, tenant_id, consent_id, via="read_restricted_phone"
            )
            raise ComplianceRoleRequiredError("only the compliance role may read a restricted person")
        written_reason = _checked_restricted_read_reason(reason)
        async with tenant_scope(connection, tenant_id):
            row = await connection.fetchrow(_CONSENT_KEY_QUERY, tenant_id, consent_id)
            if row is None or row["data_principal_key_id"] is None:
                return None
            if row["wrapped_key"] is None:
                raise PrincipalKeyDestroyedError("this principal's key has been destroyed")
            await connection.execute(
                """
                INSERT INTO audit_logs
                    (tenant_id, actor_user_id, actor_kind, action, target_kind, target_id, reason, metadata)
                VALUES ($1, $2, $3, 'DPDP_RESTRICTED_READ', 'dpdp_consent_row', $4, $5, $6::jsonb)
                """,
                tenant_id,
                actor_user_id,
                "USER" if actor_user_id is not None else "SERVICE",
                str(consent_id),
                written_reason,
                json.dumps(
                    {
                        "data_principal_key_id": str(row["data_principal_key_id"]),
                        "key_status": row["status"],
                    },
                    sort_keys=True,
                ),
            )
        # The row is committed, so only now is the number read. It is never logged or stored.
        principal = await self._load(tenant_id, row["data_principal_key_id"], row["wrapped_key"])
        return decrypt_phone(
            principal.keys,
            row["data_principal_phone_encrypted"],
            tenant_id=tenant_id,
            consent_id=consent_id,
        )

    async def _record_refused_restricted_read(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        consent_id: uuid.UUID,
        *,
        via: str,
    ) -> None:
        """Put a refused attempt to read a restricted person on the record. References only."""
        role: str = await connection.fetchval("SELECT current_user")
        async with tenant_scope(connection, tenant_id):
            await connection.execute(
                """
                INSERT INTO audit_logs (tenant_id, actor_kind, action, target_kind, target_id, metadata)
                VALUES ($1, 'SERVICE', 'DPDP_RESTRICTED_READ_REFUSED', 'dpdp_consent_row', $2, $3::jsonb)
                """,
                tenant_id,
                str(consent_id),
                json.dumps({"via": via, "role": role}, sort_keys=True),
            )
        logger.warning("refused a restricted read of consent row %s (%s, role %s)", consent_id, via, role)

    async def fetch_chain(self, connection: asyncpg.Connection, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
        async with tenant_scope(connection, tenant_id):
            rows = await connection.fetch(
                "SELECT * FROM dpdp_consent_audit_ledger WHERE tenant_id = $1 ORDER BY chain_seq",
                tenant_id,
            )
        return [dict(row) for row in rows]

    async def verify_tenant_chain(self, connection: asyncpg.Connection, tenant_id: uuid.UUID) -> ChainReport:
        rows = await self.fetch_chain(connection, tenant_id)
        return verify_chain(rows, lambda _version: self._chain_key(tenant_id))

    async def request_erasure(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        data_principal_key_id: uuid.UUID,
        *,
        request_source: str,
        requested_at: dt.datetime,
    ) -> uuid.UUID:
        """The tenant raises a request (runtime role). The row holds a reference, never a number."""
        request_id = uuid.uuid4()
        async with tenant_scope(connection, tenant_id):
            await connection.execute(
                """
                INSERT INTO dpdp_erasure_requests
                    (request_id, tenant_id, data_principal_key_id, request_source, requested_at)
                VALUES ($1, $2, $3, $4, $5)
                """,
                request_id,
                tenant_id,
                data_principal_key_id,
                request_source,
                requested_at,
            )
        return request_id

    async def schedule_erasure(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        request_id: uuid.UUID,
        *,
        now: dt.datetime,
        legal_hold_citation: str | None = None,
    ) -> dt.datetime:
        """Lock the principal at once and fix the destruction time (platform role).

        ``destroy_at`` is the later of now and the latest processing plus the one-year floor. Nothing
        is destroyed here. Returns ``destroy_at``.
        """
        async with connection.transaction():
            row = await connection.fetchrow(
                """
                SELECT r.status, r.data_principal_key_id, r.destroy_at, k.status AS key_status,
                       k.last_processing_at
                FROM dpdp_erasure_requests AS r
                JOIN data_principal_keys AS k
                  ON k.tenant_id = r.tenant_id AND k.data_principal_key_id = r.data_principal_key_id
                WHERE r.request_id = $1 AND r.tenant_id = $2
                FOR UPDATE OF r, k
                """,
                request_id,
                tenant_id,
            )
            if row is None:
                raise ErasureRequestError("no such erasure request")
            if row["status"] == "SCHEDULED":
                schedule: dt.datetime = row["destroy_at"]
                return schedule
            if row["status"] != "RECEIVED":
                raise ErasureRequestError("this request is not waiting to be scheduled")
            if row["key_status"] == "ACTIVE":
                await connection.execute(
                    """
                    UPDATE data_principal_keys SET status = 'RESTRICTED'
                    WHERE tenant_id = $1 AND data_principal_key_id = $2
                    """,
                    tenant_id,
                    row["data_principal_key_id"],
                )
            destroy_at: dt.datetime = max(now, row["last_processing_at"] + ERASURE_FLOOR)
            await connection.execute(
                """
                UPDATE dpdp_erasure_requests
                SET status = 'SCHEDULED', restricted_at = $1, destroy_at = $2, legal_hold_citation = $3
                WHERE request_id = $4 AND tenant_id = $5
                """,
                now,
                destroy_at,
                legal_hold_citation,
                request_id,
                tenant_id,
            )
            return destroy_at

    async def destroy_principal(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        request_id: uuid.UUID,
        *,
        now: dt.datetime,
        delete_object: Callable[[str, str], Awaitable[None]],
    ) -> ErasureReceipt:
        """Destroy the key and wipe mutable personal data for a scheduled request (platform role).

        Reaches the tables of ``ERASURE_WIPED_TABLES`` (ADR-007 section 5). The phone number is read
        once from a ledger row, using this principal's key, because several tables hold the number in
        the clear and can only be found by it. If the key service or that read fails, nothing is
        destroyed and the request stays scheduled, so a retry runs the whole step again.

        A call in progress is never reached by this erasure (SC-269, ``_principal_calls``). This
        person's own call in progress stops the step with ``ErasureCallInProgressError`` before
        anything changes, and the worker runs it again when the call has ended, so a request cannot
        close while some of the person's data is still on a live call's row.

        Idempotent. A request for a key already destroyed is closed without doing anything further.
        Raises ``ErasureNotDueError`` before ``destroy_at`` and ``ErasureOnLegalHoldError`` under a hold.
        """
        request = await self._scheduled_request(connection, tenant_id, request_id, now)
        principal_id: uuid.UUID = request["data_principal_key_id"]
        requested_at: dt.datetime = request["requested_at"]

        # The number lives only in this function's frame. It is never logged or returned.
        number = await self._principal_number(connection, tenant_id, principal_id)
        calls = await self._principal_calls(connection, tenant_id, principal_id, number, requested_at)
        if calls.waiting and request["key_status"] != "DESTROYED":
            logger.warning(
                "erasure request %s waits for %d call(s) in progress", request_id, len(calls.waiting)
            )
            raise ErasureCallInProgressError(
                "a call of this person is in progress, run the destruction again when it has ended"
            )
        objects = await self._erasure_objects(connection, tenant_id, calls.reached, number)
        for uri in sorted(objects.uris()):
            bucket, key = _split_s3_uri(uri)
            await delete_object(bucket, key)

        async with connection.transaction():
            locked = await connection.fetchrow(
                """
                SELECT r.status, k.status AS key_status, k.phone_lookup_hash
                FROM dpdp_erasure_requests AS r
                JOIN data_principal_keys AS k
                  ON k.tenant_id = r.tenant_id AND k.data_principal_key_id = r.data_principal_key_id
                WHERE r.request_id = $1 AND r.tenant_id = $2
                FOR UPDATE OF r, k
                """,
                request_id,
                tenant_id,
            )
            if locked is None:
                raise ErasureRequestError("no such erasure request")
            already_destroyed = locked["key_status"] == "DESTROYED"
            wiped: dict[str, int] = {}
            if not already_destroyed:
                wiped = await self._wipe_mutable_personal_data(
                    connection,
                    tenant_id,
                    principal_id,
                    number=number,
                    lookup_hash=locked["phone_lookup_hash"],
                    requested_at=requested_at,
                    now=now,
                    deleted_uris=objects.uris(),
                )
                await connection.execute(
                    """
                    UPDATE data_principal_keys
                    SET wrapped_key = NULL, phone_lookup_hash = NULL, status = 'DESTROYED',
                        destroyed_at = $1, destroyed_reason = 'ERASURE_REQUEST'
                    WHERE tenant_id = $2 AND data_principal_key_id = $3
                    """,
                    now,
                    tenant_id,
                    principal_id,
                )
                # ADR-007 section 6, step 6. References and counts only, never caller data.
                await connection.execute(
                    """
                    INSERT INTO audit_logs (tenant_id, actor_kind, action, target_kind, target_id, metadata)
                    VALUES ($1, 'SERVICE', 'DPDP_ERASURE_DESTROYED', 'data_principal_key', $2, $3::jsonb)
                    """,
                    tenant_id,
                    str(principal_id),
                    json.dumps(
                        {
                            "request_id": str(request_id),
                            "wiped": wiped,
                            "recordings_deleted": len(objects.recordings),
                            "audio_slices_deleted": len(objects.audio_slices),
                            "lead_files_deleted": len(objects.lead_files),
                            "calls_left_in_progress": calls.left_alone,
                        },
                        sort_keys=True,
                    ),
                )
            await connection.execute(
                """
                UPDATE dpdp_erasure_requests SET status = 'DESTROYED', destroyed_at = $1
                WHERE request_id = $2 AND tenant_id = $3
                """,
                now,
                request_id,
                tenant_id,
            )
        return ErasureReceipt(
            request_id=request_id,
            data_principal_key_id=principal_id,
            already_destroyed=already_destroyed,
            wiped=wiped,
            recordings_deleted=len(objects.recordings),
            audio_slices_deleted=len(objects.audio_slices),
            lead_files_deleted=len(objects.lead_files),
            calls_left_in_progress=calls.left_alone,
        )

    async def _principal_number(
        self, connection: asyncpg.Connection, tenant_id: uuid.UUID, principal_id: uuid.UUID
    ) -> str | None:
        """The principal's phone number, read from any one ledger row with this principal's key.

        Returns None when the principal has no ledger row, or the key is already destroyed. In the
        first case the number cannot be recovered, so only the key and the lookup hash can be reached
        (ADR-007 section 10). A key-service or decryption failure raises: destruction stops there.
        """
        row = await connection.fetchrow(
            """
            SELECT l.consent_id, l.data_principal_phone_encrypted, k.wrapped_key
            FROM dpdp_consent_audit_ledger AS l
            JOIN data_principal_keys AS k
              ON k.tenant_id = l.tenant_id AND k.data_principal_key_id = l.data_principal_key_id
            WHERE l.tenant_id = $1 AND l.data_principal_key_id = $2
            ORDER BY l.chain_seq
            LIMIT 1
            """,
            tenant_id,
            principal_id,
        )
        if row is None or row["wrapped_key"] is None:
            return None
        principal = await self._load(tenant_id, principal_id, row["wrapped_key"])
        return decrypt_phone(
            principal.keys,
            row["data_principal_phone_encrypted"],
            tenant_id=tenant_id,
            consent_id=row["consent_id"],
        )

    async def _principal_calls(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        principal_id: uuid.UUID,
        number: str | None,
        requested_at: dt.datetime,
    ) -> _PrincipalCalls:
        """The calls that belong to this principal, and what this erasure may do with each.

        A call belongs to them if the ledger says so, or if it carries their number and no other
        principal's ledger row claims it (a missed call, say, which has no consent row). A later
        call from the same number under a new key is that new principal's, not this one's
        (ADR-007 section 10). With no number known, only the ledger can link a call.

        A call in progress is never reached by this erasure (SC-269, RT2-04). If it is this
        principal's own, because their ledger row claims it or it carries their number and started
        before the request, the whole destruction waits for it. If it started after the request, it
        is a returning caller's, which can have no consent row for its first seconds because the row
        is written after playout (section 7), and it is left alone.
        """
        rows = await connection.fetch(
            """
            SELECT c.call_id,
                   (c.ended_at IS NULL AND c.call_status = ANY($4::text[])) AS in_progress,
                   c.started_at < $5 AS predates_request,
                   EXISTS (
                       SELECT 1 FROM dpdp_consent_audit_ledger AS own
                       WHERE own.tenant_id = c.tenant_id AND own.call_id = c.call_id
                         AND own.data_principal_key_id = $2
                   ) AS claimed_by_this_principal
            FROM call_sessions AS c
            WHERE c.tenant_id = $1
              AND (
                EXISTS (
                    SELECT 1 FROM dpdp_consent_audit_ledger AS own
                    WHERE own.tenant_id = c.tenant_id AND own.call_id = c.call_id
                      AND own.data_principal_key_id = $2
                )
                OR (
                    c.caller_e164 = $3
                    AND NOT EXISTS (
                        SELECT 1 FROM dpdp_consent_audit_ledger AS other
                        WHERE other.tenant_id = c.tenant_id AND other.call_id = c.call_id
                          AND other.data_principal_key_id IS NOT NULL
                          AND other.data_principal_key_id <> $2
                    )
                )
              )
            """,
            tenant_id,
            principal_id,
            number,
            list(_CALL_IN_PROGRESS_STATUSES),
            requested_at,
        )
        reached: list[uuid.UUID] = []
        waiting: list[uuid.UUID] = []
        left_alone = 0
        for row in rows:
            if not row["in_progress"]:
                reached.append(row["call_id"])
            elif row["claimed_by_this_principal"] or row["predates_request"]:
                waiting.append(row["call_id"])
            else:
                left_alone += 1
        return _PrincipalCalls(reached=reached, waiting=waiting, left_alone=left_alone)

    async def _erasure_objects(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        call_ids: list[uuid.UUID],
        number: str | None,
    ) -> _ErasureObjects:
        recordings = await connection.fetch(
            """
            SELECT recording_s3_uri AS uri FROM call_sessions
            WHERE tenant_id = $1 AND call_id = ANY($2::uuid[]) AND recording_s3_uri IS NOT NULL
            """,
            tenant_id,
            call_ids,
        )
        audio_slices = await connection.fetch(
            """
            SELECT audio_slice_s3_uri AS uri FROM prosody_finetune_dataset
            WHERE tenant_id = $1 AND source_call_id = ANY($2::uuid[]) AND audio_slice_s3_uri IS NOT NULL
            """,
            tenant_id,
            call_ids,
        )
        # The lead file of any campaign this person is listed on. The whole file goes: it holds other
        # people too, but their rows live in campaign_leads and stay (ADR-007 section 5).
        lead_files = await connection.fetch(
            """
            SELECT DISTINCT u.upload_id, u.s3_uri AS uri
            FROM uploads AS u
            JOIN campaigns AS c ON c.tenant_id = u.tenant_id AND c.lead_file_upload_id = u.upload_id
            JOIN campaign_leads AS l ON l.tenant_id = c.tenant_id AND l.campaign_id = c.campaign_id
            WHERE u.tenant_id = $1 AND u.upload_kind = 'CAMPAIGN_CSV' AND u.pii_erased_at IS NULL
              AND (l.call_id = ANY($2::uuid[]) OR l.phone_e164 = $3)
            """,
            tenant_id,
            call_ids,
            number,
        )
        return _ErasureObjects(
            recordings=frozenset(row["uri"] for row in recordings),
            audio_slices=frozenset(row["uri"] for row in audio_slices),
            lead_files=frozenset(row["uri"] for row in lead_files if row["uri"] is not None),
            lead_file_upload_ids=tuple(row["upload_id"] for row in lead_files),
        )

    async def _scheduled_request(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        request_id: uuid.UUID,
        now: dt.datetime,
    ) -> asyncpg.Record:
        request = await connection.fetchrow(
            """
            SELECT r.status, r.data_principal_key_id, r.destroy_at, r.legal_hold_citation,
                   r.requested_at, k.status AS key_status
            FROM dpdp_erasure_requests AS r
            JOIN data_principal_keys AS k
              ON k.tenant_id = r.tenant_id AND k.data_principal_key_id = r.data_principal_key_id
            WHERE r.request_id = $1 AND r.tenant_id = $2
            """,
            request_id,
            tenant_id,
        )
        if request is None:
            raise ErasureRequestError("no such erasure request")
        if request["status"] != "SCHEDULED":
            raise ErasureRequestError("this request is not scheduled")
        if request["legal_hold_citation"] is not None:
            raise ErasureOnLegalHoldError("a legal hold is recorded on this request")
        if now < request["destroy_at"]:
            raise ErasureNotDueError("the retention floor has not ended")
        return request

    async def _wipe_mutable_personal_data(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        principal_id: uuid.UUID,
        *,
        number: str | None,
        lookup_hash: str | None,
        requested_at: dt.datetime,
        now: dt.datetime,
        deleted_uris: frozenset[str],
    ) -> dict[str, int]:
        """Overwrite this principal's personal data in every table of ``ERASURE_WIPED_TABLES``.

        Runs inside the destruction transaction. Each statement only ever writes the erased state
        (``pii_erased_at`` and the columns its table's CHECK requires) and only for this tenant.
        Rows of a call in progress are never written (SC-269): that call is outside ``call_ids``,
        and the number-based branches below skip rows whose call is in progress. Returns the number
        of rows erased per table. Raises ``ErasureRetryError`` if an object appeared since the
        deletion step and ``ErasureCallInProgressError`` if a call of this person is now in
        progress: the transaction rolls back and nothing is lost.
        """
        calls = await self._principal_calls(connection, tenant_id, principal_id, number, requested_at)
        if calls.waiting:
            raise ErasureCallInProgressError(
                "a call of this person is in progress, run the destruction again when it has ended"
            )
        call_ids = calls.reached
        objects = await self._erasure_objects(connection, tenant_id, call_ids, number)
        if objects.uris() - deleted_uris:
            raise ErasureRetryError("a stored object appeared during erasure, run the destruction again")

        async def update(sql: str, *parameters: object) -> int:
            status: str = await connection.execute(sql, *parameters)
            return int(status.rsplit(" ", 1)[1])

        wiped: dict[str, int] = {}
        wiped["uploads"] = await update(
            """
            UPDATE uploads
            SET s3_uri = NULL, source_url = NULL, original_file_name = NULL, pii_erased_at = $3
            WHERE tenant_id = $1 AND upload_id = ANY($2::uuid[]) AND pii_erased_at IS NULL
            """,
            tenant_id,
            list(objects.lead_file_upload_ids),
            now,
        )
        wiped["call_sessions"] = await update(
            """
            UPDATE call_sessions
            SET caller_e164 = NULL, sip_diversion_e164 = NULL, recording_s3_uri = NULL,
                transcript_redacted = '[]'::jsonb, structured_extraction = '{}'::jsonb,
                dynamic_session_facts = '{}'::jsonb, pii_erased_at = $3
            WHERE tenant_id = $1 AND call_id = ANY($2::uuid[]) AND pii_erased_at IS NULL
            """,
            tenant_id,
            call_ids,
            now,
        )
        escalation_rows = await connection.fetch(
            """
            UPDATE needs_you_escalations AS e
            SET caller_phone = NULL, unverified_question_transcript = NULL,
                unverified_question_summary = NULL, pii_erased_at = $3
            WHERE e.tenant_id = $1 AND e.pii_erased_at IS NULL
              AND (
                e.call_id = ANY($2::uuid[])
                OR (
                    e.caller_phone = $4
                    AND NOT EXISTS (
                        SELECT 1 FROM dpdp_consent_audit_ledger AS other
                        WHERE other.tenant_id = e.tenant_id AND other.call_id = e.call_id
                          AND other.data_principal_key_id IS NOT NULL
                          AND other.data_principal_key_id <> $5
                    )
                    AND NOT EXISTS (
                        SELECT 1 FROM call_sessions AS live
                        WHERE live.tenant_id = e.tenant_id AND live.call_id = e.call_id
                          AND live.ended_at IS NULL AND live.call_status = ANY($6::text[])
                    )
                )
              )
            RETURNING e.escalation_id
            """,
            tenant_id,
            call_ids,
            now,
            number,
            principal_id,
            list(_CALL_IN_PROGRESS_STATUSES),
        )
        wiped["needs_you_escalations"] = len(escalation_rows)
        wiped["whatsapp_messages"] = await update(
            """
            UPDATE whatsapp_messages AS w
            SET peer_e164 = NULL, payload = '{}'::jsonb, pii_erased_at = $3
            WHERE w.tenant_id = $1 AND w.pii_erased_at IS NULL
              AND (
                w.call_id = ANY($2::uuid[])
                OR w.escalation_id = ANY($4::uuid[])
                OR (
                    w.card_type = ANY($5::text[])
                    AND w.peer_e164 = $6
                    AND (
                        w.call_id IS NULL
                        OR (
                            NOT EXISTS (
                                SELECT 1 FROM dpdp_consent_audit_ledger AS other
                                WHERE other.tenant_id = w.tenant_id AND other.call_id = w.call_id
                                  AND other.data_principal_key_id IS NOT NULL
                                  AND other.data_principal_key_id <> $7
                            )
                            AND NOT EXISTS (
                                SELECT 1 FROM call_sessions AS live
                                WHERE live.tenant_id = w.tenant_id AND live.call_id = w.call_id
                                  AND live.ended_at IS NULL AND live.call_status = ANY($8::text[])
                            )
                        )
                    )
                )
              )
            """,
            tenant_id,
            call_ids,
            now,
            [row["escalation_id"] for row in escalation_rows],
            list(_CALLER_FACING_CARDS),
            number,
            principal_id,
            list(_CALL_IN_PROGRESS_STATUSES),
        )
        wiped["campaign_leads"] = await update(
            """
            UPDATE campaign_leads AS l
            SET phone_e164 = NULL, customer_name = NULL, dynamic_session_facts = '{}'::jsonb,
                pii_erased_at = $3
            WHERE l.tenant_id = $1 AND l.pii_erased_at IS NULL
              AND (
                l.call_id = ANY($2::uuid[])
                OR (
                    l.phone_e164 = $4
                    AND NOT EXISTS (
                        SELECT 1 FROM call_sessions AS live
                        WHERE live.tenant_id = l.tenant_id AND live.call_id = l.call_id
                          AND live.ended_at IS NULL AND live.call_status = ANY($5::text[])
                    )
                )
              )
            """,
            tenant_id,
            call_ids,
            now,
            number,
            list(_CALL_IN_PROGRESS_STATUSES),
        )
        # A webhook payload names its call by the API id (SC-006) and a WhatsApp card by the plain id.
        # An event wiped while still pending must not be delivered: the outbox relay has to treat
        # pii_erased_at as "do not send" (ADR-007 section 6).
        wiped["outbox_events"] = await update(
            """
            UPDATE outbox_events
            SET payload = '{}'::jsonb, pii_erased_at = $3
            WHERE tenant_id = $1 AND pii_erased_at IS NULL
              AND (
                payload -> 'data' ->> 'call_id' = ANY($2::text[])
                OR payload ->> 'call_id' = ANY($4::text[])
              )
            """,
            tenant_id,
            [f"call_{call_id.hex}" for call_id in call_ids],
            now,
            [str(call_id) for call_id in call_ids],
        )
        wiped["mcp_tool_invocations"] = await update(
            """
            UPDATE mcp_tool_invocations
            SET request_redacted = NULL, response_mapped = NULL, pii_erased_at = $3
            WHERE tenant_id = $1 AND call_id = ANY($2::uuid[]) AND pii_erased_at IS NULL
            """,
            tenant_id,
            call_ids,
            now,
        )
        wiped["prosody_finetune_dataset"] = await update(
            """
            UPDATE prosody_finetune_dataset
            SET original_ai_text = NULL, corrected_prosody_markup = NULL, audio_slice_s3_uri = NULL,
                pii_erased_at = $3
            WHERE tenant_id = $1 AND source_call_id = ANY($2::uuid[]) AND pii_erased_at IS NULL
            """,
            tenant_id,
            call_ids,
            now,
        )
        # Keyed by the number's lookup hash, never the number. Left alone while another live key
        # still holds this number (a returning caller, ADR-007 section 10): that key still relies on
        # the row, and the hash remains on the key row anyway. Whether an opt-out should outlive
        # erasure is question Q11 in ADR-007 section 12, not something this code decides.
        wiped["recipient_preferences"] = await update(
            """
            UPDATE recipient_preferences AS p
            SET phone_lookup_hash = NULL, pii_erased_at = $3
            WHERE p.tenant_id = $1 AND p.phone_lookup_hash = $2 AND p.pii_erased_at IS NULL
              AND NOT EXISTS (
                SELECT 1 FROM data_principal_keys AS other
                WHERE other.tenant_id = p.tenant_id
                  AND other.phone_lookup_hash = p.phone_lookup_hash
                  AND other.data_principal_key_id <> $4
              )
            """,
            tenant_id,
            lookup_hash,
            now,
            principal_id,
        )
        return wiped

    async def mark_verified(
        self,
        connection: asyncpg.Connection,
        tenant_id: uuid.UUID,
        request_id: uuid.UUID,
        *,
        now: dt.datetime,
    ) -> ErasureVerification:
        """Run the ADR-007 section 6 step 6 checks, and mark the request VERIFIED only if they pass.

        In one transaction with the status change, so nothing can slip between the checks and the
        status (platform role): the principal's key is gone and a sample ledger row of this principal
        can no longer be decrypted, the tenant's whole chain verifies, and an ``audit_logs`` row
        records the outcome. A failed check leaves the request ``DESTROYED``, writes a
        ``DPDP_ERASURE_VERIFICATION_FAILED`` audit row, logs an error (the alarm, SC-268) and raises
        ``ErasureVerificationError`` saying why. Raises ``ErasureRequestError`` if the request is not
        waiting to be verified.
        """
        failures: list[str] = []
        async with connection.transaction():
            request = await connection.fetchrow(
                """
                SELECT status, data_principal_key_id
                FROM dpdp_erasure_requests
                WHERE request_id = $1 AND tenant_id = $2
                FOR UPDATE
                """,
                request_id,
                tenant_id,
            )
            if request is None or request["status"] != "DESTROYED":
                raise ErasureRequestError("this request is not waiting to be verified")
            principal_id: uuid.UUID = request["data_principal_key_id"]

            sample_consent_id, decryption_failures = await self._sample_decryption_failures(
                connection, tenant_id, principal_id
            )
            failures.extend(decryption_failures)
            chain = await self.verify_tenant_chain(connection, tenant_id)
            if not chain.ok:
                failures.append(
                    f"the tenant's consent chain does not verify "
                    f"({len(chain.problems)} problems, first: {chain.problems[0]})"
                )

            # The outcome goes on the record first, whichever way it went: references and counts
            # only (SC-271). If this row cannot be written, VERIFIED is never set.
            await connection.execute(
                """
                INSERT INTO audit_logs (tenant_id, actor_kind, action, target_kind, target_id, metadata)
                VALUES ($1, 'SERVICE', $2, 'dpdp_erasure_request', $3, $4::jsonb)
                """,
                tenant_id,
                "DPDP_ERASURE_VERIFICATION_FAILED" if failures else "DPDP_ERASURE_VERIFIED",
                str(request_id),
                json.dumps(
                    {
                        "data_principal_key_id": str(principal_id),
                        "sample_consent_id": None if sample_consent_id is None else str(sample_consent_id),
                        "chain_rows_checked": chain.rows_checked,
                        "failed_checks": failures,
                    },
                    sort_keys=True,
                ),
            )
            if not failures:
                await connection.execute(
                    """
                    UPDATE dpdp_erasure_requests SET status = 'VERIFIED', verified_at = $1
                    WHERE request_id = $2 AND tenant_id = $3 AND status = 'DESTROYED'
                    """,
                    now,
                    request_id,
                    tenant_id,
                )
        if failures:
            logger.error("erasure request %s failed verification: %s", request_id, "; ".join(failures))
            raise ErasureVerificationError(request_id, tuple(failures))
        return ErasureVerification(
            request_id=request_id,
            data_principal_key_id=principal_id,
            sample_consent_id=sample_consent_id,
            chain_rows_checked=chain.rows_checked,
        )

    async def _sample_decryption_failures(
        self, connection: asyncpg.Connection, tenant_id: uuid.UUID, principal_id: uuid.UUID
    ) -> tuple[uuid.UUID | None, list[str]]:
        """Step 6: this principal's key is gone and a sample of their ledger rows no longer opens.

        Returns the sample row's id and the failures. A principal with no ledger row has no
        ciphertext to try, so only the key check applies to it (ADR-007 section 10). With no key
        material left, the row cannot be opened by anyone; a wrapped key that is still there is
        tried for real, so the audit row can say whether the number is still readable.
        """
        key = await connection.fetchrow(
            """
            SELECT status, wrapped_key, phone_lookup_hash
            FROM data_principal_keys
            WHERE tenant_id = $1 AND data_principal_key_id = $2
            """,
            tenant_id,
            principal_id,
        )
        failures: list[str] = []
        if (
            key is None
            or key["status"] != "DESTROYED"
            or key["wrapped_key"] is not None
            or key["phone_lookup_hash"] is not None
        ):
            failures.append("the principal's key has not been destroyed")
        sample = await connection.fetchrow(
            """
            SELECT consent_id, data_principal_phone_encrypted
            FROM dpdp_consent_audit_ledger
            WHERE tenant_id = $1 AND data_principal_key_id = $2
              AND data_principal_phone_encrypted IS NOT NULL
            ORDER BY chain_seq
            LIMIT 1
            """,
            tenant_id,
            principal_id,
        )
        if sample is None:
            return None, failures
        sample_consent_id: uuid.UUID = sample["consent_id"]
        if key is not None and key["wrapped_key"] is not None:
            try:
                principal = await self._load(tenant_id, principal_id, key["wrapped_key"])
                decrypt_phone(
                    principal.keys,
                    sample["data_principal_phone_encrypted"],
                    tenant_id=tenant_id,
                    consent_id=sample_consent_id,
                )
            except (PhoneDecryptionError, ProviderError) as error:
                failures.append(f"the sample row would not open, but its key exists: {type(error).__name__}")
            else:
                failures.append("the sample ledger row still decrypts")
        return sample_consent_id, failures


def _checked_restricted_read_reason(reason: object) -> str:
    """The reason for a restricted read, cleaned and checked. Raises ``RestrictedReadReasonError``.

    Required, and it must hold no phone number, because ``audit_logs.reason`` is defined as holding
    no personal data (SC-271). A full phone number has at least ten digits, counted across numerals
    of any script and number words together, so a reason that would hold one is refused. It cannot
    stop a name typed in plain words; the compliance operator's training and SC-271's on-write
    validation (Wave 1) carry that.
    """
    if not isinstance(reason, str):
        raise RestrictedReadReasonError("a restricted read needs a written reason")
    cleaned = " ".join(reason.split())
    if len(cleaned) < _REASON_MIN_CHARS:
        raise RestrictedReadReasonError("a restricted read needs a written reason")
    if len(cleaned) > _REASON_MAX_CHARS:
        raise RestrictedReadReasonError("the reason for a restricted read is too long")
    digits = sum(1 for character in cleaned if character.isdigit())
    digits += sum(
        digit_yield(canon_word(word)) or 0 for word in _REASON_TOKEN_SPLIT_RE.split(cleaned) if word
    )
    if digits > _REASON_MAX_DIGITS:
        raise RestrictedReadReasonError(
            "a restricted read reason must hold fewer than ten digits, in case they are a phone number"
        )
    return cleaned


def _split_s3_uri(uri: str) -> tuple[str, str]:
    if not uri.startswith(_S3_URI_PREFIX) or "/" not in uri[len(_S3_URI_PREFIX) :]:
        raise UnreachableRecordingError("a recording location is not an s3 URI")
    bucket, _, key = uri[len(_S3_URI_PREFIX) :].partition("/")
    if not bucket or not key:
        raise UnreachableRecordingError("a recording location is not an s3 URI")
    return bucket, key
