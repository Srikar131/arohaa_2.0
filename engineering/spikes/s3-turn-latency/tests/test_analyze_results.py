"""The final S3 tables: which turns count, the assumed legs, the verifier counts and the derived estimates."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from analyze_results import (
    Configuration,
    after_turn_ms,
    assumed_legs_ms,
    clause_generation_ms,
    detector_paths_table,
    fallback_share_table,
    first_stop_before_voice_end,
    generation_table,
    health_table,
    holds,
    is_fallback,
    load_run,
    measured_records,
    option_estimates,
    render,
    separated_table,
    speculative_saving_ms,
    stage_table,
    total_with_legs,
    turn_detection_tables,
    turn_end_table,
    vad_only_tables,
    verifier_table,
)
from s3_report import STAGES


def stages(**values: float) -> dict[str, float | None]:
    row: dict[str, float | None] = dict.fromkeys(STAGES)
    row.update(values)
    return row


def record(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "ok": True,
        "warmup": False,
        "language_mode": "en-IN",
        "failed_stage": None,
        "verifier_outcome": "PASSED",
        "spoken_source": "llm_clause",
        "header_within_512_bytes": True,
        "smart_turn_fallback_timeout": False,
        "smart_turn_inference_ms": 50.0,
        "llm_prompt_tokens": 8000,
        "llm_cached_tokens": 4000,
        "llm_new_connection_ms": None,
        "stages_ms": stages(
            t_vad_ms=300.0,
            t_asr_final_ms=50.0,
            t_llm_ttft_ms=400.0,
            t_header_ms=500.0,
            t_first_clause_ms=620.0,
            t_verify_ms=1.0,
            t_tts_ttfb_ms=200.0,
            t_total_ms=1200.0,
        ),
        "timeline_ms": {
            "vad_stopped": 250.0,
            "turn_complete": 300.0,
            "llm_started": 350.0,
            "tts_first_audio": 1200.0,
        },
    }
    base.update(overrides)
    return base


def stage_summary(p50: float | None, p95: float | None) -> dict[str, Any]:
    return {"n": 0 if p50 is None else 10, "p50_ms": p50, "p95_ms": p95}


def summary(total_p50: float | None = 1000.0, total_p95: float | None = 2000.0) -> dict[str, Any]:
    table = {stage: stage_summary(10.0, 20.0) for stage in STAGES}
    table["t_total_ms"] = stage_summary(total_p50, total_p95)
    return {
        "config": {
            "config_id": "cfg",
            "llm_model": "gemini-3.5-flash-lite",
            "asr_model": "saaras:v3-realtime",
            "tts_vendor": "sarvam",
            "header_style": "full",
        },
        "n_measured": 10,
        "stages_measured_from_this_computer": table,
        "stages_mumbai_estimate": table,
    }


def configuration(records: list[dict[str, Any]], **summary_overrides: Any) -> Configuration:
    return Configuration("run", {**summary(), **summary_overrides}, records)


def test_warm_up_and_failed_turns_do_not_count() -> None:
    records = [record(), record(warmup=True), record(ok=False, failed_stage="llm")]
    assert measured_records(records) == [records[0]]


def test_the_assumed_legs_are_doc_02_budgets_plus_the_normalizer() -> None:
    assert assumed_legs_ms("p50") == pytest.approx(35.0 + 35.0 + 1.8)
    assert assumed_legs_ms("p95") == pytest.approx(55.0 + 50.0 + 1.8)


def test_total_with_legs_adds_the_matching_percentile() -> None:
    table = {"t_total_ms": stage_summary(500.0, 800.0)}
    assert total_with_legs(table) == (pytest.approx(571.8), pytest.approx(906.8))


def test_total_with_legs_is_none_without_data() -> None:
    assert total_with_legs({"t_total_ms": stage_summary(None, None)}) == (None, None)


@pytest.mark.parametrize(
    ("with_legs", "expected"),
    [
        ((655.0, 920.0), "P50 yes, P95 yes"),
        ((655.1, 920.0), "P50 no, P95 yes"),
        ((600.0, 921.0), "P50 yes, P95 no"),
        ((None, None), "n/a"),
    ],
)
def test_holds_uses_the_unchanged_targets(
    with_legs: tuple[float | None, float | None], expected: str
) -> None:
    assert holds(with_legs) == expected


def test_stage_table_has_every_stage_and_the_verdict() -> None:
    table = stage_table([configuration([record()])], "stages_measured_from_this_computer")
    assert "flash-lite, v3-realtime, sarvam, header full" in table
    assert "1071.8/2106.8" in table
    assert "P50 no, P95 no" in table


def test_the_mumbai_table_uses_its_own_totals() -> None:
    measured = summary()
    measured["stages_mumbai_estimate"] = {
        **measured["stages_measured_from_this_computer"],
        "t_total_ms": stage_summary(500.0, 800.0),
    }
    table = stage_table([Configuration("run", measured, [record()])], "stages_mumbai_estimate")
    assert "571.8/906.8" in table
    assert "P50 yes, P95 yes" in table


def test_verifier_table_counts_blocks_and_safe_script() -> None:
    records = [
        record(),
        record(verifier_outcome="ESCALATED"),
        record(
            verifier_outcome="BLOCKED_HEADER_INVALID",
            spoken_source="safe_escalation_script",
            header_within_512_bytes=False,
        ),
        record(verifier_outcome="BLOCKED_PRICE", spoken_source="safe_escalation_script"),
        record(warmup=True, verifier_outcome="BLOCKED_PRICE"),
    ]
    table = verifier_table([configuration(records)])
    row = table.splitlines()[-1]
    assert "| 4 | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 50.0% | 2 | 1 |" in row


def test_a_turn_ended_by_the_silence_timeout_is_a_fallback() -> None:
    assert is_fallback(record(smart_turn_fallback_timeout=True))
    assert not is_fallback(record())


def test_turn_end_table_splits_the_two_paths() -> None:
    records = [
        record(),
        record(smart_turn_fallback_timeout=True, stages_ms=stages(t_vad_ms=3200.0, t_total_ms=4400.0)),
    ]
    table = turn_end_table([configuration(records)])
    assert "Smart Turn said complete | 1 | 300.0/300.0 | 1200.0/1200.0" in table
    assert "silence fallback | 1 | 3200.0/3200.0 | 4400.0/4400.0" in table


def test_after_turn_is_turn_complete_to_first_audio() -> None:
    assert after_turn_ms(record()) == pytest.approx(900.0)


def test_after_turn_is_none_without_the_timeline() -> None:
    assert after_turn_ms(record(timeline_ms={"turn_complete": 300.0})) is None


def fallback_turn(language: str = "te-IN", first_stop: float = 260.0) -> dict[str, Any]:
    return record(
        language_mode=language,
        smart_turn_fallback_timeout=True,
        stages_ms=stages(t_vad_ms=3250.0, t_total_ms=4300.0),
        timeline_ms={"vad_stopped": first_stop, "turn_complete": 3250.0, "tts_first_audio": 4300.0},
    )


def test_separated_table_splits_detection_from_the_rest_and_keeps_every_turn() -> None:
    table = separated_table([configuration([record(), fallback_turn()])])
    lines = table.splitlines()
    assert "| all | 2 |" in lines[2]
    assert "300.0/3250.0" in lines[2]
    assert "900.0/1050.0" in lines[2]
    assert "| 900.0 | 1050.0 |" in lines[2]
    assert "| Smart Turn said complete | 1 | 300.0/300.0 | 900.0/900.0 |" in lines[3]
    assert "| silence fallback | 1 | 3250.0/3250.0 | 1050.0/1050.0 |" in lines[4]


def test_a_stop_before_the_voice_end_is_inside_the_sentence() -> None:
    assert first_stop_before_voice_end(record(timeline_ms={"vad_stopped": -400.0}))
    assert first_stop_before_voice_end(record(timeline_ms={"vad_stopped": 100.0}))
    assert not first_stop_before_voice_end(record(timeline_ms={"vad_stopped": 260.0}))


def test_the_first_stop_wins_when_the_runner_recorded_more_than_one() -> None:
    timeline = {"vad_stopped": 260.0, "first_vad_stopped": -900.0}
    assert first_stop_before_voice_end(record(timeline_ms=timeline))


def test_a_turn_without_a_stop_is_not_counted_as_inside_the_sentence() -> None:
    assert not first_stop_before_voice_end(record(timeline_ms={}))


def test_detector_paths_counts_each_combination() -> None:
    records = [
        record(),
        fallback_turn(),
        record(timeline_ms={"vad_stopped": -500.0, "turn_complete": -450.0, "tts_first_audio": 900.0}),
        fallback_turn(first_stop=-800.0),
    ]
    row = detector_paths_table([configuration(records)]).splitlines()[-1]
    assert "| 4 | 1 | 1 | 1 | 1 |" in row


def test_fallback_share_is_per_language_with_a_total_row() -> None:
    records = [
        fallback_turn("te-IN"),
        fallback_turn("te-IN", first_stop=-800.0),
        record(language_mode="te-IN"),
        record(language_mode="hi-IN"),
    ]
    table = fallback_share_table([configuration(records)])
    assert "| hi-IN | 1 | 0 | 0.0% | 0 | 0 |" in table
    assert "| te-IN | 3 | 2 | 66.7% | 1 | 1 |" in table
    assert "| all languages | 4 | 2 | 50.0% | 1 | 1 |" in table


def test_generation_table_measures_after_the_first_token() -> None:
    row = generation_table([configuration([record()])]).splitlines()[-1]
    assert "| 1 | 100.0/100.0 | 120.0/120.0 |" in row


def test_health_table_counts_429_turns_including_failed_ones() -> None:
    records = [
        record(llm_status_code=200),
        record(ok=False, failed_stage="llm", llm_status_code=429),
    ]
    row = health_table([configuration(records)]).splitlines()[-1]
    assert "{'llm': 1}" in row
    assert "| 2 | 1 |" in row
    assert "| 1 | 0 | 0 |" in row


def test_health_table_adds_up_asr_rate_limit_retries() -> None:
    records = [record(asr_open_rate_limit_retries=2), record(asr_open_rate_limit_retries=1), record()]
    row = health_table([configuration(records)]).splitlines()[-1]
    assert "none | 0 | 3 |" in row


def test_speculative_saving_is_vad_stop_to_llm_start() -> None:
    assert speculative_saving_ms(record()) == pytest.approx(100.0)


def test_clause_generation_is_never_negative() -> None:
    assert clause_generation_ms(record()) == pytest.approx(120.0)
    same_chunk = record(stages_ms=stages(t_header_ms=500.0, t_first_clause_ms=500.0))
    assert clause_generation_ms(same_chunk) == 0.0


def test_option_estimates_come_from_the_turns_own_numbers() -> None:
    estimates = option_estimates(record())
    assert estimates is not None
    assert estimates["speculative_llm_start"] == pytest.approx(1100.0)
    assert estimates["gated_streaming_tts"] == pytest.approx(1080.0)
    assert estimates["verified_short_opener"] == pytest.approx(880.0)
    assert estimates["speculative_and_opener"] == pytest.approx(780.0)
    assert estimates["filler_audio_starts"] == pytest.approx(300.0)


def test_option_estimates_skip_a_turn_with_missing_timing() -> None:
    assert option_estimates(record(timeline_ms={})) is None


def test_render_labels_estimates_as_estimates() -> None:
    text = render([configuration([record()])])
    assert "ESTIMATE, not a measurement" in text
    assert "ESTIMATED from the measured turns, not measured" in text


def test_turn_detection_tables_show_accuracy_and_timing() -> None:
    payload = {
        "summary": {
            "0.2": {
                "by_language": {
                    "te-IN": {
                        "n": 20,
                        "accuracy": 0.55,
                        "complete_recognised": 3,
                        "complete_total": 10,
                        "incomplete_held": 8,
                        "incomplete_total": 10,
                        "vad_missed": 0,
                        "fallback_timeouts": 2,
                        "early_cut": 1,
                        "false_endpoints": 2,
                    }
                },
                "t_vad_ms_finished_turns": {"n": 3, "p50_ms": 400.0, "p95_ms": 450.0},
                "smart_turn_inference_ms": {"n": 20, "p50_ms": 70.0, "p95_ms": 200.0},
            }
        }
    }
    text = turn_detection_tables(payload)
    assert "| 0.2 | te-IN | 20 | 55.0% | 3/10 | 8/10 | 0 | 2 | 1 | 2 |" in text
    assert "| 0.2 | 3 | 400.0/450.0 | 20 | 70.0/200.0 |" in text


def test_vad_only_tables_report_both_rates_per_language() -> None:
    payload = {
        "vad_only_summary": {
            "0.3": {
                "by_language": {
                    "te-IN": {
                        "finished_total": 10,
                        "early_cut": 3,
                        "unfinished_total": 10,
                        "false_endpoints": 10,
                        "vad_missed": 0,
                        "t_vad_ms_finished_not_cut": {"n": 7, "p50_ms": 350.0, "p95_ms": 420.0},
                    },
                    "en-IN": {
                        "finished_total": 0,
                        "early_cut": 0,
                        "unfinished_total": 0,
                        "false_endpoints": 0,
                        "vad_missed": 2,
                        "t_vad_ms_finished_not_cut": {"n": 0, "p50_ms": None, "p95_ms": None},
                    },
                }
            }
        }
    }
    text = vad_only_tables(payload)
    assert "| 0.3 | te-IN | 10 | 3 | 30.0% | 10 | 10 | 100.0% | 0 | 350.0/420.0 |" in text
    assert "| 0.3 | en-IN | 0 | 0 | n/a | 0 | 0 | n/a | 2 | n/a |" in text


def test_load_run_pairs_each_summary_with_its_turn_file(tmp_path: Path) -> None:
    (tmp_path / "summary-r1.json").write_text(json.dumps({"configurations": [summary()]}), encoding="utf-8")
    (tmp_path / "turns-r1-cfg.jsonl").write_text(json.dumps(record()) + "\n\n", encoding="utf-8")
    loaded = load_run(tmp_path, "r1")
    assert len(loaded) == 1
    assert loaded[0].run_id == "r1"
    assert len(loaded[0].records) == 1
