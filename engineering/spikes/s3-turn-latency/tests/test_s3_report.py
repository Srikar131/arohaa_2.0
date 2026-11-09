"""Stage tables, warm-up and failure handling, the Mumbai estimate and the assumed telephone legs."""

from __future__ import annotations

import pytest
from s3_config import CARTESIA_HOST, INFERENCE_HOST, SARVAM_HOST
from s3_report import STAGES, render_table, summarize_configuration

CONFIG = {"config_id": "c1", "tts_vendor": "sarvam"}
ROUND_TRIPS = {SARVAM_HOST: 20.0, INFERENCE_HOST: 30.0, CARTESIA_HOST: 90.0}


def stage_row(total: float) -> dict[str, float | None]:
    return {
        "t_vad_ms": 200.0,
        "t_asr_final_ms": 100.0,
        "t_llm_ttft_ms": 200.0,
        "t_header_ms": 250.0,
        "t_first_clause_ms": 300.0,
        "t_verify_ms": 0.4,
        "t_normalize_ms": None,
        "t_tts_ttfb_ms": 120.0,
        "t_total_ms": total,
    }


def record(
    total: float,
    *,
    ok: bool = True,
    warmup: bool = False,
    failed: str | None = None,
    verifier: str = "PASSED",
) -> dict:
    return {
        "ok": ok,
        "warmup": warmup,
        "failed_stage": failed,
        "verifier_outcome": verifier,
        "language_mode": "te-IN",
        "stages_ms": stage_row(total),
        "detector": {"name": "d"},
        "header_compliant": True,
    }


def test_percentiles_are_nearest_rank_over_measured_turns() -> None:
    records = [record(float(total)) for total in range(100, 110)]  # 100 to 109
    summary = summarize_configuration(CONFIG, records, ROUND_TRIPS)
    row = summary["stages_measured_from_this_computer"]["t_total_ms"]
    assert summary["n_measured"] == 10
    assert row["p50_ms"] == 104.0
    assert row["p95_ms"] == 109.0


def test_warmup_and_failed_turns_are_left_out_but_counted() -> None:
    records = [
        record(100.0, warmup=True),
        record(200.0),
        record(300.0),
        record(9999.0, ok=False, failed="asr_final"),
    ]
    summary = summarize_configuration(CONFIG, records, ROUND_TRIPS)
    assert summary["n_attempted"] == 4
    assert summary["n_measured"] == 2
    assert summary["n_warmup_excluded"] == 1
    assert summary["failures_by_stage"] == {"asr_final": 1}
    assert summary["stages_measured_from_this_computer"]["t_total_ms"]["max_ms"] == 300.0


def test_stage_columns_cover_every_named_stage() -> None:
    summary = summarize_configuration(CONFIG, [record(100.0)], ROUND_TRIPS)
    assert set(summary["stages_measured_from_this_computer"]) == set(STAGES)


def test_mumbai_estimate_subtracts_one_round_trip_per_network_stage_and_is_labelled() -> None:
    summary = summarize_configuration(CONFIG, [record(800.0)], ROUND_TRIPS)
    estimate = summary["stages_mumbai_estimate"]
    assert "ESTIMATE" in summary["mumbai_estimate_note"]
    assert estimate["t_vad_ms"]["p50_ms"] == 200.0
    assert estimate["t_asr_final_ms"]["p50_ms"] == 80.0
    assert estimate["t_llm_ttft_ms"]["p50_ms"] == 170.0
    assert estimate["t_first_clause_ms"]["p50_ms"] == 270.0
    assert estimate["t_tts_ttfb_ms"]["p50_ms"] == 100.0
    assert estimate["t_total_ms"]["p50_ms"] == pytest.approx(800.0 - 20.0 - 30.0 - 20.0)


def test_cartesia_runs_subtract_the_cartesia_round_trip() -> None:
    config = {"config_id": "c2", "tts_vendor": "cartesia"}
    summary = summarize_configuration(config, [record(800.0)], ROUND_TRIPS)
    assert summary["stages_mumbai_estimate"]["t_tts_ttfb_ms"]["p50_ms"] == 30.0


def test_estimate_is_floored_at_zero() -> None:
    rows = record(800.0)
    rows["stages_ms"]["t_asr_final_ms"] = 10.0
    summary = summarize_configuration(CONFIG, [rows], ROUND_TRIPS)
    assert summary["stages_mumbai_estimate"]["t_asr_final_ms"]["p50_ms"] == 0.0


def test_estimate_is_blank_without_round_trips() -> None:
    summary = summarize_configuration(CONFIG, [record(800.0)], {})
    assert summary["stages_mumbai_estimate"]["t_total_ms"]["n"] == 0


def test_assumed_legs_are_added_and_labelled() -> None:
    records = [record(float(total)) for total in range(600, 700)]
    summary = summarize_configuration(CONFIG, records, ROUND_TRIPS)
    legs = summary["t_total_with_assumed_legs_ms"]
    assert legs["p50_ms"] == pytest.approx(649.0 + 35 + 35 + 1.8)
    assert legs["p95_ms"] == pytest.approx(694.0 + 55 + 50 + 1.8)
    assert "ASSUMED, NOT MEASURED" in summary["assumed_legs_note"]
    assert summary["holds_with_assumed_legs"] == {"p50": False, "p95": True}


def test_targets_hold_flags() -> None:
    summary = summarize_configuration(CONFIG, [record(100.0)], ROUND_TRIPS)
    assert summary["holds_with_assumed_legs"] == {"p50": True, "p95": True}


def test_no_measured_turns_produce_empty_rows() -> None:
    summary = summarize_configuration(CONFIG, [record(5.0, ok=False, failed="llm")], ROUND_TRIPS)
    assert summary["n_measured"] == 0
    assert summary["stages_measured_from_this_computer"]["t_total_ms"]["p50_ms"] is None
    assert summary["t_total_with_assumed_legs_ms"]["p50_ms"] is None
    assert summary["holds_with_assumed_legs"] == {"p50": False, "p95": False}


def test_the_mumbai_table_adds_the_assumed_legs_to_its_own_estimate() -> None:
    records = [record(1000.0)]
    summaries = [summarize_configuration(CONFIG, records, ROUND_TRIPS)]
    estimated = summaries[0]["stages_mumbai_estimate"]["t_total_ms"]["p50_ms"]
    measured_row = render_table(summaries, "stages_measured_from_this_computer").splitlines()[2]
    mumbai_row = render_table(summaries, "stages_mumbai_estimate").splitlines()[2]
    assert estimated < 1000.0
    assert f"{round(1000.0 + 71.8, 1)}/" in measured_row
    assert f"{round(estimated + 71.8, 1)}/" in mumbai_row


def test_render_table_has_a_row_per_configuration() -> None:
    summaries = [summarize_configuration(CONFIG, [record(100.0), record(120.0)], ROUND_TRIPS)]
    table = render_table(summaries, "stages_measured_from_this_computer")
    assert "c1" in table
    assert "T_total" in table
    assert "n/a" not in table.split("\n")[2].split("|")[3]
