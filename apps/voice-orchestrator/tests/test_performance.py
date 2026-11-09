"""Acceptance test 8: P50 and P95 of verify() on typical clauses.

Doc 03 targets under 0.5 ms. The numbers are measured here and written to the
pytest output; the test does not change the target. It fails only if verify()
is so slow it cannot be in the right order of magnitude (10x the target at P95),
so a real miss is visible in the report rather than hidden by a tuned threshold.

Single-process, standard ``time.perf_counter_ns``. The header parse cache is
cleared before every run so each sample includes header validation, which is
the conservative case (a new turn carries a new header).

A fixed pure-Python reference loop is timed between batches, outside the
measured section, and printed with the result. On a shared development machine
the wall-clock numbers move with the load, and the reference loop shows how much
the machine itself slowed down during that run.
"""

from __future__ import annotations

import statistics
import time

import pytest
from pipeline.zero_guess_verifier import CompiledMaps, SessionFacts, _parse_header, verify

from tests.fixture_data import context, header

RUNS = 100_000
REFERENCE_EVERY = 10_000
REFERENCE_ITERATIONS = 300_000

_PRICE_CLAIMS = [{"item_id": "SRV_001", "quoted_inr": [500, 300]}]
_RCT_CLAIMS = [{"item_id": "SRV_002", "quoted_inr": [4500, 6500]}]

TYPICAL = [
    (
        header(item_price_claims=_PRICE_CLAIMS, policy_claims={"parking_available": True}),
        "నమస్కారం సార్, కన్సల్టేషన్ ఫీజు ఐదు వందల రూపాయలు మాత్రమే, ఎక్స్-రే అవసరమైతే మూడు వందల రూపాయలు అదనం. పార్కింగ్ కూడా ఉంది.",
        "కన్సల్టేషన్ ఫీజు ఎంత?",
    ),
    (
        header(item_price_claims=_RCT_CLAIMS),
        "రూట్ కెనాల్ నాలుగు వేల ఐదు వందల నుండి ఆరు వేల ఐదు వందల రూపాయల వరకు ఉంటుంది సార్.",
        "రూట్ కెనాల్ ధర ఎంత?",
    ),
    (
        header(item_price_claims=_PRICE_CLAIMS),
        "Sir, general consultation fee ₹500 matrame, X-ray kavalante ₹300 extra untundi.",
        "Consultation fee entha sir?",
    ),
    (
        header(duration_claims=[{"item_id": "SRV_001", "quoted_mins": 20}]),
        "Consultation ki twenty minutes padutundi sir.",
        "Consultation ki entha time padutundi?",
    ),
    (
        header(hours_claims=[{"day": "today", "open": "09:30", "close": "13:30"}]),
        "ఈ రోజు ఉదయం తొమ్మిదిన్నర నుండి మధ్యాహ్నం ఒకటిన్నర వరకు తెరిచి ఉంటుంది సార్.",
        "ఈ రోజు క్లినిక్ టైమింగ్స్ ఏంటి?",
    ),
    (
        header(hours_claims=[{"day": "today", "state": "OPEN"}]),
        "Haan sir, clinic abhi khula hai, aap aa sakte hain.",
        "Clinic abhi khula hai kya?",
    ),
    (
        header(fact_claims=["FACT.callback_sla_minutes"]),
        "Sir main owner ko bata deti hoon, aapko tees minute mein call back aayega.",
        "Owner se baat karni hai.",
    ),
    (
        header(status="ESCALATE", fact_claims=["FACT.callback_sla_minutes"]),
        "ఇన్సూరెన్స్ గురించి ఓనర్ ని అడిగి 30 నిమిషాల్లో కాల్ బ్యాక్ చేస్తాము.",
        "ఇన్సూరెన్స్ తీసుకుంటారా?",
    ),
    (
        header(fact_claims=["FACT.address"]),
        "Mana clinic Plot 14, Road No 2, Banjara Hills, Hyderabad lo undi sir.",
        "Mee address cheppandi.",
    ),
    (
        header(),
        "Namaste, Sri Sai Clinic ki AI assistant Meera baat kar rahi hoon, main aapki kya madad kar sakti hoon?",
        "",
    ),
    (header(), "Okka nimisham sir, doctor garu available unnaro ledo check chestanu.", "Doctor unnara?"),
    (
        header(policy_claims={"home_visit_available": False}),
        "Sorry sir, home visit ledu, clinic ki rawali.",
        "Home visit undha?",
    ),
]


def _percentile(sorted_values: list[int], fraction: float) -> int:
    index = min(len(sorted_values) - 1, round(fraction * (len(sorted_values) - 1)))
    return sorted_values[index]


def _reference_loop_ms() -> float:
    """Time a fixed pure-Python loop. Lower is faster; it depends only on machine load."""
    started = time.perf_counter_ns()
    total = 0
    for value in range(REFERENCE_ITERATIONS):
        total += value
    return (time.perf_counter_ns() - started) / 1_000_000


@pytest.mark.performance
def test_verify_latency_on_typical_clauses(
    maps: CompiledMaps, session: SessionFacts, capsys: pytest.CaptureFixture[str]
) -> None:
    durations: list[int] = []
    append = durations.append
    n_cases = len(TYPICAL)
    perf = time.perf_counter_ns
    blocked = 0
    reference_ms: list[float] = []
    for i in range(RUNS):
        if i % REFERENCE_EVERY == 0:
            reference_ms.append(_reference_loop_ms())
        line, clause, caller_turn = TYPICAL[i % n_cases]
        ctx = context(caller_last_turn=caller_turn)
        _parse_header.cache_clear()
        started = perf()
        result = verify(line, clause, maps, session, ctx)
        append(perf() - started)
        if not result.passed:
            blocked += 1

    reference_ms.append(_reference_loop_ms())
    durations.sort()
    p50 = _percentile(durations, 0.50)
    p95 = _percentile(durations, 0.95)
    p99 = _percentile(durations, 0.99)
    mean = statistics.fmean(durations)
    with capsys.disabled():
        print(
            f"\nverify() latency over {RUNS} runs on {n_cases} typical clauses "
            f"(header re-validated each run; blocked={blocked}):\n"
            f"  P50 = {p50 / 1000:.1f} us  P95 = {p95 / 1000:.1f} us  "
            f"P99 = {p99 / 1000:.1f} us  mean = {mean / 1000:.1f} us  max = {durations[-1] / 1000:.1f} us\n"
            f"  Doc 03 target: < 500 us\n"
            f"  machine reference loop ({len(reference_ms)} samples, lower is faster): "
            f"min = {min(reference_ms):.1f} ms  median = {statistics.median(reference_ms):.1f} ms  "
            f"max = {max(reference_ms):.1f} ms\n"
        )
    assert blocked == 0, "the typical clauses should all pass"
    # Order-of-magnitude guard only; the target is reported, not asserted away.
    assert p95 < 5_000_000
