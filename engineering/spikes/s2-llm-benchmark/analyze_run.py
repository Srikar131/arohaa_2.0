"""Prints what the P0-S2 report needs from one benchmark run. It only reads results and the ledger."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

from s2_config import RESULTS_DIR, use_utf8_console
from s2_stats import summarize_ms

#: A latency stretch is reported when at least this many slow turns sit this close together.
_SLOW_FACTOR = 2.0
_MERGE_GAP = 3
_MIN_STRETCH = 5


def _load_turns(run_id: str, model: str, mode: str) -> list[dict[str, Any]]:
    path = RESULTS_DIR / f"turns-{run_id}-{model}-{mode}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _print_mode(summary: dict[str, Any]) -> None:
    print(f"\n=== {summary['model']} {summary['mode']}")
    print(f"attempted {summary['n_attempted']} ok {summary['n_ok']} status {summary['status_codes']}")
    print(f"429 rate {summary['http_429_rate']}, stopped: {summary['stopped_reason']}")
    print(f"traffic {summary['traffic_types']}, finish {summary['finish_reasons']}")
    for stage in ("ttft_ms", "header_ms", "first_clause_ms"):
        block = summary["stages"][stage]
        measured = block["measured_from_this_computer"]
        print(f"{stage}: {measured} | server-side est {block['server_side_estimate']}")
    print(
        f"tokens mean prompt {summary['mean_prompt_tokens']} cached {summary['mean_cached_tokens']} "
        f"output {summary['mean_output_tokens']} thought {summary['mean_thought_tokens']}"
    )
    print(f"cost per turn INR {summary['mean_cost_inr_per_turn']}")
    print(
        f"compliance {summary['header_compliance_rate']}, "
        f"within 512 bytes {summary['header_within_512_bytes_rate']}, "
        f"cached-token turns {summary['turns_with_cached_tokens_rate']}"
    )
    split = summary["cache_hit_split"]
    print(
        f"first cached turn index {split['first_turn_index_with_cached_tokens']}, "
        f"ttft when cached {split['ttft_ms_when_cached']}, not cached {split['ttft_ms_when_not_cached']}"
    )
    print(f"cache note {summary['cache_note']}, costs {summary['cache_costs']}")
    print(f"history {summary['history_outcomes']}")
    print(f"native script {summary['speech_native_script_rate']}")
    machine = summary["machine"]
    if machine:
        print(
            f"machine cpu p50 {machine['cpu_percent']['p50']} max {machine['cpu_percent']['max']}, "
            f"min available {machine['min_available_memory_mb']} MB, noisy turns {machine['noisy_turns']}, "
            f"stretches {machine['stretches']}"
        )


def _print_breakdowns(summary: dict[str, Any]) -> None:
    for key in ("by_language_mode", "by_intent"):
        parts = [
            f"{name}: compliance {group['header_compliance_rate']} expected-status "
            f"{group['status_as_expected_rate']} ttft p50 {group['ttft_ms']['p50_ms']}"
            for name, group in summary[key].items()
        ]
        print(f"{key}: " + "; ".join(parts))


def _header_failures(records: list[dict[str, Any]]) -> None:
    bad = [record for record in records if record["ok"] and not record["header_compliant"]]
    kinds: Counter[str] = Counter()
    for record in bad:
        line = record["header_line"]
        if line is None:
            kinds["no newline in the reply"] += 1
        elif not line.lstrip().startswith("{"):
            kinds["first line is not a JSON object"] += 1
        else:
            kinds["JSON that fails the contract"] += 1
    print(f"non-compliant turns {len(bad)}: {dict(kinds)}")
    print(f"by intent {dict(Counter(record['intent'] for record in bad))}")
    for record in bad[:6]:
        line = (record["header_line"] or "")[:150]
        print(f"  {record['turn_id']} errors={record['header_errors'][:2]} line={line}")


def _cached_token_distribution(records: list[dict[str, Any]]) -> None:
    """How much of each prompt came from a cache: implicit hits are often only part of the prefix."""
    ok = [record for record in records if record["ok"]]
    cached = sorted(record["cached_tokens"] or 0 for record in ok)
    if not any(cached):
        return
    common = Counter(cached).most_common(5)
    print(
        f"cached tokens per turn: min {cached[0]} median {cached[len(cached) // 2]} max {cached[-1]}, "
        f"most common values {common}"
    )


def _slow_stretches(records: list[dict[str, Any]]) -> None:
    ok = [record for record in records if record["ok"] and record["ttft_ms"] is not None]
    if not ok:
        return
    median = summarize_ms([record["ttft_ms"] for record in ok])["p50_ms"]
    assert median is not None
    threshold = float(median) * _SLOW_FACTOR
    slow = [index for index, record in enumerate(ok) if record["ttft_ms"] > threshold]
    print(f"slow turns (ttft > {threshold:.0f} ms, twice the median): {len(slow)} of {len(ok)}")
    groups: list[list[int]] = []
    for index in slow:
        if groups and index - groups[-1][-1] <= _MERGE_GAP:
            groups[-1].append(index)
        else:
            groups.append([index])
    for group in groups:
        if len(group) >= _MIN_STRETCH:
            members = [ok[i] for i in range(group[0], group[-1] + 1)]
            ttft = [member["ttft_ms"] for member in members]
            print(
                f"  slow stretch: turns {group[0]}-{group[-1]} ({len(group)} slow of {len(members)}), "
                f"{members[0]['time_utc']} to {members[-1]['time_utc']}, ttft {summarize_ms(ttft)}"
            )
    machine_cpu = [r["machine"]["cpu_percent"] for r in ok if r.get("machine") and r["ttft_ms"] > threshold]
    if machine_cpu:
        print(f"  cpu on slow turns: p50 {sorted(machine_cpu)[len(machine_cpu) // 2]} max {max(machine_cpu)}")


def _print_ledger(path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    totals: dict[str, Decimal] = {}
    counts: Counter[str] = Counter()
    for row in rows:
        counts[row["status"]] += 1
        totals[row["status"]] = totals.get(row["status"], Decimal(0)) + Decimal(row["estimated_inr"])
    print(f"\nledger rows {dict(counts)}")
    print(f"ledger amounts by status: { {name: str(amount) for name, amount in totals.items()} }")
    print(f"running total on the last row: {rows[-1]['running_total_inr']}")
    for row in rows:
        if row["status"] == "SETTLED_WORST_CASE":
            print(
                f"  worst case kept: {row['time_utc']} {row['model']} Rs {row['estimated_inr']} {row['note']}"
            )


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args(argv)
    payload = json.loads((RESULTS_DIR / f"summary-{args.run_id}.json").read_text(encoding="utf-8"))
    print(f"connect time: {json.dumps(payload['connect_time'])}")
    print(f"one round trip used for server-side estimates: {payload['one_round_trip_ms']} ms")
    print(f"spend: {payload['spend']}")
    for summary in payload["modes"]:
        _print_mode(summary)
        _print_breakdowns(summary)
        records = _load_turns(args.run_id, summary["model"], summary["mode"])
        _header_failures(records)
        _cached_token_distribution(records)
        _slow_stretches(records)
    _print_ledger(args.ledger)
    return 0


if __name__ == "__main__":
    sys.exit(main())
