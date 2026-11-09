"""P0-B3 acceptance tests 2, 3 and 5 (race, retry, low balance) and the other reservation rules."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from collections import Counter

import pytest
from billing.keyspace import lease_key, open_calls_key, settlements_key, wallet_key
from billing.scripts import BillingScripts
from billing.wallet import heartbeat, reserve_pulse, settle_call
from billing_support import PULSE_COST, RESERVE_DEFAULTS, set_wallet, wallet_balance
from redis.asyncio.cluster import RedisCluster
from redis.exceptions import ResponseError

from arohha_contracts.generated.billing_v1 import ReserveResult

pytestmark = pytest.mark.stack

ROUNDS = 100


@pytest.mark.parametrize("concurrent_calls", [20, 25])
async def test_concurrent_reservations_on_exactly_one_pulse_of_balance(
    cluster: RedisCluster, billing_scripts: BillingScripts, concurrent_calls: int
) -> None:
    failures: list[str] = []
    for round_number in range(ROUNDS):
        tenant = str(uuid.uuid4())
        await set_wallet(cluster, tenant, PULSE_COST)
        call_ids = [str(uuid.uuid4()) for _ in range(concurrent_calls)]
        outcomes = await asyncio.gather(
            *(
                reserve_pulse(
                    billing_scripts, tenant_id=tenant, call_id=call_id, pulse_number=1, **RESERVE_DEFAULTS
                )
                for call_id in call_ids
            )
        )
        codes = Counter(outcome.code for outcome in outcomes)
        balance = await wallet_balance(cluster, tenant)
        if not (
            codes["PULSE_RESERVED_OK"] == 1
            and codes["INSUFFICIENT_FUNDS"] == concurrent_calls - 1
            and balance == "0"
        ):
            failures.append(f"round {round_number}: {dict(codes)} balance={balance}")
    print(f"\nrace: {concurrent_calls} concurrent reservations, {ROUNDS} rounds, failures: {len(failures)}")
    assert failures == []


async def test_same_pulse_retried_concurrently_charges_once(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 600)
    outcomes = await asyncio.gather(
        *(
            reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
            for _ in range(20)
        )
    )
    codes = Counter(outcome.code for outcome in outcomes)
    print(f"\nsame pulse sent 20 times concurrently: {dict(codes)}")
    assert codes == {"PULSE_RESERVED_OK": 1, "PULSE_ALREADY_RESERVED": 19}
    assert await wallet_balance(cluster, tenant) == "300"
    assert await cluster.hget(lease_key(tenant, call), "reserved_pulses") == "1"


async def test_retry_of_the_same_pulse_charges_once(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 900)

    first = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    second = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    print(f"\nfirst: {first}\nretry: {second}")
    assert first.code == "PULSE_RESERVED_OK"
    assert first.balance_paise == 600
    assert first.reserved_pulses == 1
    assert second.code == "PULSE_ALREADY_RESERVED"
    assert second.balance_paise == 600
    assert second.reserved_pulses == 1
    assert await wallet_balance(cluster, tenant) == "600"
    assert await cluster.hget(lease_key(tenant, call), "reserved_paise") == "300"


async def test_low_balance_mid_call_never_goes_below_zero(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 600)

    seen_balances: list[int] = []
    for pulse in (1, 2):
        outcome = await reserve_pulse(
            billing_scripts, tenant_id=tenant, call_id=call, pulse_number=pulse, **RESERVE_DEFAULTS
        )
        assert outcome.code == "PULSE_RESERVED_OK", outcome
        seen_balances.append(outcome.balance_paise)
    third = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=3, **RESERVE_DEFAULTS
    )
    print(f"\nbalances after pulses 1, 2: {seen_balances}; pulse 3: {third}")
    assert third.code == "INSUFFICIENT_FUNDS"
    assert third.balance_paise == 0
    assert third.reserved_pulses == 2
    assert min(seen_balances) >= 0
    assert await wallet_balance(cluster, tenant) == "0"
    # Refused means no trace: the lease records only the two reservations.
    assert await cluster.hexists(lease_key(tenant, call), "pulse_3") is False
    assert await cluster.hget(lease_key(tenant, call), "reserved_pulses") == "2"


async def test_wallet_not_loaded_is_a_distinct_code_and_changes_nothing(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    print(f"\nmissing wallet: {outcome}")
    assert outcome.code == "WALLET_NOT_LOADED"
    assert outcome.balance_paise == 0
    assert await cluster.exists(lease_key(tenant, call)) == 0
    assert await cluster.exists(wallet_key(tenant)) == 0
    assert await cluster.zcard(open_calls_key(tenant)) == 0


async def test_insufficient_funds_on_first_pulse_leaves_no_lease(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 299)
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS
    )
    assert outcome.code == "INSUFFICIENT_FUNDS"
    assert outcome.balance_paise == 299
    assert await cluster.exists(lease_key(tenant, call)) == 0
    assert await cluster.zcard(open_calls_key(tenant)) == 0
    assert await wallet_balance(cluster, tenant) == "299"


async def test_postpaid_may_go_negative_only_to_its_credit_limit(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 0)
    postpaid = {**RESERVE_DEFAULTS, "billing_mode": "POSTPAID_ENTERPRISE", "credit_limit_paise": 600}
    results = []
    for pulse in (1, 2, 3):
        results.append(
            await reserve_pulse(
                billing_scripts, tenant_id=tenant, call_id=str(uuid.uuid4()), pulse_number=pulse, **postpaid
            )
        )
    print(f"\npostpaid credit limit 600: {results}")
    assert results[0].code == "PULSE_RESERVED_OK"
    assert results[0].balance_paise == -300
    assert results[1].code == "PULSE_RESERVED_OK"
    assert results[1].balance_paise == -600
    assert results[2].code == "INSUFFICIENT_FUNDS"
    assert await wallet_balance(cluster, tenant) == "-600"


async def test_prepaid_ignores_any_credit_limit_argument(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 0)
    outcome = await reserve_pulse(
        billing_scripts,
        tenant_id=tenant,
        call_id=str(uuid.uuid4()),
        pulse_number=1,
        pulse_cost_paise=PULSE_COST,
        billing_mode="PREPAID_WALLET",
        credit_limit_paise=999999,
        worker_address="worker-test-1:9000",
    )
    assert outcome.code == "INSUFFICIENT_FUNDS"


async def test_pulse_cost_is_fixed_by_the_first_reservation(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 2000)
    await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
    changed = {**RESERVE_DEFAULTS, "pulse_cost_paise": 500}
    outcome = await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=2, **changed)
    assert outcome.code == "PULSE_RESERVED_OK"
    assert outcome.balance_paise == 1400
    assert await cluster.hget(lease_key(tenant, call), "reserved_paise") == "600"


@pytest.mark.parametrize("bad_pulse", ["0", "01", "-1", "1.5", "abc", ""])
async def test_non_canonical_pulse_numbers_are_refused(
    cluster: RedisCluster, billing_scripts: BillingScripts, bad_pulse: str
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 900)
    keys = (
        wallet_key(tenant),
        lease_key(tenant, call),
        open_calls_key(tenant),
        f"wallet:{{{tenant}}}:rebuilt",
    )
    args = (call, bad_pulse, PULSE_COST, "PREPAID_WALLET", 0, 3600, "worker-test-1:9000")
    with pytest.raises(ResponseError, match="invalid pulse_number"):
        await billing_scripts.call("reserve_pulse", keys, args)
    assert await wallet_balance(cluster, tenant) == "900"


@pytest.mark.parametrize("bad_cost", ["1.5", "-300", "abc", "0"])
async def test_fractional_or_negative_amounts_are_refused(
    cluster: RedisCluster, billing_scripts: BillingScripts, bad_cost: str
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 900)
    keys = (
        wallet_key(tenant),
        lease_key(tenant, call),
        open_calls_key(tenant),
        f"wallet:{{{tenant}}}:rebuilt",
    )
    args = (call, 1, bad_cost, "PREPAID_WALLET", 0, 3600, "worker-test-1:9000")
    with pytest.raises(ResponseError, match="invalid pulse_cost_paise"):
        await billing_scripts.call("reserve_pulse", keys, args)
    assert await wallet_balance(cluster, tenant) == "900"


async def test_reserve_result_matches_the_billing_contract(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 300)
    outcome = await reserve_pulse(
        billing_scripts, tenant_id=tenant, call_id=str(uuid.uuid4()), pulse_number=1, **RESERVE_DEFAULTS
    )
    ReserveResult.model_validate(
        {
            "code": outcome.code,
            "balance_paise": outcome.balance_paise,
            "reserved_pulses": outcome.reserved_pulses,
        }
    )


async def test_heartbeat_refreshes_the_lease_and_the_open_set(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 600)
    await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
    first_score = await cluster.zscore(open_calls_key(tenant), call)
    await asyncio.sleep(0.02)
    beat = await heartbeat(billing_scripts, tenant_id=tenant, call_id=call, turn_count=4)
    assert beat.code == "HEARTBEAT_OK"
    latest_score = await cluster.zscore(open_calls_key(tenant), call)
    assert first_score is not None
    assert latest_score is not None
    assert latest_score >= first_score
    assert await cluster.hget(lease_key(tenant, call), "turn_count") == "4"
    assert await cluster.ttl(lease_key(tenant, call)) > 3500


async def test_heartbeat_cannot_reopen_a_settled_call(
    cluster: RedisCluster, billing_scripts: BillingScripts
) -> None:
    tenant = str(uuid.uuid4())
    call = str(uuid.uuid4())
    await set_wallet(cluster, tenant, 600)
    await reserve_pulse(billing_scripts, tenant_id=tenant, call_id=call, pulse_number=1, **RESERVE_DEFAULTS)
    await settle_call(
        billing_scripts,
        tenant_id=tenant,
        call_id=call,
        event_id=str(uuid.uuid4()),
        answered_seconds=12,
        ended_at=dt.datetime.now(tz=dt.UTC).isoformat(),
        settled_by="WORKER",
    )
    beat = await heartbeat(billing_scripts, tenant_id=tenant, call_id=call, turn_count=5)
    assert beat.code == "LEASE_SETTLED"
    assert await cluster.zscore(open_calls_key(tenant), call) is None
    assert await cluster.xlen(settlements_key(tenant)) == 1


async def test_heartbeat_with_no_lease_reports_it(billing_scripts: BillingScripts) -> None:
    beat = await heartbeat(
        billing_scripts, tenant_id=str(uuid.uuid4()), call_id=str(uuid.uuid4()), turn_count=1
    )
    assert beat.code == "LEASE_NOT_FOUND"
