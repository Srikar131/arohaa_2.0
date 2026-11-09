"""Mandatory attack 3 (Doc 13:105): the concurrent wallet race, on the real Redis Cluster.

Written from the specification, not from the authors' tests. Every round uses a new tenant and
fires ``RESERVE_PULSE`` for 25 different calls at the same instant through the product's own
client. Requirements: Doc 13:65 and 13:105, SC-120, FR-01, ADR-005.

A round passes only if exactly the right number of reservations succeed, every other call is
refused for low balance (so it can be routed gracefully), and the balance is exact to the paisa.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections import Counter
from collections.abc import Callable

import pytest
from billing.keyspace import credit_applied_key, lease_key, open_calls_key, wallet_key
from billing.scripts import BillingScripts
from billing.wallet import credit_wallet, settle_call
from part2_support import POSTPAID, PULSE_PAISE, Tracked, reserve
from redis.asyncio.cluster import RedisCluster

pytestmark = [pytest.mark.stack, pytest.mark.asyncio(loop_scope="session")]

CONCURRENT = 25
# Doc 13:105 is the attack as written. The repeat count is ours: enough rounds to find a real race.
ROUNDS_EXACT = 500
ROUNDS_NEARBY = 200


def _new_race(track: Callable[..., Tracked]) -> tuple[str, list[str], Tracked]:
    tenant = str(uuid.uuid4())
    calls = [str(uuid.uuid4()) for _ in range(CONCURRENT)]
    tracked = track(tenant, calls=tuple(calls))
    return tenant, calls, tracked


async def _fire_25(scripts: BillingScripts, tenant: str, calls: list[str], **kwargs: object) -> Counter[str]:
    outcomes = await asyncio.gather(*(reserve(scripts, tenant, call, 1, **kwargs) for call in calls))
    for outcome in outcomes:
        assert outcome.balance_paise >= -kwargs.get("credit_limit", 0), outcome
    return Counter(outcome.code for outcome in outcomes)


@pytest.mark.parametrize(
    ("starting", "expected_ok", "final", "rounds"),
    [
        (300, 1, 0, ROUNDS_EXACT),
        (299, 0, 299, ROUNDS_NEARBY),
        (301, 1, 1, ROUNDS_NEARBY),
        (600, 2, 0, ROUNDS_NEARBY),
    ],
    ids=["300_paise", "299_paise", "301_paise", "600_paise"],
)
async def test_attack_3_exactly_right_number_of_25_reservations(
    cluster: RedisCluster,
    scripts: BillingScripts,
    redis_tracker: Callable[..., Tracked],
    starting: int,
    expected_ok: int,
    final: int,
    rounds: int,
) -> None:
    failures: list[str] = []
    for round_number in range(rounds):
        tenant, calls, _ = _new_race(redis_tracker)
        await cluster.set(wallet_key(tenant), str(starting))
        codes = await _fire_25(scripts, tenant, calls)
        balance = int(await cluster.get(wallet_key(tenant)))
        leased = sum(
            [int(await cluster.hget(lease_key(tenant, call), "reserved_paise") or 0) for call in calls]
        )
        open_calls = await cluster.zcard(open_calls_key(tenant))
        ok = (
            codes["PULSE_RESERVED_OK"] == expected_ok
            and codes["INSUFFICIENT_FUNDS"] == CONCURRENT - expected_ok
            and balance == final
            and leased == expected_ok * PULSE_PAISE
            and open_calls == expected_ok
            and set(codes) <= {"PULSE_RESERVED_OK", "INSUFFICIENT_FUNDS"}
        )
        if not ok:
            failures.append(
                f"round {round_number}: codes={dict(codes)} balance={balance} leased={leased} open={open_calls}"
            )
    print(
        f"\nATTACK 3: {CONCURRENT} simultaneous RESERVE_PULSE, {starting} paise, {rounds} rounds on the real "
        f"Redis Cluster: expected {expected_ok} success per round, final balance {final}; failures: {len(failures)}"
    )
    for failure in failures[:10]:
        print(failure)
    assert failures == []


@pytest.mark.parametrize(
    ("credit_limit", "starting", "expected_ok", "final"),
    [(300, 0, 1, -300), (299, 0, 0, 0), (300, -300, 0, -300)],
    ids=["limit_300_from_0", "limit_299_from_0", "limit_300_from_minus_300"],
)
async def test_attack_3_postpaid_stops_exactly_at_its_credit_limit(
    cluster: RedisCluster,
    scripts: BillingScripts,
    redis_tracker: Callable[..., Tracked],
    credit_limit: int,
    starting: int,
    expected_ok: int,
    final: int,
) -> None:
    for _ in range(50):
        tenant, calls, _ = _new_race(redis_tracker)
        await cluster.set(wallet_key(tenant), str(starting))
        codes = await _fire_25(scripts, tenant, calls, mode=POSTPAID, credit_limit=credit_limit)
        assert codes["PULSE_RESERVED_OK"] == expected_ok
        assert int(await cluster.get(wallet_key(tenant))) == final


async def test_attack_3_duplicate_requests_for_every_call_charge_at_most_once(
    cluster: RedisCluster, scripts: BillingScripts, redis_tracker: Callable[..., Tracked]
) -> None:
    """25 calls, each retried 3 times at once (a timeout retry storm): still exactly one pulse sold."""
    failures: list[str] = []
    rounds = 100
    for round_number in range(rounds):
        tenant, calls, _ = _new_race(redis_tracker)
        await cluster.set(wallet_key(tenant), str(PULSE_PAISE))
        tasks = [reserve(scripts, tenant, call, 1) for call in calls for _ in range(3)]
        random.shuffle(tasks)
        outcomes = await asyncio.gather(*tasks)
        codes = Counter(outcome.code for outcome in outcomes)
        winners = [call for call in calls if await cluster.exists(lease_key(tenant, call))]
        balance = int(await cluster.get(wallet_key(tenant)))
        if not (codes["PULSE_RESERVED_OK"] == 1 and balance == 0 and len(winners) == 1):
            failures.append(f"round {round_number}: {dict(codes)} balance={balance} winners={len(winners)}")
    print(f"\nduplicate storm: 25 calls x 3 retries, {rounds} rounds, failures: {len(failures)}")
    assert failures == []


async def test_attack_3_top_ups_racing_reservations_conserve_every_paisa(
    cluster: RedisCluster, scripts: BillingScripts, redis_tracker: Callable[..., Tracked]
) -> None:
    """Six 300-paise top-ups, each delivered twice, land while 25 calls reserve. Nothing is lost or doubled."""
    failures: list[str] = []
    rounds = 150
    for round_number in range(rounds):
        tenant, calls, tracked = _new_race(redis_tracker)
        events = [str(uuid.uuid4()) for _ in range(6)]
        tracked.credit_events.update(events)
        await cluster.set(wallet_key(tenant), str(PULSE_PAISE))
        tasks = [reserve(scripts, tenant, call, 1) for call in calls]
        for event in events:
            for _ in range(2):
                tasks.append(
                    credit_wallet(scripts, tenant_id=tenant, event_id=event, amount_paise=PULSE_PAISE)
                )
        random.shuffle(tasks)
        outcomes = await asyncio.gather(*tasks)
        applied = sum(1 for outcome in outcomes if outcome.code == "CREDIT_APPLIED")
        reserved = sum(1 for outcome in outcomes if outcome.code == "PULSE_RESERVED_OK")
        refused = sum(1 for outcome in outcomes if outcome.code == "INSUFFICIENT_FUNDS")
        balance = int(await cluster.get(wallet_key(tenant)))
        expected_balance = PULSE_PAISE + PULSE_PAISE * applied - PULSE_PAISE * reserved
        markers = [await cluster.exists(credit_applied_key(tenant, event)) for event in events]
        if not (
            applied == 6
            and reserved + refused == CONCURRENT
            and balance == expected_balance
            and balance >= 0
            and all(markers)
        ):
            failures.append(
                f"round {round_number}: applied={applied} reserved={reserved} refused={refused} "
                f"balance={balance} expected={expected_balance}"
            )
    print(f"\ntop-ups racing reservations: {rounds} rounds, failures: {len(failures)}")
    assert failures == []


async def test_attack_3_mixed_reserve_settle_credit_interleavings_conserve_every_paisa(
    cluster: RedisCluster, scripts: BillingScripts, redis_tracker: Callable[..., Tracked]
) -> None:
    """Random reserve, settle and top-up interleavings. The final balance is the arithmetic, exactly."""
    failures: list[str] = []
    rounds = 120
    for round_number in range(rounds):
        rng = random.Random(round_number + 20251109)  # noqa: S311 - reproducible test data
        tenant = str(uuid.uuid4())
        call_count = 12
        calls = [str(uuid.uuid4()) for _ in range(call_count)]
        tracked = redis_tracker(tenant, calls=tuple(calls))
        start = rng.randrange(0, 40) * 100
        await cluster.set(wallet_key(tenant), str(start))
        credits = {str(uuid.uuid4()): rng.randrange(1, 20) * 100 for _ in range(4)}
        tracked.credit_events.update(credits)

        async def one_call(call: str, tenant: str = tenant, rng: random.Random = rng) -> tuple[int, int, int]:
            reserved = 0
            charged = 0
            refunded = 0
            for pulse in range(1, rng.randrange(2, 6)):
                outcome = await reserve(scripts, tenant, call, pulse)
                if outcome.code != "PULSE_RESERVED_OK":
                    # A live worker that is refused stops reserving (FR-17), so no gapped pulses here.
                    assert outcome.code == "INSUFFICIENT_FUNDS", outcome
                    break
                reserved += 1
            if reserved:
                await asyncio.sleep(0)
                settled = await settle_call(
                    scripts,
                    tenant_id=tenant,
                    call_id=call,
                    event_id=str(uuid.uuid4()),
                    answered_seconds=rng.choice([0, 1, 29, 30, 31, 45, 60, 61, 90, 120, 240]),
                    ended_at="2026-11-09T10:00:00+00:00",
                    settled_by="WORKER",
                )
                assert settled.code == "SETTLED", settled
                charged = settled.charged_paise
                refunded = settled.refund_paise
                assert charged % PULSE_PAISE == 0, settled
                assert refunded % PULSE_PAISE == 0, settled
                assert charged + refunded == reserved * PULSE_PAISE, (settled, reserved)
                replay = await settle_call(
                    scripts,
                    tenant_id=tenant,
                    call_id=call,
                    event_id=str(uuid.uuid4()),
                    answered_seconds=9999,
                    ended_at="2026-11-09T10:00:00+00:00",
                    settled_by="WORKER",
                )
                assert replay.code == "ALREADY_SETTLED", replay
                assert (replay.charged_paise, replay.refund_paise) == (charged, refunded), replay
            return reserved, charged, refunded

        results = await asyncio.gather(
            *(one_call(call) for call in calls),
            *(
                credit_wallet(scripts, tenant_id=tenant, event_id=event, amount_paise=amount)
                for event, amount in credits.items()
            ),
            *(
                credit_wallet(scripts, tenant_id=tenant, event_id=event, amount_paise=amount)
                for event, amount in credits.items()
            ),
        )
        total_charged = sum(result[1] for result in results if isinstance(result, tuple))
        balance = int(await cluster.get(wallet_key(tenant)))
        expected = start + sum(credits.values()) - total_charged
        if balance != expected or balance < 0:
            failures.append(f"round {round_number}: balance={balance} expected={expected} start={start}")
    print(f"\nmixed interleavings: {rounds} rounds, failures: {len(failures)}")
    assert failures == []
