"""Rebuild a wallet in Redis from the PostgreSQL ledger (ADR-005 "Rebuild if Redis loses a balance").

Triggered by ``WALLET_NOT_LOADED``. Runs once per tenant under a PostgreSQL advisory lock:

1. One repeatable-read snapshot gives the ledger balance, the open calls and the top-up events
   not yet applied to Redis.
2. ``balance = ledger - sum((GREATEST(reserved_pulses, scheduled_pulses) + 1) x pulse_cost)``
   over every call with ``settled_at IS NULL``, whatever its status or persisted count (SC-284).
   ``scheduled_pulses`` is what the renewal schedule allows for the call's elapsed time on the
   database's clock (SC-266), so the persisted copy may lag by any number of renewals. The result
   can understate but not overstate, on two assumptions: the worker writes the call row before
   its first reservation and it renews on the schedule (``reserve_pulse.lua`` does not check it).
   Prepaid wallets are floored at 0.
3. ``load_wallet.lua`` sets the balance only if the key is absent, marks those events applied,
   and sets the rebuilt flag.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from redis.asyncio.cluster import RedisCluster

from billing.journal import (
    ledger_balance_paise,
    open_call_reservations_paise,
    undelivered_credit_event_ids,
)
from billing.keyspace import TENANTS_WITH_ACTIVITY_KEY
from billing.runtime import DbConnection
from billing.scripts import BillingScripts
from billing.wallet import load_wallet

RebuildStatus = Literal["LOADED", "ALREADY_LOADED", "ALREADY_RUNNING"]


@dataclass(frozen=True, slots=True)
class RebuildResult:
    status: RebuildStatus
    balance_paise: int
    ledger_balance_paise: int
    open_reservations_paise: int
    counted_credit_event_ids: tuple[str, ...]


async def rebuild_wallet(
    client: RedisCluster,
    scripts: BillingScripts,
    conn: DbConnection,
    tenant_id: UUID,
    *,
    after_snapshot: Callable[[], Awaitable[None]] | None = None,
) -> RebuildResult:
    """Rebuilds one tenant's balance. Returns without loading if another rebuild holds the lock.

    ``after_snapshot`` runs between the ledger snapshot and the Redis write. Tests use it to
    land a top-up in the middle of a rebuild.
    """
    async with conn.transaction(isolation="repeatable_read", readonly=True):
        # The snapshot is taken by this first statement.
        locked = await conn.fetchval(
            "SELECT pg_try_advisory_xact_lock(hashtextextended($1::text, 5))", str(tenant_id)
        )
        if not locked:
            return RebuildResult("ALREADY_RUNNING", 0, 0, 0, ())

        account = await conn.fetchrow(
            "SELECT billing_mode, pulse_cost_paise FROM billing_accounts WHERE tenant_id = $1",
            tenant_id,
        )
        if account is None:
            raise LookupError(f"no billing account for tenant {tenant_id}")

        ledger = await ledger_balance_paise(conn, tenant_id)
        reservations = await open_call_reservations_paise(conn, tenant_id, account["pulse_cost_paise"])
        counted = await undelivered_credit_event_ids(conn, tenant_id)

        balance = ledger - reservations
        if account["billing_mode"] == "PREPAID_WALLET":
            balance = max(balance, 0)

        if after_snapshot is not None:
            await after_snapshot()

        outcome = await load_wallet(
            scripts,
            tenant_id=str(tenant_id),
            balance_paise=balance,
            counted_credit_event_ids=counted,
        )
        await client.sadd(TENANTS_WITH_ACTIVITY_KEY, str(tenant_id))

    return RebuildResult(
        status=outcome.code,
        balance_paise=outcome.balance_paise,
        ledger_balance_paise=ledger,
        open_reservations_paise=reservations,
        counted_credit_event_ids=counted,
    )
