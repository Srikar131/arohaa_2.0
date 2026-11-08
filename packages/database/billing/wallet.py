"""Typed calls to the billing Lua scripts (ADR-005). All amounts are whole paise."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from redis.asyncio.cluster import RedisCluster

from billing.keyspace import (
    CREDIT_APPLIED_TTL_SECONDS,
    LEASE_TTL_SECONDS,
    TENANTS_WITH_ACTIVITY_KEY,
    credit_applied_key,
    lease_key,
    open_calls_key,
    settlements_key,
    wallet_key,
    wallet_rebuilt_key,
)
from billing.scripts import BillingScripts

ReserveCode = Literal[
    "PULSE_RESERVED_OK",
    "PULSE_ALREADY_RESERVED",
    "INSUFFICIENT_FUNDS",
    "WALLET_NOT_LOADED",
    "LEASE_SETTLED",
]
SettleCode = Literal["SETTLED", "ALREADY_SETTLED", "LEASE_NOT_FOUND", "LEASE_RECOVERED", "HEARTBEAT_ADVANCED"]
CreditCode = Literal["CREDIT_APPLIED", "CREDIT_ALREADY_APPLIED", "WALLET_NOT_LOADED"]
LoadCode = Literal["LOADED", "ALREADY_LOADED"]
TrueUpCode = Literal["TRUED_UP", "COUNTER_CHANGED", "NOT_REBUILT"]
HeartbeatCode = Literal["HEARTBEAT_OK", "LEASE_SETTLED", "LEASE_NOT_FOUND"]
SettledBy = Literal["WORKER", "RECONCILER"]
BillingMode = Literal["PREPAID_WALLET", "POSTPAID_ENTERPRISE"]


@dataclass(frozen=True, slots=True)
class ReserveOutcome:
    code: ReserveCode
    balance_paise: int
    reserved_pulses: int


@dataclass(frozen=True, slots=True)
class SettleOutcome:
    code: SettleCode
    balance_paise: int
    billed_pulses: int
    charged_paise: int
    refund_paise: int


@dataclass(frozen=True, slots=True)
class CreditOutcome:
    code: CreditCode
    balance_paise: int


@dataclass(frozen=True, slots=True)
class LoadOutcome:
    code: LoadCode
    balance_paise: int


@dataclass(frozen=True, slots=True)
class TrueUpOutcome:
    code: TrueUpCode
    balance_paise: int


@dataclass(frozen=True, slots=True)
class HeartbeatOutcome:
    code: HeartbeatCode
    heartbeat_ms: int


async def register_tenant_activity(client: RedisCluster, tenant_id: str) -> None:
    """Records that a tenant has billing activity, so the settler and reconciler find it.

    A worker calls this at call start, before the first reservation. This key carries no tenant
    hash tag, so it is written separately from the tenant-tagged Lua scripts.
    """
    await client.sadd(TENANTS_WITH_ACTIVITY_KEY, tenant_id)


async def reserve_pulse(
    scripts: BillingScripts,
    *,
    tenant_id: str,
    call_id: str,
    pulse_number: int,
    pulse_cost_paise: int,
    billing_mode: BillingMode,
    credit_limit_paise: int,
    worker_address: str,
) -> ReserveOutcome:
    code, balance, reserved = await scripts.call(
        "reserve_pulse",
        (
            wallet_key(tenant_id),
            lease_key(tenant_id, call_id),
            open_calls_key(tenant_id),
            wallet_rebuilt_key(tenant_id),
        ),
        (
            call_id,
            pulse_number,
            pulse_cost_paise,
            billing_mode,
            credit_limit_paise,
            LEASE_TTL_SECONDS,
            worker_address,
        ),
    )
    return ReserveOutcome(code=code, balance_paise=balance, reserved_pulses=reserved)


async def heartbeat(
    scripts: BillingScripts, *, tenant_id: str, call_id: str, turn_count: int
) -> HeartbeatOutcome:
    code, heartbeat_ms = await scripts.call(
        "heartbeat_lease",
        (lease_key(tenant_id, call_id), open_calls_key(tenant_id)),
        (call_id, LEASE_TTL_SECONDS, turn_count),
    )
    return HeartbeatOutcome(code=code, heartbeat_ms=int(heartbeat_ms))


async def settle_call(
    scripts: BillingScripts,
    *,
    tenant_id: str,
    call_id: str,
    event_id: str,
    answered_seconds: int,
    ended_at: str,
    settled_by: SettledBy,
    expected_heartbeat_ms: str = "",
) -> SettleOutcome:
    code, balance, billed, charged, refund = await scripts.call(
        "settle_call",
        (
            wallet_key(tenant_id),
            lease_key(tenant_id, call_id),
            open_calls_key(tenant_id),
            settlements_key(tenant_id),
            wallet_rebuilt_key(tenant_id),
        ),
        (
            event_id,
            tenant_id,
            call_id,
            answered_seconds,
            ended_at,
            settled_by,
            LEASE_TTL_SECONDS,
            expected_heartbeat_ms,
        ),
    )
    return SettleOutcome(
        code=code,
        balance_paise=balance,
        billed_pulses=billed,
        charged_paise=charged,
        refund_paise=refund,
    )


async def credit_wallet(
    scripts: BillingScripts, *, tenant_id: str, event_id: str, amount_paise: int
) -> CreditOutcome:
    code, balance = await scripts.call(
        "credit_wallet",
        (
            wallet_key(tenant_id),
            credit_applied_key(tenant_id, event_id),
            wallet_rebuilt_key(tenant_id),
        ),
        (amount_paise, CREDIT_APPLIED_TTL_SECONDS),
    )
    return CreditOutcome(code=code, balance_paise=balance)


async def load_wallet(
    scripts: BillingScripts,
    *,
    tenant_id: str,
    balance_paise: int,
    counted_credit_event_ids: tuple[str, ...],
) -> LoadOutcome:
    keys = [wallet_key(tenant_id), wallet_rebuilt_key(tenant_id)]
    keys.extend(credit_applied_key(tenant_id, event_id) for event_id in counted_credit_event_ids)
    code, balance = await scripts.call("load_wallet", keys, (balance_paise, CREDIT_APPLIED_TTL_SECONDS))
    return LoadOutcome(code=code, balance_paise=balance)


async def true_up_wallet(
    scripts: BillingScripts,
    *,
    tenant_id: str,
    expected_counter: str,
    ledger_balance_paise: int,
    counted_credit_event_ids: tuple[str, ...],
) -> TrueUpOutcome:
    keys = [wallet_key(tenant_id), wallet_rebuilt_key(tenant_id)]
    keys.extend(credit_applied_key(tenant_id, event_id) for event_id in counted_credit_event_ids)
    code, balance = await scripts.call(
        "true_up_wallet", keys, (expected_counter, ledger_balance_paise, CREDIT_APPLIED_TTL_SECONDS)
    )
    return TrueUpOutcome(code=code, balance_paise=balance)


async def ack_settlement(scripts: BillingScripts, *, tenant_id: str, group: str, entry_id: str) -> int:
    acknowledged: int = await scripts.call("ack_settlement", (settlements_key(tenant_id),), (group, entry_id))
    return acknowledged
