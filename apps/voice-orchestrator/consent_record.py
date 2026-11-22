"""Writes the consent row of a call: proof that the caller was told they are speaking to an AI.

One row per call goes into the append-only consent ledger (``dpdp_consent_audit_ledger``), once
the opening line has actually been played to the caller, or at the end of the call with
``ai_disclosure_played = false`` when the caller left before it finished. The caller's number is
stored encrypted under a key of their own, so it can be erased later without touching the ledger
(ADR-007). A withheld number, or a test call from the Control Room, has no number to store.

Nothing here is on the audio path. A failed write is logged, without the caller's number, and
never ends the call.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid
from typing import Final

import asyncpg
from consent_keys import ServerKeyring

from arohha_contracts.consent_chain import tenant_chain_key, tenant_lookup_key
from arohha_contracts.consent_writer import (
    PrincipalVanishedError,
    append_consent_row,
    find_or_create_principal,
)
from arohha_contracts.providers import ProviderError

logger = logging.getLogger("consent")

# The number and its token are kept for a year from the caller's last call, the minimum the DPDP
# Rules set (Rule 8(3)), plus a day so the floor is never cut short. ADR-007 section 5 proposes
# this period; the founder and a lawyer set the final one.
RETENTION: Final = dt.timedelta(days=366)
CHAIN_KEY_VERSION: Final = 1
_MASTER_KEY_BYTES: Final = 32

# What the caller's data is processed for, by the kind of call (the ledger's closed list).
PURPOSE_INBOUND: Final = "INBOUND_SERVICE_ENQUIRY"
PURPOSE_TEST: Final = "CALL_LAB_TEST"
PURPOSE_LEAD: Final = "LEAD_QUALIFICATION"


def purpose_for(direction: str) -> str:
    """The purpose of a call when the caller of ``CallSession`` did not name one."""
    return PURPOSE_INBOUND if direction == "INBOUND" else PURPOSE_TEST


def _master_key(value: str, name: str) -> bytes:
    try:
        key = bytes.fromhex(value.strip())
    except ValueError:
        key = b""
    if len(key) != _MASTER_KEY_BYTES:
        raise ValueError(f"{name} must be 64 hex characters (a 256-bit key)")
    return key


class ConsentRecorder:
    """Appends consent rows for this worker's calls."""

    def __init__(self, database_url: str, root_key_hex: str, lookup_master_hex: str, chain_master_hex: str):
        self._database_url = database_url
        self._keyring = ServerKeyring.from_hex(root_key_hex)
        self._lookup_master = _master_key(lookup_master_hex, "CONSENT_LOOKUP_MASTER")
        self._chain_master = _master_key(chain_master_hex, "CONSENT_CHAIN_MASTER")

    async def record(
        self,
        *,
        tenant_id: uuid.UUID,
        call_id: uuid.UUID,
        caller_e164: str | None,
        direction: str,
        route: str,
        purpose: str,
        disclosure_played: bool,
        disclosure_ms: int,
        a2p_declaration_ref: str | None,
    ) -> bool:
        """Write the row. True when it is in the ledger."""
        created_at = dt.datetime.now(dt.UTC)
        try:
            connection = await asyncpg.connect(self._database_url, timeout=10)
            try:
                principal = None
                if caller_e164 is not None:
                    principal = await find_or_create_principal(
                        connection,
                        tenant_id,
                        caller_e164,
                        kms=self._keyring,
                        kms_key_id=self._keyring.key_id,
                        lookup_key=tenant_lookup_key(self._lookup_master, tenant_id),
                    )
                await append_consent_row(
                    connection,
                    tenant_id,
                    chain_key=tenant_chain_key(self._chain_master, tenant_id),
                    chain_key_version=CHAIN_KEY_VERSION,
                    principal=principal,
                    e164=caller_e164,
                    call_id=call_id,
                    direction=direction,
                    trai_series_used=route,
                    ai_disclosure_played=disclosure_played,
                    disclosure_timestamp_ms=max(disclosure_ms, 0),
                    consent_purpose=purpose,
                    retention_expires_at=created_at + RETENTION,
                    created_at=created_at,
                    a2p_declaration_ref=a2p_declaration_ref,
                )
            finally:
                await connection.close()
        except (asyncpg.PostgresError, OSError, TimeoutError, ProviderError, PrincipalVanishedError) as error:
            # The error's own text can quote a row, so only its type is logged.
            logger.error("the consent row of call %s was not written: %s", call_id, type(error).__name__)
            return False
        return True
