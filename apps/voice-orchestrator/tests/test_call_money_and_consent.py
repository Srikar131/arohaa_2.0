"""The pulse schedule and settlement of one call, and the key that wraps a caller's consent key.

Redis and PostgreSQL are replaced by small recorders here; the real path is checked by a call on
the Mumbai server.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import uuid
from typing import Any

import call_billing
import pytest
from call_billing import BillingUnavailableError, CallMeter
from consent_keys import ServerKeyring

from arohha_contracts.providers import KmsInvalidCiphertextError


class _Pool:
    def __init__(self, account: dict[str, Any] | None) -> None:
        self.account = account
        self.statements: list[tuple[Any, ...]] = []

    @contextlib.asynccontextmanager
    async def acquire(self) -> Any:
        yield self

    async def fetch(self, *_: Any) -> list[dict[str, Any]]:
        return []

    async def fetchrow(self, *_: Any) -> dict[str, Any] | None:
        return self.account

    async def execute(self, *arguments: Any) -> None:
        self.statements.append(arguments)


class _Billing:
    worker_address = "test:1"

    def __init__(self, pool: _Pool) -> None:
        self.pool = pool

    async def connect(self) -> tuple[Any, Any, Any]:
        return object(), object(), self.pool


@pytest.fixture
def money(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Stand-ins for the Redis scripts. ``balance`` is how many pulses the wallet can cover."""
    state: dict[str, Any] = {"balance": 10, "reserved": [], "settled": None, "now": 1000.0}

    async def register(*_: Any) -> None:
        return None

    async def reserve(_scripts: Any, **arguments: Any) -> Any:
        if len(state["reserved"]) >= state["balance"]:
            return call_billing_outcome("INSUFFICIENT_FUNDS", len(state["reserved"]))
        state["reserved"].append(arguments["pulse_number"])
        assert arguments["pulse_cost_paise"] == 300
        return call_billing_outcome("PULSE_RESERVED_OK", len(state["reserved"]))

    async def settle(_scripts: Any, **arguments: Any) -> Any:
        state["settled"] = arguments
        return type("Settled", (), {"code": "SETTLED", "billed_pulses": 1, "charged_paise": 300})()

    def call_billing_outcome(code: str, pulses: int) -> Any:
        return type("Outcome", (), {"code": code, "balance_paise": 0, "reserved_pulses": pulses})()

    monkeypatch.setattr(call_billing, "register_tenant_activity", register)
    monkeypatch.setattr(call_billing, "reserve_pulse", reserve)
    monkeypatch.setattr(call_billing, "settle_call", settle)
    monkeypatch.setattr(call_billing.time, "monotonic", lambda: state["now"])
    return state


def _meter(account: dict[str, Any] | None) -> tuple[CallMeter, _Pool]:
    pool = _Pool(account)
    return CallMeter(_Billing(pool), uuid.uuid4(), uuid.uuid4()), pool  # type: ignore[arg-type]


PREPAID = {"billing_mode": "PREPAID_WALLET", "pulse_cost_paise": 300, "credit_limit_paise": 0}


def test_pulses_fall_due_five_seconds_before_each_boundary() -> None:
    meter, _ = _meter(PREPAID)
    assert [meter._due_pulses(second) for second in (0, 24.9, 25, 54.9, 55, 85)] == [1, 1, 2, 2, 3, 4]


async def test_a_call_reserves_one_pulse_then_settles_its_seconds(money: dict[str, Any]) -> None:
    meter, _ = _meter(PREPAID)
    assert await meter.start() is True
    money["now"] += 12.2
    await meter.finish(dt.datetime(2026, 11, 22, 16, 0, tzinfo=dt.UTC))
    assert money["reserved"] == [1]
    assert money["settled"]["answered_seconds"] == 13
    assert money["settled"]["settled_by"] == "WORKER"
    assert money["settled"]["ended_at"] == "2026-11-22T16:00:00+00:00"


async def test_an_empty_wallet_refuses_the_call_and_records_why(money: dict[str, Any]) -> None:
    money["balance"] = 0
    meter, pool = _meter(PREPAID)
    assert await meter.start() is False
    await meter.finish(dt.datetime.now(dt.UTC))
    assert money["settled"] is None
    statement = pool.statements[-1]
    assert "REJECTED_INSUFFICIENT_FUNDS" in statement[0]
    assert statement[3] is True


async def test_a_business_without_an_account_is_not_metered_for_free(money: dict[str, Any]) -> None:
    meter, _ = _meter(None)
    with pytest.raises(BillingUnavailableError):
        await meter.start()


async def test_a_wrapped_key_opens_only_for_the_caller_it_was_made_for() -> None:
    keyring = ServerKeyring.from_hex("11" * 32)
    context = {"tenant_id": "t", "data_principal_key_id": "p"}
    key = await keyring.generate_data_key(keyring.key_id, encryption_context=context)
    assert await keyring.decrypt(key.ciphertext_blob, encryption_context=context) == key.plaintext
    with pytest.raises(KmsInvalidCiphertextError):
        await keyring.decrypt(
            key.ciphertext_blob, encryption_context={**context, "data_principal_key_id": "q"}
        )
    with pytest.raises(KmsInvalidCiphertextError):
        await ServerKeyring.from_hex("22" * 32).decrypt(key.ciphertext_blob, encryption_context=context)
