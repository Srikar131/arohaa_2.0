"""Stage percentiles and tables for the S3 acceptance tests.

Percentiles are nearest-rank, so every number shown is a real measurement. Warm-up turns are recorded but
excluded. P50 and P95 of the end-to-end time are computed from the per-turn totals (SC-058), never by adding
stage percentiles. Telephone legs and the normalizer are not measured: the "with assumed legs" line adds Doc
02's budgets and Doc 11's figure and is labelled as such. The Mumbai estimate subtracts one measured round
trip per network hop from each turn.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import connect_time
from s2_stats import summarize_ms
from s3_config import (
    ASSUMED_TELCO_IN_MS,
    ASSUMED_TELCO_OUT_MS,
    CARTESIA_HOST,
    INFERENCE_HOST,
    SARVAM_HOST,
    TARGET_P50_MS,
    TARGET_P95_MS,
    UNMEASURED_NORMALIZE_BUDGET_MS,
)
from s3_pricing import VENDOR_SARVAM

STAGES: Final = (
    "t_vad_ms",
    "t_asr_final_ms",
    "t_llm_ttft_ms",
    "t_header_ms",
    "t_first_clause_ms",
    "t_verify_ms",
    "t_tts_ttfb_ms",
    "t_total_ms",
)
_NETWORK_STAGES: Final = (
    "t_asr_final_ms",
    "t_llm_ttft_ms",
    "t_header_ms",
    "t_first_clause_ms",
    "t_tts_ttfb_ms",
)


def _measured_records(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record["ok"] and not record["warmup"]]


def median_round_trip_ms(samples: Sequence[connect_time.ConnectSample]) -> float | None:
    """One network round trip to a host: the median TCP connect time of the samples that succeeded."""
    summary = connect_time.summarize_samples(list(samples))["tcp_connect_one_round_trip"]
    median = summary["p50_ms"]
    return float(median) if median is not None else None


def _round_trips_for(
    config: dict[str, Any], round_trips: Mapping[str, float | None]
) -> dict[str, float | None]:
    tts_host = SARVAM_HOST if config["tts_vendor"] == VENDOR_SARVAM else CARTESIA_HOST
    return {
        "asr": round_trips.get(SARVAM_HOST),
        "llm": round_trips.get(INFERENCE_HOST),
        "tts": round_trips.get(tts_host),
    }


def _mumbai_estimate_ms(stages: dict[str, Any], rtt: dict[str, float | None]) -> dict[str, float | None]:
    """Each network stage with its one round trip removed, floored at zero. An estimate, not a measurement."""
    if any(value is None for value in rtt.values()):
        return dict.fromkeys(STAGES)
    assert rtt["asr"] is not None
    assert rtt["llm"] is not None
    assert rtt["tts"] is not None

    def adjusted(stage: str, round_trip: float) -> float | None:
        value = stages.get(stage)
        return None if value is None else max(0.0, value - round_trip)

    estimate: dict[str, float | None] = {stage: stages.get(stage) for stage in STAGES}
    estimate["t_asr_final_ms"] = adjusted("t_asr_final_ms", rtt["asr"])
    for stage in ("t_llm_ttft_ms", "t_header_ms", "t_first_clause_ms"):
        estimate[stage] = adjusted(stage, rtt["llm"])
    estimate["t_tts_ttfb_ms"] = adjusted("t_tts_ttfb_ms", rtt["tts"])
    total = stages.get("t_total_ms")
    if total is not None:
        estimate["t_total_ms"] = max(0.0, total - rtt["asr"] - rtt["llm"] - rtt["tts"])
    return estimate


def summarize_configuration(
    config: dict[str, Any],
    records: Sequence[dict[str, Any]],
    round_trips: Mapping[str, float | None],
    *,
    stopped_reason: str | None = None,
) -> dict[str, Any]:
    """The summary for one configuration: stage percentiles, the estimates, failures and verifier outcomes."""
    measured = _measured_records(records)
    failures = Counter(str(record["failed_stage"]) for record in records if not record["ok"])
    stages_measured = {
        stage: summarize_ms(
            [r["stages_ms"][stage] for r in measured if r["stages_ms"].get(stage) is not None]
        )
        for stage in STAGES
    }
    rtt = _round_trips_for(config, round_trips)
    estimated_rows = [_mumbai_estimate_ms(record["stages_ms"], rtt) for record in measured]
    stages_estimated = {
        stage: summarize_ms([row[stage] for row in estimated_rows if row.get(stage) is not None])
        for stage in STAGES
    }
    total = stages_measured["t_total_ms"]

    def with_assumed_legs(percentile_key: str, leg_key: str) -> float | None:
        value = total[percentile_key]
        if value is None:
            return None
        legs = ASSUMED_TELCO_IN_MS[leg_key] + ASSUMED_TELCO_OUT_MS[leg_key] + UNMEASURED_NORMALIZE_BUDGET_MS
        return round(float(value) + legs, 1)

    total_with_legs = {
        "p50_ms": with_assumed_legs("p50_ms", "p50"),
        "p95_ms": with_assumed_legs("p95_ms", "p95"),
    }
    verifier = Counter(str(record["verifier_outcome"]) for record in measured)
    languages = Counter(record["language_mode"] for record in measured)
    header_compliant = sum(1 for record in measured if record.get("header_compliant"))
    return {
        "config": config,
        "detector": measured[0]["detector"] if measured else None,
        "n_attempted": len(records),
        "n_measured": len(measured),
        "n_warmup_excluded": sum(1 for record in records if record["warmup"]),
        "failures_by_stage": dict(failures),
        "stopped_reason": stopped_reason,
        "stages_measured_from_this_computer": stages_measured,
        "stages_mumbai_estimate": stages_estimated,
        "mumbai_estimate_note": (
            "ESTIMATE, not a measurement: each network stage has one measured TCP round trip to its vendor "
            "host subtracted (FR-11). No Mumbai host was used."
        ),
        "round_trips_ms": rtt,
        "t_total_with_assumed_legs_ms": total_with_legs,
        "assumed_legs_note": (
            "ASSUMED, NOT MEASURED: telephone legs T_telco_in and T_telco_out are Doc 02 budget figures, and "
            f"T_normalize is Doc 11's {UNMEASURED_NORMALIZE_BUDGET_MS} ms budget (Track A is not built)."
        ),
        "target": {"p50_ms": TARGET_P50_MS, "p95_ms": TARGET_P95_MS},
        "holds_with_assumed_legs": {
            "p50": total_with_legs["p50_ms"] is not None and total_with_legs["p50_ms"] <= TARGET_P50_MS,
            "p95": total_with_legs["p95_ms"] is not None and total_with_legs["p95_ms"] <= TARGET_P95_MS,
        },
        "verifier_outcomes": dict(verifier),
        "measured_turns_by_language": dict(languages),
        "header_compliance_rate": round(header_compliant / len(measured), 4) if measured else None,
    }


def _format_pair(summary: dict[str, Any], stage: str, table: str) -> str:
    row = summary[table][stage]
    if row["p50_ms"] is None:
        return "n/a"
    return f"{row['p50_ms']}/{row['p95_ms']}"


def _legs_text(total: dict[str, Any]) -> str:
    """This table's own P50/P95 total plus the assumed legs, so the Mumbai table adds to its estimate."""
    if total["p50_ms"] is None or total["p95_ms"] is None:
        return "n/a"
    p50_legs = ASSUMED_TELCO_IN_MS["p50"] + ASSUMED_TELCO_OUT_MS["p50"] + UNMEASURED_NORMALIZE_BUDGET_MS
    p95_legs = ASSUMED_TELCO_IN_MS["p95"] + ASSUMED_TELCO_OUT_MS["p95"] + UNMEASURED_NORMALIZE_BUDGET_MS
    return f"{round(float(total['p50_ms']) + p50_legs, 1)}/{round(float(total['p95_ms']) + p95_legs, 1)}"


def render_table(summaries: Sequence[dict[str, Any]], table: str) -> str:
    """One row per configuration: n and P50/P95 for every stage and the total."""
    header = (
        "| configuration | n | T_vad | T_asr_final | T_llm_ttft | T_header | T_first_clause | "
        "T_verify | T_tts_ttfb | T_total (measured) | + assumed legs |"
    )
    separator = "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    lines = [header, separator]
    for summary in summaries:
        cells = [_format_pair(summary, stage, table) for stage in STAGES]
        legs_text = _legs_text(summary[table]["t_total_ms"])
        config_id = summary["config"]["config_id"]
        lines.append(f"| {config_id} | {summary['n_measured']} | {' | '.join(cells)} | {legs_text} |")
    return "\n".join(lines)
