"""The final P0-S3 tables, computed from the raw per-turn records of finished runs.

Every percentile is nearest-rank over real per-turn values (SC-058), through the same helper the run summaries
use, so nothing here adds up stage percentiles. Rows are warm-up-free and cover only the turns that completed.
Anything derived from the measurements rather than measured directly says so in its title.

    python engineering/spikes/s3-turn-latency/analyze_results.py --run-ids <run id> [<run id> ...]
        [--turn-detection results/turn-detection-<stamp>.json]

It reads `summary-<run id>.json` and `turns-<run id>-*.jsonl` from the results folder and prints Markdown.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
from s2_stats import summarize_ms
from s3_config import (
    ASSUMED_TELCO_IN_MS,
    ASSUMED_TELCO_OUT_MS,
    RESULTS_DIR,
    TARGET_P50_MS,
    TARGET_P95_MS,
    UNMEASURED_NORMALIZE_BUDGET_MS,
    use_utf8_console,
)
from s3_report import STAGES

MEASURED_TABLE: Final = "stages_measured_from_this_computer"
MUMBAI_TABLE: Final = "stages_mumbai_estimate"

#: A first-token wait this long is reported on its own: it is far outside the normal range for these models.
SLOW_TTFT_MS: Final = 2000.0
#: The VAD reports a stop only after its silence window of at least 100 ms, plus its own analysis delay. An
#: earlier first stop than this came from a pause inside the sentence, not from the end of it.
EARLY_FIRST_STOP_MS: Final = 150.0

_BLOCKED_PREFIX: Final = "BLOCKED_"
_VERIFIER_COLUMNS: Final = (
    "PASSED",
    "ESCALATED",
    "BLOCKED_HEADER_INVALID",
    "BLOCKED_PRICE",
    "BLOCKED_ORPHAN_NUMBER",
    "BLOCKED_POLICY",
    "BLOCKED_HOURS",
)


@dataclass(frozen=True)
class Configuration:
    """One configuration of one run: its summary from the run, and its raw per-turn records."""

    run_id: str
    summary: Mapping[str, Any]
    records: list[dict[str, Any]]

    @property
    def label(self) -> str:
        config = self.summary["config"]
        model = str(config["llm_model"]).replace("gemini-3.5-", "")
        asr = str(config["asr_model"]).replace("saaras:", "")
        return f"{model}, {asr}, {config['tts_vendor']}, header {config['header_style']}"

    @property
    def measured(self) -> list[dict[str, Any]]:
        """The turns the percentiles cover: completed and not warm-up."""
        return measured_records(self.records)


def measured_records(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record["ok"] and not record["warmup"]]


def load_run(results_dir: Path, run_id: str) -> list[Configuration]:
    """Every configuration of a run, from its summary file and its per-turn files."""
    summary = json.loads((results_dir / f"summary-{run_id}.json").read_text(encoding="utf-8"))
    configurations: list[Configuration] = []
    for entry in summary["configurations"]:
        config_id = entry["config"]["config_id"]
        path = results_dir / f"turns-{run_id}-{config_id}.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines if line.strip()]
        configurations.append(Configuration(run_id, entry, records))
    return configurations


def assumed_legs_ms(percentile: str) -> float:
    """Doc 02's telephone legs and Doc 11's normalizer budget. Assumed figures, not measurements."""
    return ASSUMED_TELCO_IN_MS[percentile] + ASSUMED_TELCO_OUT_MS[percentile] + UNMEASURED_NORMALIZE_BUDGET_MS


def percentile_pair(values: Sequence[float]) -> str:
    summary = summarize_ms(list(values))
    return "n/a" if summary["n"] == 0 else f"{summary['p50_ms']}/{summary['p95_ms']}"


def _row(cells: Iterable[object]) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _table(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    separator = ["---"] * len(header)
    return "\n".join([_row(header), _row(separator), *(_row(row) for row in rows)])


def total_with_legs(stage_table: Mapping[str, Any]) -> tuple[float | None, float | None]:
    """The P50 and P95 of the end-to-end time plus the assumed legs, from a stage table of a summary."""
    total = stage_table["t_total_ms"]
    if total["p50_ms"] is None:
        return None, None
    return (
        round(float(total["p50_ms"]) + assumed_legs_ms("p50"), 1),
        round(float(total["p95_ms"]) + assumed_legs_ms("p95"), 1),
    )


def holds(with_legs: tuple[float | None, float | None]) -> str:
    """Whether the targets hold, as 'P50 no, P95 no'. They may not be lowered (SC-001)."""
    p50, p95 = with_legs
    if p50 is None or p95 is None:
        return "n/a"
    return f"P50 {'yes' if p50 <= TARGET_P50_MS else 'no'}, P95 {'yes' if p95 <= TARGET_P95_MS else 'no'}"


def stage_table(configurations: Sequence[Configuration], table: str) -> str:
    """n and P50/P95 for every stage and the total, one row per configuration."""
    header = [
        "configuration",
        "n",
        "T_vad",
        "T_asr_final",
        "T_llm_ttft",
        "T_header",
        "T_first_clause",
        "T_verify",
        "T_tts_ttfb",
        "T_total",
        "T_total + assumed legs",
        "target holds",
    ]
    rows: list[list[object]] = []
    for configuration in configurations:
        stages = configuration.summary[table]
        cells = [
            "n/a"
            if stages[stage]["p50_ms"] is None
            else f"{stages[stage]['p50_ms']}/{stages[stage]['p95_ms']}"
            for stage in STAGES
        ]
        with_legs = total_with_legs(stages)
        legs_text = "n/a" if with_legs[0] is None else f"{with_legs[0]}/{with_legs[1]}"
        rows.append(
            [configuration.label, configuration.summary["n_measured"], *cells, legs_text, holds(with_legs)]
        )
    return _table(header, rows)


def verifier_table(configurations: Sequence[Configuration]) -> str:
    """How each configuration's clauses fared at the verifier, and how often the safe script was spoken."""
    header = [
        "configuration",
        "n",
        *_VERIFIER_COLUMNS,
        "blocked rate",
        "safe script spoken",
        "header over 512 bytes",
    ]
    rows: list[list[object]] = []
    for configuration in configurations:
        measured = configuration.measured
        outcomes = Counter(str(record["verifier_outcome"]) for record in measured)
        blocked = sum(count for outcome, count in outcomes.items() if outcome.startswith(_BLOCKED_PREFIX))
        safe = sum(1 for record in measured if record.get("spoken_source") == "safe_escalation_script")
        too_long = sum(
            1
            for record in measured
            if record.get("header_too_long") or record.get("header_within_512_bytes") is False
        )
        rate = f"{blocked / len(measured):.1%}" if measured else "n/a"
        rows.append(
            [
                configuration.label,
                len(measured),
                *(outcomes.get(column, 0) for column in _VERIFIER_COLUMNS),
                rate,
                safe,
                too_long,
            ]
        )
    return _table(header, rows)


def _stage(record: Mapping[str, Any], stage: str) -> float | None:
    return record["stages_ms"].get(stage)


def _values(records: Iterable[Mapping[str, Any]], stage: str) -> list[float]:
    return [value for value in (_stage(record, stage) for record in records) if value is not None]


def is_fallback(record: Mapping[str, Any]) -> bool:
    """True when Smart Turn said the turn was unfinished and only its silence timeout ended it."""
    return bool(record.get("smart_turn_fallback_timeout"))


def turn_end_table(configurations: Sequence[Configuration]) -> str:
    """The total, split by how the turn ended: Smart Turn's own verdict, or its 3 s silence fallback."""
    header = ["configuration", "turn ended by", "n", "T_vad", "T_total", "Smart Turn inference"]
    rows: list[list[object]] = []
    for configuration in configurations:
        for path, chosen in (
            ("Smart Turn said complete", [r for r in configuration.measured if not is_fallback(r)]),
            ("silence fallback", [r for r in configuration.measured if is_fallback(r)]),
        ):
            inference = [
                r["smart_turn_inference_ms"] for r in chosen if r.get("smart_turn_inference_ms") is not None
            ]
            rows.append(
                [
                    configuration.label,
                    path,
                    len(chosen),
                    percentile_pair(_values(chosen, "t_vad_ms")),
                    percentile_pair(_values(chosen, "t_total_ms")),
                    percentile_pair(inference),
                ]
            )
    return _table(header, rows)


def language_table(configurations: Sequence[Configuration]) -> str:
    """Per language mode: how many turns hit the fallback, and the totals."""
    header = ["configuration", "language", "n", "fallback turns", "T_vad", "T_total"]
    rows: list[list[object]] = []
    for configuration in configurations:
        measured = configuration.measured
        for language in sorted({record["language_mode"] for record in measured}):
            chosen = [record for record in measured if record["language_mode"] == language]
            rows.append(
                [
                    configuration.label,
                    language,
                    len(chosen),
                    sum(1 for record in chosen if is_fallback(record)),
                    percentile_pair(_values(chosen, "t_vad_ms")),
                    percentile_pair(_values(chosen, "t_total_ms")),
                ]
            )
    return _table(header, rows)


def after_turn_ms(record: Mapping[str, Any]) -> float | None:
    """Turn complete to first audio: everything after turn detection, read from the turn's own timeline."""
    return _gap(record, "tts_first_audio", "turn_complete")


def _after_turn_values(records: Iterable[Mapping[str, Any]]) -> list[float]:
    return [value for value in (after_turn_ms(record) for record in records) if value is not None]


def separated_table(configurations: Sequence[Configuration]) -> str:
    """Turn detection and everything after it as two separate per-turn distributions, with no turn dropped."""
    header = [
        "configuration",
        "turns",
        "n",
        "turn detection T_vad",
        "turn complete to first audio",
        "fastest",
        "slowest",
        "T_total (t0 to first audio)",
    ]
    rows: list[list[object]] = []
    for configuration in configurations:
        measured = configuration.measured
        for path, chosen in (
            ("all", measured),
            ("Smart Turn said complete", [r for r in measured if not is_fallback(r)]),
            ("silence fallback", [r for r in measured if is_fallback(r)]),
        ):
            after = _after_turn_values(chosen)
            rows.append(
                [
                    configuration.label,
                    path,
                    len(chosen),
                    percentile_pair(_values(chosen, "t_vad_ms")),
                    percentile_pair(after),
                    round(min(after), 1) if after else "n/a",
                    round(max(after), 1) if after else "n/a",
                    percentile_pair(_values(chosen, "t_total_ms")),
                ]
            )
    return _table(header, rows)


def first_stop_before_voice_end(record: Mapping[str, Any]) -> bool:
    """True when the first VAD stop came before the caller finished, at a pause inside the sentence.

    The VAD reports a stop only after its silence window, so a stop this soon after `t0`, or before it, cannot
    be the stop that follows the true end of speech. Records from before the runner re-asked Smart Turn at
    every stop have only `vad_stopped`, which is that first stop.
    """
    timeline = record["timeline_ms"]
    first = timeline.get("first_vad_stopped", timeline.get("vad_stopped"))
    return first is not None and float(first) < EARLY_FIRST_STOP_MS


def detector_paths_table(configurations: Sequence[Configuration]) -> str:
    """Where each turn's first VAD stop fell, and how the turn then ended."""
    header = [
        "configuration",
        "n",
        "stop after voice end, Smart Turn complete",
        "stop after voice end, silence fallback",
        "stop before voice end, Smart Turn complete (ended too early)",
        "stop before voice end, silence fallback",
    ]
    rows: list[list[object]] = []
    for configuration in configurations:
        measured = configuration.measured
        counts = Counter((first_stop_before_voice_end(r), is_fallback(r)) for r in measured)
        rows.append(
            [
                configuration.label,
                len(measured),
                counts[(False, False)],
                counts[(False, True)],
                counts[(True, False)],
                counts[(True, True)],
            ]
        )
    return _table(header, rows)


def fallback_share_table(configurations: Sequence[Configuration]) -> str:
    """The share of turns that hit the silence fallback, per language, over the given configurations."""
    header = [
        "language",
        "n",
        "fallback turns",
        "share",
        "of those, Smart Turn said unfinished on the whole utterance",
        "of those, first stop was inside the sentence",
    ]
    measured = [record for configuration in configurations for record in configuration.measured]
    rows: list[list[object]] = []
    languages = [*sorted({record["language_mode"] for record in measured}), "all languages"]
    for language in languages:
        chosen = [r for r in measured if language == "all languages" or r["language_mode"] == language]
        fallback = [record for record in chosen if is_fallback(record)]
        inside = sum(1 for record in fallback if first_stop_before_voice_end(record))
        rows.append(
            [
                language,
                len(chosen),
                len(fallback),
                f"{len(fallback) / len(chosen):.1%}" if chosen else "n/a",
                len(fallback) - inside,
                inside,
            ]
        )
    return _table(header, rows)


def _cached_share(record: Mapping[str, Any]) -> float | None:
    prompt = record.get("llm_prompt_tokens")
    cached = record.get("llm_cached_tokens")
    if not prompt or cached is None:
        return None
    return float(cached) / float(prompt)


def health_table(configurations: Sequence[Configuration]) -> str:
    """Failed turns, connection reuse, implicit cache use and unusually slow first tokens."""
    header = [
        "configuration",
        "attempted",
        "measured",
        "failures by stage",
        "HTTP 429 turns",
        "ASR open retries after a rate limit",
        "new LLM connections",
        "turns with cache hits",
        "mean cached share of prompt",
        f"T_llm_ttft over {SLOW_TTFT_MS:.0f} ms",
    ]
    rows: list[list[object]] = []
    for configuration in configurations:
        records = configuration.records
        measured = configuration.measured
        shares = [share for share in (_cached_share(record) for record in measured) if share is not None]
        hits = sum(1 for record in measured if (record.get("llm_cached_tokens") or 0) > 0)
        slow = sum(1 for value in _values(measured, "t_llm_ttft_ms") if value > SLOW_TTFT_MS)
        new_connections = sum(1 for record in records if record.get("llm_new_connection_ms") is not None)
        failures = dict(Counter(str(r["failed_stage"]) for r in records if not r["ok"]))
        rows.append(
            [
                configuration.label,
                len(records),
                len(measured),
                failures or "none",
                sum(1 for record in records if record.get("llm_status_code") == 429),
                sum(int(record.get("asr_open_rate_limit_retries") or 0) for record in records),
                new_connections,
                hits,
                f"{sum(shares) / len(shares):.1%}" if shares else "n/a",
                slow,
            ]
        )
    return _table(header, rows)


def _difference(record: Mapping[str, Any], later: str, earlier: str) -> float | None:
    end, start = _stage(record, later), _stage(record, earlier)
    return None if end is None or start is None else max(0.0, end - start)


def generation_table(configurations: Sequence[Configuration]) -> str:
    """Per-turn time after the first token, which does not include the wait for the model to start.

    Runs taken at different times meet different queueing at the vendor, so these per-turn differences are the
    fair way to compare the full header with claims-only across runs.
    """
    header = ["configuration", "n", "first token to end of header", "end of header to first clause"]
    rows: list[list[object]] = []
    for configuration in configurations:
        measured = configuration.measured
        to_header = [_difference(r, "t_header_ms", "t_llm_ttft_ms") for r in measured]
        to_clause = [_difference(r, "t_first_clause_ms", "t_header_ms") for r in measured]
        rows.append(
            [
                configuration.label,
                len(measured),
                percentile_pair([value for value in to_header if value is not None]),
                percentile_pair([value for value in to_clause if value is not None]),
            ]
        )
    return _table(header, rows)


def _gap(record: Mapping[str, Any], later: str, earlier: str) -> float | None:
    timeline = record["timeline_ms"]
    end, start = timeline.get(later), timeline.get(earlier)
    return None if end is None or start is None else float(end) - float(start)


def speculative_saving_ms(record: Mapping[str, Any]) -> float | None:
    """Time from the VAD stop to the LLM actually starting: what starting on a stable partial could remove."""
    return _gap(record, "llm_started", "vad_stopped")


def clause_generation_ms(record: Mapping[str, Any]) -> float | None:
    """How much longer the first clause took than the header, on the request's own clock."""
    header = _stage(record, "t_header_ms")
    clause = _stage(record, "t_first_clause_ms")
    return None if header is None or clause is None else max(0.0, clause - header)


def option_estimates(record: Mapping[str, Any]) -> dict[str, float] | None:
    """Per-turn estimates of each option's total, for one turn Smart Turn accepted. Derived, not measured."""
    total = _stage(record, "t_total_ms")
    tts = _stage(record, "t_tts_ttfb_ms")
    speculative = speculative_saving_ms(record)
    clause = clause_generation_ms(record)
    turn_complete = record["timeline_ms"].get("turn_complete")
    if total is None or tts is None or speculative is None or clause is None or turn_complete is None:
        return None
    return {
        "speculative_llm_start": total - speculative,
        "gated_streaming_tts": total - min(clause, tts),
        "verified_short_opener": total - clause - tts,
        "speculative_and_opener": total - speculative - clause - tts,
        "filler_audio_starts": float(turn_complete),
    }


def options_table(configurations: Sequence[Configuration]) -> str:
    """P50/P95 of each option's estimated total, over the turns Smart Turn accepted."""
    names = [
        ("speculative_llm_start", "LLM started on a partial at VAD stop"),
        ("gated_streaming_tts", "text streamed to TTS, playback gated on the verifier"),
        ("verified_short_opener", "pre-synthesized verified opener instead of the first clause"),
        ("speculative_and_opener", "speculative start and short opener together"),
        ("filler_audio_starts", "cached filler audio starts (masks the wait, a judgement)"),
    ]
    header = ["configuration", "n (Smart Turn accepted)", "measured T_total", *(label for _, label in names)]
    rows: list[list[object]] = []
    for configuration in configurations:
        accepted = [record for record in configuration.measured if not is_fallback(record)]
        estimates = [row for row in (option_estimates(record) for record in accepted) if row is not None]
        rows.append(
            [
                configuration.label,
                len(accepted),
                percentile_pair(_values(accepted, "t_total_ms")),
                *(percentile_pair([row[key] for row in estimates]) for key, _ in names),
            ]
        )
    return _table(header, rows)


def turn_detection_tables(payload: Mapping[str, Any]) -> str:
    """Accuracy per language for each VAD `stop_secs`, and detector timing, from the E-06 output."""
    accuracy_header = [
        "stop_secs",
        "language",
        "n",
        "accuracy",
        "finished sentences recognised",
        "unfinished sentences held",
        "VAD missed",
        "ended by silence fallback",
        "early cuts (finished, ended before the voice did)",
        "false endpoints (unfinished, declared finished)",
    ]
    accuracy_rows: list[list[object]] = []
    timing_rows: list[list[object]] = []
    for stop_secs, entry in payload["summary"].items():
        for language, row in entry["by_language"].items():
            accuracy_rows.append(
                [
                    stop_secs,
                    language,
                    row["n"],
                    f"{row['accuracy']:.1%}",
                    f"{row['complete_recognised']}/{row['complete_total']}",
                    f"{row['incomplete_held']}/{row['incomplete_total']}",
                    row["vad_missed"],
                    row["fallback_timeouts"],
                    row.get("early_cut", "n/a"),
                    row.get("false_endpoints", "n/a"),
                ]
            )
        t_vad = entry["t_vad_ms_finished_turns"]
        inference = entry["smart_turn_inference_ms"]
        timing_rows.append(
            [
                stop_secs,
                t_vad["n"],
                f"{t_vad['p50_ms']}/{t_vad['p95_ms']}",
                inference["n"],
                f"{inference['p50_ms']}/{inference['p95_ms']}",
            ]
        )
    timing_header = [
        "stop_secs",
        "n (finished, recognised)",
        "T_vad P50/P95",
        "n (inferences)",
        "Smart Turn inference P50/P95",
    ]
    return _table(accuracy_header, accuracy_rows) + "\n\n" + _table(timing_header, timing_rows)


def _rate(count: int, total: int) -> str:
    return f"{count / total:.1%}" if total else "n/a"


def vad_only_tables(payload: Mapping[str, Any]) -> str:
    """Silero alone: early cuts and false endpoints per language and window, and T_vad when not cut."""
    header = [
        "silence window (s)",
        "language",
        "finished sentences",
        "early cuts",
        "early-cut rate",
        "unfinished sentences",
        "false endpoints",
        "false-endpoint rate",
        "VAD missed",
        "T_vad P50/P95 ms (finished, not cut, sample clock)",
    ]
    rows: list[list[object]] = []
    for silence, entry in payload["vad_only_summary"].items():
        for language, row in entry["by_language"].items():
            t_vad = row["t_vad_ms_finished_not_cut"]
            rows.append(
                [
                    silence,
                    language,
                    row["finished_total"],
                    row["early_cut"],
                    _rate(row["early_cut"], row["finished_total"]),
                    row["unfinished_total"],
                    row["false_endpoints"],
                    _rate(row["false_endpoints"], row["unfinished_total"]),
                    row["vad_missed"],
                    "n/a" if t_vad["p50_ms"] is None else f"{t_vad['p50_ms']}/{t_vad['p95_ms']}",
                ]
            )
    return _table(header, rows)


def render(configurations: Sequence[Configuration]) -> str:
    """All the tables for a set of configurations, as Markdown."""
    sections = [
        ("Measured from this computer (P50/P95 ms)", stage_table(configurations, MEASURED_TABLE)),
        (
            "ESTIMATE, not a measurement: from a Mumbai host, one measured round trip off each network hop",
            stage_table(configurations, MUMBAI_TABLE),
        ),
        (
            "Turn detection separated from everything after it (P50/P95 ms, every turn kept)",
            separated_table(configurations),
        ),
        (
            "Silence fallback share per language, these configurations together",
            fallback_share_table(configurations),
        ),
        ("Where the first VAD stop fell, and how the turn ended", detector_paths_table(configurations)),
        ("Verifier outcomes (blocked rate per model)", verifier_table(configurations)),
        ("How each turn ended (P50/P95 ms)", turn_end_table(configurations)),
        ("Per language mode (P50/P95 ms)", language_table(configurations)),
        ("Model time after the first token (P50/P95 ms)", generation_table(configurations)),
        ("Run health", health_table(configurations)),
        (
            "Options, ESTIMATED from the measured turns, not measured (estimated T_total P50/P95 ms)",
            options_table(configurations),
        ),
    ]
    return "\n\n".join(f"## {title}\n\n{body}" for title, body in sections)


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Print the final P0-S3 tables from finished runs.")
    parser.add_argument("--run-ids", nargs="+", required=True)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--turn-detection", type=Path, default=None, help="an E-06 turn-detection JSON file")
    args = parser.parse_args(argv)

    configurations = [
        configuration for run_id in args.run_ids for configuration in load_run(args.results_dir, run_id)
    ]
    print(render(configurations))
    if args.turn_detection is not None:
        payload = json.loads(args.turn_detection.read_text(encoding="utf-8"))
        print("\n\n## Turn-detection accuracy (E-06), Smart Turn, Krisp mocked (FR-10)\n")
        print(turn_detection_tables(payload))
        if "vad_only_summary" in payload:
            print("\n\n## Silero alone, no Smart Turn (E-06), Krisp mocked (FR-10)\n")
            print(vad_only_tables(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
