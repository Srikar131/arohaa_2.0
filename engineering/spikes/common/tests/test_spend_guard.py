"""Tests for the Phase 0 spend guard. No network, no real money: every ledger is a temp file."""

from __future__ import annotations

import csv
import threading
from decimal import Decimal
from pathlib import Path

import pytest
import spend_guard as sg
from spend_guard import (
    GEMINI_PRICES,
    LEDGER_COLUMNS,
    PHASE0_TOTAL_LIMIT_INR,
    UNIT_CACHE_STORAGE_TOKEN_HOURS,
    UNIT_CACHED_INPUT_TOKENS,
    UNIT_INPUT_TOKENS,
    UNIT_OUTPUT_TOKENS,
    USD_TO_INR,
    VENDOR_VERTEX,
    LedgerCorrupt,
    PriceBook,
    PriceCard,
    SpendGuard,
    SpendGuardError,
    SpendLimitExceeded,
    UnknownPrice,
    gemini_prompt_token_upper_bound,
    gemini_units_from_usage,
    gemini_worst_case_units,
)

VENDOR = "test-vendor"
MODEL = "test-model"
ONE_RUPEE_PER_UNIT = PriceBook(
    [PriceCard(vendor=VENDOR, model=MODEL, currency="INR", per_unit={"units": Decimal(1)}, source="test")]
)


def make_guard(
    ledger: Path,
    *,
    total: str = "10",
    spike_limit: str = "10",
    spike: str = "S2",
) -> SpendGuard:
    return SpendGuard(
        spike=spike,
        spike_limit_inr=Decimal(spike_limit),
        total_limit_inr=Decimal(total),
        price_book=ONE_RUPEE_PER_UNIT,
        ledger_path=ledger,
    )


def spend(guard: SpendGuard, rupees: int) -> None:
    """A call that costs exactly this many rupees."""
    reservation = guard.reserve(VENDOR, MODEL, {"units": rupees})
    guard.settle(reservation, {"units": rupees})


def rows(ledger: Path) -> list[dict[str, str]]:
    with ledger.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.fixture
def ledger(tmp_path: Path) -> Path:
    return tmp_path / "spend-ledger.csv"


# ---- limits ------------------------------------------------------------------------------------


def test_refuses_a_call_that_would_cross_the_phase0_total(ledger: Path) -> None:
    guard = make_guard(ledger, total="10", spike_limit="10")
    spend(guard, 9)
    with pytest.raises(SpendLimitExceeded, match="would exceed the Rs 10 limit"):
        guard.reserve(VENDOR, MODEL, {"units": 2})
    # The refused call spent nothing and reserved nothing.
    assert guard.totals().phase_total_inr == Decimal(9)
    assert guard.totals().open_reservations == 0
    assert [row["status"] for row in rows(ledger)][-1] == "REFUSED"


def test_allows_a_call_that_lands_exactly_on_the_total_limit(ledger: Path) -> None:
    guard = make_guard(ledger, total="10", spike_limit="10")
    spend(guard, 7)
    spend(guard, 3)
    assert guard.totals().phase_total_inr == Decimal(10)


def test_refuses_a_call_one_tenth_of_a_paisa_over_the_limit(ledger: Path) -> None:
    book = PriceBook(
        [
            PriceCard(
                vendor=VENDOR, model=MODEL, currency="INR", per_unit={"units": Decimal("0.001")}, source="t"
            )
        ]
    )
    guard = SpendGuard(
        spike="S2",
        spike_limit_inr=Decimal("10"),
        total_limit_inr=Decimal("10"),
        price_book=book,
        ledger_path=ledger,
    )
    reservation = guard.reserve(VENDOR, MODEL, {"units": 10_000})  # exactly Rs 10.000
    guard.settle(reservation, {"units": 10_000})
    with pytest.raises(SpendLimitExceeded):
        guard.reserve(VENDOR, MODEL, {"units": 1})  # Rs 0.001 more


def test_refuses_a_call_that_would_cross_the_spike_limit(ledger: Path) -> None:
    guard = make_guard(ledger, total="100", spike_limit="5", spike="S2")
    spend(guard, 5)
    with pytest.raises(SpendLimitExceeded, match="S2 total"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_spike_limit_counts_only_that_spike_but_total_counts_everyone(ledger: Path) -> None:
    other_spike = make_guard(ledger, total="100", spike_limit="100", spike="S3")
    spend(other_spike, 90)
    guard = make_guard(ledger, total="100", spike_limit="20", spike="S2")
    # S2's own limit is untouched by S3's spending, but the shared total is not.
    spend(guard, 9)
    with pytest.raises(SpendLimitExceeded, match="Phase 0 total"):
        guard.reserve(VENDOR, MODEL, {"units": 2})


def test_refusal_stops_the_spike_even_for_calls_that_would_fit(ledger: Path) -> None:
    guard = make_guard(ledger, total="10", spike_limit="10")
    spend(guard, 9)
    with pytest.raises(SpendLimitExceeded):
        guard.reserve(VENDOR, MODEL, {"units": 2})
    with pytest.raises(SpendLimitExceeded, match="already refused"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_total_limit_cannot_be_raised_above_the_phase0_cap(ledger: Path) -> None:
    with pytest.raises(ValueError, match="cannot be set above"):
        make_guard(ledger, total=str(PHASE0_TOTAL_LIMIT_INR + 1))


def test_spike_limit_cannot_exceed_the_total_limit(ledger: Path) -> None:
    with pytest.raises(ValueError, match="cannot be larger"):
        make_guard(ledger, total="10", spike_limit="11")


def test_real_limits_refuse_at_two_thousand_rupees(ledger: Path) -> None:
    """The real Rs 2,000 and Rs 800 limits, at the default configuration."""
    guard = SpendGuard(
        spike="S2", spike_limit_inr=Decimal("800"), price_book=ONE_RUPEE_PER_UNIT, ledger_path=ledger
    )
    assert guard.total_limit_inr == Decimal("2000")
    spend(guard, 800)
    with pytest.raises(SpendLimitExceeded, match="S2 total"):
        guard.reserve(VENDOR, MODEL, {"units": 1})

    # Another spike can still spend up to the Phase 0 total, and no further.
    other = SpendGuard(
        spike="S3", spike_limit_inr=Decimal("2000"), price_book=ONE_RUPEE_PER_UNIT, ledger_path=ledger
    )
    spend(other, 1200)
    with pytest.raises(SpendLimitExceeded, match="Phase 0 total"):
        other.reserve(VENDOR, MODEL, {"units": 1})


# ---- exchange rate and prices -------------------------------------------------------------------


def test_exchange_rate_is_rbi_rate_plus_five_percent() -> None:
    assert Decimal("94.1402") * Decimal("1.05") == USD_TO_INR
    assert Decimal("98.847210") == USD_TO_INR


def test_cost_is_rounded_up_to_six_decimals_so_it_can_only_overstate() -> None:
    card = ONE_RUPEE_PER_UNIT.card(VENDOR, MODEL)
    assert card.cost_inr({"units": Decimal("0.0000001")}) == Decimal("0.000001")


def test_flash_lite_cost_uses_the_listed_non_global_prices() -> None:
    # Expected values: USD list price x 98.84721, rounded up to six decimals.
    card = GEMINI_PRICES.card(VENDOR_VERTEX, "gemini-3.5-flash-lite")
    assert card.cost_inr({UNIT_INPUT_TOKENS: 1_000_000}) == Decimal("32.619580")
    assert card.cost_inr({UNIT_CACHED_INPUT_TOKENS: 1_000_000}) == Decimal("3.261958")
    assert card.cost_inr({UNIT_OUTPUT_TOKENS: 1_000_000}) == Decimal("271.829828")


def test_flash_cost_uses_the_listed_non_global_prices() -> None:
    card = GEMINI_PRICES.card(VENDOR_VERTEX, "gemini-3.5-flash")
    assert card.cost_inr({UNIT_INPUT_TOKENS: 1_000_000}) == Decimal("163.097897")
    assert card.cost_inr({UNIT_CACHED_INPUT_TOKENS: 1_000_000}) == Decimal("16.309790")
    assert card.cost_inr({UNIT_OUTPUT_TOKENS: 1_000_000}) == Decimal("978.587379")


def test_control_model_cost_and_cache_storage_price() -> None:
    card = GEMINI_PRICES.card(VENDOR_VERTEX, "gemini-2.5-flash")
    assert card.cost_inr({UNIT_INPUT_TOKENS: 1_000_000}) == Decimal("29.654163")
    assert card.cost_inr({UNIT_CACHED_INPUT_TOKENS: 1_000_000}) == Decimal("2.965417")
    assert card.cost_inr({UNIT_OUTPUT_TOKENS: 1_000_000}) == Decimal("247.118025")
    # 1,000,000 token-hours of explicit cache storage is $1.00.
    assert card.cost_inr({UNIT_CACHE_STORAGE_TOKEN_HOURS: 1_000_000}) == Decimal("98.847210")


def test_usage_metadata_maps_to_billable_units() -> None:
    # promptTokenCount includes the cached tokens; thinking tokens are billed as output.
    usage = {
        "promptTokenCount": 8_000,
        "cachedContentTokenCount": 6_000,
        "candidatesTokenCount": 120,
        "thoughtsTokenCount": 30,
        "totalTokenCount": 8_150,
        "trafficType": "ON_DEMAND",
    }
    assert gemini_units_from_usage(usage) == {
        UNIT_INPUT_TOKENS: 2_000,
        UNIT_CACHED_INPUT_TOKENS: 6_000,
        UNIT_OUTPUT_TOKENS: 150,
    }


def test_usage_without_a_prompt_count_fails_closed() -> None:
    with pytest.raises(SpendGuardError, match="promptTokenCount"):
        gemini_units_from_usage({"candidatesTokenCount": 10})


def test_cost_of_a_real_looking_turn() -> None:
    """Worked example, checked by hand. Rs is rounded up to six decimals, so it can only overstate."""
    card = GEMINI_PRICES.card(VENDOR_VERTEX, "gemini-3.5-flash-lite")
    units = gemini_units_from_usage(
        {"promptTokenCount": 8_000, "cachedContentTokenCount": 0, "candidatesTokenCount": 150}
    )
    # (8000 x 0.33 + 150 x 2.75) / 1e6 = $0.0030525, and x 98.84721 = Rs 0.301731...
    assert card.cost_inr(units) == Decimal("0.301732")


def test_unknown_model_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    with pytest.raises(UnknownPrice):
        guard.reserve(VENDOR, "other-model", {"units": 1})
    assert not ledger.exists() or len(rows(ledger)) == 0


def test_unknown_unit_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    with pytest.raises(UnknownPrice):
        guard.reserve(VENDOR, MODEL, {"seconds": 1})


def test_negative_quantity_is_rejected() -> None:
    card = ONE_RUPEE_PER_UNIT.card(VENDOR, MODEL)
    with pytest.raises(SpendGuardError):
        card.cost_inr({"units": -1})


def test_seconds_and_characters_price_cards_work() -> None:
    book = PriceBook(
        [
            PriceCard(
                vendor="asr",
                model="m",
                currency="INR",
                per_unit={"audio_seconds": Decimal("0.01")},
                source="t",
            ),
            PriceCard(
                vendor="tts",
                model="m",
                currency="USD",
                per_unit={"characters": Decimal("0.000015")},
                source="t",
            ),
        ]
    )
    assert book.card("asr", "m").cost_inr({"audio_seconds": 120}) == Decimal("1.2")
    assert book.card("tts", "m").cost_inr({"characters": 1000}) == Decimal("1.482709")


def test_token_upper_bound_is_the_utf8_byte_count_plus_overhead() -> None:
    text = "రూట్ కెనాల్"  # Telugu: 3 bytes per character.
    assert gemini_prompt_token_upper_bound(text, overhead_tokens=0) == len(text.encode("utf-8"))
    assert gemini_prompt_token_upper_bound("abc", "def", overhead_tokens=2) == 8


def test_worst_case_units_allow_for_thinking_tokens() -> None:
    assert gemini_worst_case_units(1_000, 256) == {UNIT_INPUT_TOKENS: 1_000, UNIT_OUTPUT_TOKENS: 512}


# ---- the ledger --------------------------------------------------------------------------------


def test_ledger_has_the_columns_the_brief_requires(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    assert set(rows(ledger)[0]) == set(LEDGER_COLUMNS)
    for column in ("time_utc", "vendor", "model", "units", "estimated_inr", "running_total_inr"):
        assert column in LEDGER_COLUMNS


def test_settled_row_records_actual_usage_and_running_total(ledger: Path) -> None:
    guard = make_guard(ledger)
    reservation = guard.reserve(VENDOR, MODEL, {"units": 5})
    actual = guard.settle(reservation, {"units": 2}, note="usage from the response")
    assert actual == Decimal(2)
    reserved_row, settled_row = rows(ledger)
    assert reserved_row["status"] == "RESERVED"
    assert reserved_row["estimated_inr"] == "5.000000"
    assert reserved_row["running_total_inr"] == "5.000000"
    assert settled_row["status"] == "SETTLED"
    assert settled_row["estimated_inr"] == "2.000000"
    assert settled_row["running_total_inr"] == "2.000000"
    assert settled_row["units"] == '{"units":"2"}'
    assert settled_row["note"] == "usage from the response"
    assert guard.totals().phase_total_inr == Decimal(2)


def test_running_total_accumulates_across_rows(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    spend(guard, 2)
    assert rows(ledger)[-1]["running_total_inr"] == "3.000000"


def test_open_reservation_counts_against_the_limit_for_a_new_process(ledger: Path) -> None:
    """A crash mid-call: the reservation is never closed but must still count."""
    first = make_guard(ledger, total="10", spike_limit="10")
    first.reserve(VENDOR, MODEL, {"units": 8})  # Never settled: simulates a crash.

    restarted = make_guard(ledger, total="10", spike_limit="10")
    assert restarted.totals().phase_total_inr == Decimal(8)
    assert restarted.totals().open_reservations == 1
    with pytest.raises(SpendLimitExceeded):
        restarted.reserve(VENDOR, MODEL, {"units": 3})


def test_totals_survive_a_restart(ledger: Path) -> None:
    spend(make_guard(ledger), 4)
    assert make_guard(ledger).totals().phase_total_inr == Decimal(4)


def test_not_billed_releases_the_reservation(ledger: Path) -> None:
    guard = make_guard(ledger)
    reservation = guard.reserve(VENDOR, MODEL, {"units": 7})
    guard.not_billed(reservation, note="HTTP 429")
    assert guard.totals().phase_total_inr == Decimal(0)
    assert rows(ledger)[-1]["status"] == "NOT_BILLED"
    assert rows(ledger)[-1]["estimated_inr"] == "0.000000"


def test_settling_above_the_reservation_is_recorded_truthfully(ledger: Path) -> None:
    guard = make_guard(ledger)
    reservation = guard.reserve(VENDOR, MODEL, {"units": 1})
    guard.settle(reservation, {"units": 4})
    assert guard.totals().phase_total_inr == Decimal(4)
    assert "ACTUAL_EXCEEDED_ESTIMATE" in rows(ledger)[-1]["note"]


def test_a_reservation_cannot_be_settled_twice(ledger: Path) -> None:
    guard = make_guard(ledger)
    reservation = guard.reserve(VENDOR, MODEL, {"units": 1})
    guard.settle(reservation, {"units": 1})
    with pytest.raises(LedgerCorrupt, match="not open"):
        guard.settle(reservation, {"units": 1})


# ---- paid_call context manager ------------------------------------------------------------------


def test_paid_call_settles_with_actual_usage(ledger: Path) -> None:
    guard = make_guard(ledger)
    with guard.paid_call(VENDOR, MODEL, {"units": 5}, note="probe") as call:
        call.actual({"units": 3}, note="done")
    assert guard.totals().phase_total_inr == Decimal(3)
    assert rows(ledger)[-1]["note"] == "done"


def test_paid_call_not_billed(ledger: Path) -> None:
    guard = make_guard(ledger)
    with guard.paid_call(VENDOR, MODEL, {"units": 5}) as call:
        call.not_billed("HTTP 403")
    assert guard.totals().phase_total_inr == Decimal(0)


def test_paid_call_keeps_the_worst_case_when_the_call_raises(ledger: Path) -> None:
    guard = make_guard(ledger)
    with (
        pytest.raises(ConnectionError),
        guard.paid_call(VENDOR, MODEL, {"units": 5}),
    ):
        raise ConnectionError("stream died")
    assert guard.totals().phase_total_inr == Decimal(5)
    assert rows(ledger)[-1]["status"] == "SETTLED_WORST_CASE"


def test_paid_call_keeps_the_worst_case_when_no_usage_is_recorded(ledger: Path) -> None:
    guard = make_guard(ledger)
    with guard.paid_call(VENDOR, MODEL, {"units": 5}):
        pass
    assert guard.totals().phase_total_inr == Decimal(5)
    assert rows(ledger)[-1]["status"] == "SETTLED_WORST_CASE"


def test_paid_call_refuses_before_the_block_runs(ledger: Path) -> None:
    guard = make_guard(ledger, total="10", spike_limit="10")
    spend(guard, 9)
    ran = False
    with pytest.raises(SpendLimitExceeded), guard.paid_call(VENDOR, MODEL, {"units": 5}):
        ran = True
    assert ran is False


def test_outcome_can_only_be_recorded_once(ledger: Path) -> None:
    guard = make_guard(ledger)
    with guard.paid_call(VENDOR, MODEL, {"units": 5}) as call:
        call.actual({"units": 1})
        with pytest.raises(SpendGuardError, match="already has a recorded outcome"):
            call.not_billed("too late")


# ---- fail-closed behaviour --------------------------------------------------------------------


def test_corrupt_amount_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    text = ledger.read_text(encoding="utf-8").replace("1.000000", "banana", 1)
    ledger.write_text(text, encoding="utf-8")
    with pytest.raises(LedgerCorrupt):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_tampered_running_total_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 3)
    lines = ledger.read_text(encoding="utf-8").splitlines()
    lines[-1] = lines[-1].replace(",3.000000,3.000000,", ",3.000000,0.000000,")
    ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")
    with pytest.raises(LedgerCorrupt, match="running total"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_row_with_wrong_column_count_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write("not,enough,columns\n")
    with pytest.raises(LedgerCorrupt, match="columns"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_wrong_header_fails_closed(ledger: Path) -> None:
    ledger.write_text("a,b,c\n1,2,3\n", encoding="utf-8")
    guard = make_guard(ledger)
    with pytest.raises(LedgerCorrupt, match="header"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_empty_ledger_file_fails_closed(ledger: Path) -> None:
    ledger.write_text("", encoding="utf-8")
    guard = make_guard(ledger)
    with pytest.raises(LedgerCorrupt, match="empty"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_settlement_without_a_reservation_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    settled = rows(ledger)[-1]
    with ledger.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow([settled[column] for column in LEDGER_COLUMNS])
    with pytest.raises(LedgerCorrupt, match="without an open reservation"):
        guard.totals()


def test_ledger_deleted_during_a_run_fails_closed(ledger: Path) -> None:
    guard = make_guard(ledger)
    spend(guard, 1)
    ledger.unlink()
    with pytest.raises(LedgerCorrupt, match="disappeared"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_held_lock_refuses_instead_of_racing(ledger: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    guard = make_guard(ledger)
    monkeypatch.setattr(sg, "_LOCK_TIMEOUT_S", 0.05)
    Path(str(ledger) + ".lock").write_text("held", encoding="utf-8")
    with pytest.raises(SpendGuardError, match="could not lock"):
        guard.reserve(VENDOR, MODEL, {"units": 1})


def test_stale_lock_from_a_crashed_process_is_recovered(
    ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    guard = make_guard(ledger)
    monkeypatch.setattr(sg, "_LOCK_STALE_AFTER_S", 0.0)
    Path(str(ledger) + ".lock").write_text("left behind", encoding="utf-8")
    spend(guard, 1)
    assert guard.totals().phase_total_inr == Decimal(1)
    assert not Path(str(ledger) + ".lock").exists()


# ---- concurrency --------------------------------------------------------------------------------


def test_concurrent_reservations_cannot_overspend(ledger: Path) -> None:
    """Six guards race for a Rs 6 budget at Rs 2 each. Separate instances, so only the file lock serializes them."""
    outcomes: list[str] = []
    outcomes_lock = threading.Lock()
    start = threading.Barrier(6)

    def worker() -> None:
        guard = make_guard(ledger, total="6", spike_limit="6")
        start.wait()
        try:
            guard.reserve(VENDOR, MODEL, {"units": 2})
        except SpendLimitExceeded:
            result = "refused"
        else:
            result = "reserved"
        with outcomes_lock:
            outcomes.append(result)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert outcomes.count("reserved") == 3
    assert outcomes.count("refused") == 3
    assert make_guard(ledger, total="6", spike_limit="6").totals().phase_total_inr == Decimal(6)
