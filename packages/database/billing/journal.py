"""The double-entry journal in PostgreSQL: the only system of record for money (SC-026).

Every function here runs as the ``arohha_platform`` role. Each journal entry is written under
a row lock on the tenant's ``billing_accounts`` row, so per-tenant entries are strictly ordered
and ``balance_after_paise`` is always computed from the latest committed entry.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from arohha_contracts.generated.billing_v1 import CallSettlement
from billing.money import (
    PULSE_SECONDS,
    RENEWAL_LEAD_SECONDS,
    billed_pulses,
    charge_paise,
)
from billing.runtime import DbConnection
from billing.wallet import BillingMode

ACCOUNT_CUSTOMER_WALLET = "CUSTOMER_WALLET"
ACCOUNT_REVENUE = "REVENUE_VOICE_PULSES"
ACCOUNT_GATEWAY_CLEARING = "PAYMENT_GATEWAY_CLEARING"
ACCOUNT_PLATFORM_CREDIT = "PLATFORM_ADMIN_CREDIT"

REFERENCE_CALL_SETTLEMENT = "CALL_SETTLEMENT"
REFERENCE_WALLET_TOPUP = "WALLET_TOPUP"
REFERENCE_MANUAL_ADJUSTMENT = "MANUAL_ADJUSTMENT"

EVENT_WALLET_CREDIT = "WALLET_CREDIT"


class SettlementRejectedError(ValueError):
    """A settlement whose arithmetic does not hold. Money is never posted from it."""


class MissingBillingAccountError(LookupError):
    """The tenant has no billing_accounts row."""


@dataclass(frozen=True, slots=True)
class SettlementResult:
    tenant_id: UUID
    call_id: UUID
    journal_entry_written: bool
    balance_after_paise: int | None


def _validate(settlement: CallSettlement) -> None:
    """Checks the invariants of ADR-005 before any money moves."""
    if settlement.pulse_cost_paise <= 0:
        raise SettlementRejectedError(f"pulse cost must be positive paise for call {settlement.call_id}")
    if settlement.billed_pulses > settlement.reserved_pulses:
        raise SettlementRejectedError(f"billed exceeds reserved for call {settlement.call_id}")
    if settlement.charged_paise != charge_paise(settlement.billed_pulses, settlement.pulse_cost_paise):
        raise SettlementRejectedError(f"charge is not billed pulses x cost for call {settlement.call_id}")
    if settlement.refund_paise > charge_paise(
        settlement.reserved_pulses - settlement.billed_pulses, settlement.pulse_cost_paise
    ):
        raise SettlementRejectedError(f"refund exceeds unstarted pulses for call {settlement.call_id}")


async def ledger_balance_paise(conn: DbConnection, tenant_id: UUID) -> int:
    """The wallet balance as the journal defines it: credits minus debits on CUSTOMER_WALLET."""
    balance: int = await conn.fetchval(
        """
        SELECT COALESCE(SUM(CASE WHEN credit_account = $2 THEN amount_paise ELSE 0 END), 0)::bigint
             - COALESCE(SUM(CASE WHEN debit_account = $2 THEN amount_paise ELSE 0 END), 0)::bigint
        FROM ledger_journal_entries
        WHERE tenant_id = $1
        """,
        tenant_id,
        ACCOUNT_CUSTOMER_WALLET,
    )
    return balance


async def _last_balance_paise(conn: DbConnection, tenant_id: UUID) -> int:
    balance: int | None = await conn.fetchval(
        """
        SELECT balance_after_paise
        FROM ledger_journal_entries
        WHERE tenant_id = $1
        ORDER BY entry_seq DESC
        LIMIT 1
        """,
        tenant_id,
    )
    return 0 if balance is None else balance


async def post_call_settlement(conn: DbConnection, settlement: CallSettlement) -> SettlementResult:
    """Applies a CallSettlement to PostgreSQL, once.

    The caller acknowledges the stream entry only after this returns. A redelivery runs this
    function again, and the UNIQUE constraint on (reference_type, reference_id) means the second
    run writes nothing.
    """
    _validate(settlement)
    tenant_id = settlement.tenant_id
    call_id = settlement.call_id

    async with conn.transaction():
        account = await conn.fetchrow(
            "SELECT tenant_id, pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1 FOR UPDATE",
            tenant_id,
        )
        if account is None:
            raise MissingBillingAccountError(f"no billing account for tenant {tenant_id}")
        if (
            settlement.billing_mode == "PREPAID_WALLET"
            and account["pulse_cost_paise"] != settlement.pulse_cost_paise
        ):
            raise SettlementRejectedError(
                f"prepaid pulse cost {settlement.pulse_cost_paise} does not match account plan "
                f"({account['pulse_cost_paise']}) for call {call_id}"
            )

        entry_id: UUID | None = None
        balance_after: int | None = None
        if settlement.charged_paise > 0:
            balance_after = await _last_balance_paise(conn, tenant_id) - settlement.charged_paise
            entry_id = await conn.fetchval(
                """
                INSERT INTO ledger_journal_entries (
                    tenant_id, reference_type, reference_id, debit_account, credit_account,
                    amount_paise, balance_after_paise, metadata
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
                ON CONFLICT (reference_type, reference_id) DO NOTHING
                RETURNING entry_id
                """,
                tenant_id,
                REFERENCE_CALL_SETTLEMENT,
                call_id,
                ACCOUNT_CUSTOMER_WALLET,
                ACCOUNT_REVENUE,
                settlement.charged_paise,
                balance_after,
                json.dumps(
                    {
                        "event_id": str(settlement.event_id),
                        "billed_pulses": settlement.billed_pulses,
                        "reserved_pulses": settlement.reserved_pulses,
                        "pulse_cost_paise": settlement.pulse_cost_paise,
                        "answered_seconds": settlement.answered_seconds,
                        "settled_by": settlement.settled_by,
                    },
                    sort_keys=True,
                ),
            )
            if entry_id is not None:
                await conn.execute(
                    "UPDATE billing_accounts SET wallet_balance_paise = $1 WHERE tenant_id = $2",
                    balance_after,
                    tenant_id,
                )

        await conn.execute(
            """
            UPDATE call_sessions
            SET billed_pulses = $1,
                charged_amount_paise = $2,
                duration_seconds = $3,
                ended_at = COALESCE(ended_at, $4),
                reserved_pulses = GREATEST(reserved_pulses, $5),
                pulse_cost_paise = COALESCE(pulse_cost_paise, $6),
                settled_at = NOW(),
                settled_by = $7,
                call_status = CASE
                    WHEN call_status IN ('RINGING', 'IN_PROGRESS') THEN $10
                    ELSE call_status
                END
            WHERE tenant_id = $8 AND call_id = $9 AND settled_at IS NULL
            """,
            settlement.billed_pulses,
            settlement.charged_paise,
            settlement.answered_seconds,
            settlement.ended_at,
            settlement.reserved_pulses,
            settlement.pulse_cost_paise,
            settlement.settled_by,
            tenant_id,
            call_id,
            # A status the worker already wrote is kept. A dead worker's call counts as failed.
            "FAILED" if settlement.settled_by == "RECONCILER" else "COMPLETED_RESOLVED",
        )

    return SettlementResult(
        tenant_id=tenant_id,
        call_id=call_id,
        journal_entry_written=entry_id is not None,
        balance_after_paise=balance_after if entry_id is not None else None,
    )


async def settle_direct(
    conn: DbConnection,
    *,
    tenant_id: UUID,
    call_id: UUID,
    billing_mode: BillingMode,
    pulse_cost_paise: int,
    reserved_pulses: int,
    answered_seconds: int,
    ended_at: datetime,
) -> SettlementResult:
    """The direct path for a worker that found its lease gone (ADR-005 rebuild step 4).

    The worker uses its own counters. No refund reaches Redis in this case: the wallet was
    rebuilt without this call's reservations, and the true-up restores the exact balance later.
    """
    billed = billed_pulses(answered_seconds, reserved_pulses)
    settlement = CallSettlement(
        event_id=uuid4(),
        tenant_id=tenant_id,
        call_id=call_id,
        billing_mode=billing_mode,
        pulse_cost_paise=pulse_cost_paise,
        reserved_pulses=reserved_pulses,
        billed_pulses=billed,
        charged_paise=charge_paise(billed, pulse_cost_paise),
        refund_paise=0,
        answered_seconds=answered_seconds,
        ended_at=ended_at,
        settled_by="WORKER",
    )
    return await post_call_settlement(conn, settlement)


async def post_wallet_topup(
    conn: DbConnection,
    *,
    tenant_id: UUID,
    payment_id: UUID,
    amount_paise: int,
    provider: str,
    provider_payment_id: str,
) -> UUID | None:
    """Records a captured top-up: the payment, the journal entry and the outbox event, atomically.

    Returns the WALLET_CREDIT event id, or None if this payment was already posted. The relay
    applies the event with ``credit_wallet.lua``, and rebuild uses it to avoid double-counting
    (ADR-005).
    """
    if amount_paise <= 0:
        raise SettlementRejectedError("a top-up must be a positive whole number of paise")

    async with conn.transaction():
        account = await conn.fetchrow(
            "SELECT tenant_id FROM billing_accounts WHERE tenant_id = $1 FOR UPDATE",
            tenant_id,
        )
        if account is None:
            raise MissingBillingAccountError(f"no billing account for tenant {tenant_id}")

        await conn.execute(
            """
            INSERT INTO payments (
                payment_id, tenant_id, provider, provider_payment_id, amount_paise, purpose, status,
                captured_at
            )
            VALUES ($1, $2, $3, $4, $5, 'WALLET_TOPUP', 'CAPTURED', NOW())
            ON CONFLICT (payment_id) DO NOTHING
            """,
            payment_id,
            tenant_id,
            provider,
            provider_payment_id,
            amount_paise,
        )

        balance_after = await _last_balance_paise(conn, tenant_id) + amount_paise
        entry_id: UUID | None = await conn.fetchval(
            """
            INSERT INTO ledger_journal_entries (
                tenant_id, reference_type, reference_id, debit_account, credit_account,
                amount_paise, balance_after_paise, metadata
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
            ON CONFLICT (reference_type, reference_id) DO NOTHING
            RETURNING entry_id
            """,
            tenant_id,
            REFERENCE_WALLET_TOPUP,
            payment_id,
            ACCOUNT_GATEWAY_CLEARING,
            ACCOUNT_CUSTOMER_WALLET,
            amount_paise,
            balance_after,
            json.dumps({"provider": provider}, sort_keys=True),
        )
        if entry_id is None:
            return None

        await conn.execute(
            "UPDATE billing_accounts SET wallet_balance_paise = $1 WHERE tenant_id = $2",
            balance_after,
            tenant_id,
        )
        event_id: UUID = await conn.fetchval(
            """
            INSERT INTO outbox_events (tenant_id, event_type, payload)
            VALUES ($1, $2, $3::jsonb)
            RETURNING event_id
            """,
            tenant_id,
            EVENT_WALLET_CREDIT,
            json.dumps(
                {"payment_id": str(payment_id), "amount_paise": amount_paise},
                sort_keys=True,
            ),
        )
    return event_id


async def post_manual_wallet_credit(
    conn: DbConnection,
    *,
    tenant_id: UUID,
    adjustment_id: UUID,
    amount_paise: int,
    reason: str = "control_room_credit",
) -> UUID | None:
    """Credit a tenant's wallet from the Control Room via ledger_journal_entries (no payments row)."""
    if amount_paise <= 0:
        raise SettlementRejectedError("a credit must be a positive whole number of paise")

    async with conn.transaction():
        await conn.execute(
            """
            INSERT INTO billing_accounts (tenant_id, billing_mode, rate_per_minute_paise)
            VALUES ($1, 'PREPAID_WALLET', 600)
            ON CONFLICT (tenant_id) DO NOTHING
            """,
            tenant_id,
        )
        account = await conn.fetchrow(
            "SELECT tenant_id FROM billing_accounts WHERE tenant_id = $1 FOR UPDATE",
            tenant_id,
        )
        if account is None:
            raise MissingBillingAccountError(f"no billing account for tenant {tenant_id}")

        balance_after = await _last_balance_paise(conn, tenant_id) + amount_paise
        entry_id: UUID | None = await conn.fetchval(
            """
            INSERT INTO ledger_journal_entries (
                tenant_id, reference_type, reference_id, debit_account, credit_account,
                amount_paise, balance_after_paise, metadata
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb)
            ON CONFLICT (reference_type, reference_id) DO NOTHING
            RETURNING entry_id
            """,
            tenant_id,
            REFERENCE_MANUAL_ADJUSTMENT,
            adjustment_id,
            ACCOUNT_PLATFORM_CREDIT,
            ACCOUNT_CUSTOMER_WALLET,
            amount_paise,
            balance_after,
            json.dumps({"reason": reason}, sort_keys=True),
        )
        if entry_id is None:
            return None

        await conn.execute(
            "UPDATE billing_accounts SET wallet_balance_paise = $1 WHERE tenant_id = $2",
            balance_after,
            tenant_id,
        )
        event_id: UUID = await conn.fetchval(
            """
            INSERT INTO outbox_events (tenant_id, event_type, payload)
            VALUES ($1, $2, $3::jsonb)
            RETURNING event_id
            """,
            tenant_id,
            EVENT_WALLET_CREDIT,
            json.dumps(
                {"adjustment_id": str(adjustment_id), "amount_paise": amount_paise},
                sort_keys=True,
            ),
        )
    return event_id


async def undelivered_credit_event_ids(conn: DbConnection, tenant_id: UUID) -> tuple[str, ...]:
    """WALLET_CREDIT events not yet marked delivered: journal says yes, Redis may not have them."""
    rows = await conn.fetch(
        """
        SELECT event_id
        FROM outbox_events
        WHERE tenant_id = $1 AND event_type = $2 AND status <> 'DELIVERED'
        ORDER BY created_at, event_id
        """,
        tenant_id,
        EVENT_WALLET_CREDIT,
    )
    return tuple(str(row["event_id"]) for row in rows)


async def open_call_reservations_paise(conn: DbConnection, tenant_id: UUID, pulse_cost_paise: int) -> int:
    """What a rebuild must hold back for the tenant's unsettled calls (ADR-005 rebuild step 2).

    Sum over every unsettled call that could have reserved a pulse (SC-284), of
    ``(GREATEST(reserved_pulses, scheduled_pulses) + 1) x pulse cost`` (SC-266, SC-276). A finished,
    unsettled call may have reserved pulses it never persisted, and its debit is not in the ledger
    yet, whatever its persisted count. A never-answered status with no persisted pulses (queued,
    blocked by compliance, no answer, missed, refused for funds) cannot have reserved one, so it
    holds back nothing and cannot empty a wallet as it ages. The worker reserves its first pulse
    only once the call is answered (Wave 1). ``arohha_call_could_have_reserved`` in the migration
    is the only definition of this set; the true-up and the lost-settlement pass use it too.

    ``scheduled_pulses`` is what the renewal schedule allows for the call's elapsed time: one
    pulse at call start and renewals at 25 s, 55 s, 85 s and so on, which is
    ``1 + floor((elapsed + 5) / 30)``. A call cannot have reserved more than that, however far
    behind the worker's persistence is, so the persisted copy may lag by any number of renewals.
    The extra pulse covers a renewal landing right at a schedule boundary. The result can
    understate the balance but cannot overstate it.

    Elapsed time is the database's own clock, ``NOW() - started_at``, clamped at zero. A worker
    never writes ``started_at``: it is ``NOT NULL DEFAULT NOW()`` and ``arohha_app`` has no INSERT
    or UPDATE privilege on it, so a worker's clock skew cannot understate the elapsed time. An
    unsettled call whose row says it has ended keeps counting from ``started_at``, because
    ``ended_at`` is written from the worker's clock. That can only over-subtract, until the settler
    or the reconciler closes the call and the true-up restores the exact ledger.

    ``EXTRACT(EPOCH ...)`` is ``numeric`` on PostgreSQL 14 and later, so no float enters. The
    call's own recorded cost is used when it has one.
    """
    total: int = await conn.fetchval(
        """
        SELECT COALESCE(SUM(
            (GREATEST(
                reserved_pulses,
                1 + floor(
                    (EXTRACT(EPOCH FROM GREATEST(NOW() - started_at, INTERVAL '0')) + $3::int) / $4::int
                )::bigint
            ) + 1) * COALESCE(pulse_cost_paise, $2)
        ), 0)::bigint
        FROM call_sessions
        WHERE tenant_id = $1
          AND settled_at IS NULL
          AND arohha_call_could_have_reserved(call_status, reserved_pulses)
        """,
        tenant_id,
        pulse_cost_paise,
        RENEWAL_LEAD_SECONDS,
        PULSE_SECONDS,
    )
    return total
