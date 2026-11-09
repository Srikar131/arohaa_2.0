"""The P0-S2 benchmark: Gemini latency, header compliance and cost in asia-south1.

Spends real money, so it does nothing unless `--confirm-spend` is given. `--dry-run` shows the plan and the
projected cost and makes no network call. Only models that answered 200 in the latest probe are run, so a
model that refused on-demand access is skipped, as the brief requires.

For each model and cache mode:
    no_cache   a unique salt on the first line of the prefix, so no request can share a cached prefix
    implicit   one fixed prefix for the run, so Google's automatic cache can warm up
    explicit   a cache created in asia-south1 with a short TTL and deleted at the end, even after a failure

The prefix for the implicit and explicit modes carries a salt unique to the run and model, so one run cannot
warm the next. Requests run one at a time with a gap between them (concurrency is 1, reported in the
summary). TCP plus TLS connect samples are taken between turns on their own sockets, so they spread through
the run and do not disturb the request connection. Every turn is appended to a JSON-lines file as it
finishes, so an interrupted run keeps what it measured.

Latency is measured from this computer, which is the primary result. The "server-side estimate" subtracts
one network round trip (the median TCP connect time) and is clearly labelled as secondary.

Every turn carries a snapshot of CPU and available memory. Noisy stretches are flagged in the summary, and
every turn stays in the results.
"""

from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

import connect_time
import httpx
from conversations import Turn, build_turn_plan
from fact_graph import DEFAULT_CATALOG_ITEMS, compile_prompt_prefix
from header_check import HeaderValidator
from s2_billing import record_outcome
from s2_config import (
    EXPLICIT_CACHE_TTL_S,
    MAX_CONSECUTIVE_429S,
    MAX_CONSECUTIVE_FAILURES,
    MAX_OUTPUT_TOKENS,
    MODELS,
    RESULTS_DIR,
    S2_DIR,
    SCHEMA_DIR,
    SPIKE_LIMIT_INR,
    SPIKE_NAME,
    spend_guard,
    use_utf8_console,
)
from s2_stats import summarize_ms
from turn_metrics import analyze_capture
from vertex_client import (
    Redactor,
    ServiceAccountTokens,
    TokenSource,
    build_request_body,
    create_cached_content,
    delete_cached_content,
    find_env_file,
    generation_config_for,
    list_cached_contents,
    load_vertex_config,
    model_url,
    new_http_client,
    stream_generate,
)

MODE_NO_CACHE: Final = "no_cache"
MODE_IMPLICIT: Final = "implicit"
MODE_EXPLICIT: Final = "explicit"
CACHE_MODES: Final = (MODE_NO_CACHE, MODE_IMPLICIT, MODE_EXPLICIT)

_STAGES: Final = ("ttft_ms", "header_ms", "first_clause_ms")
_PROJECTED_PROMPT_TOKENS: Final = 8_000
_PROJECTED_OUTPUT_TOKENS: Final = 150

#: A turn counts as noisy when the computer was this busy during it. These only flag turns.
_NOISY_CPU_PERCENT: Final = 60.0
_NOISY_AVAILABLE_MEMORY_MB: Final = 400.0
#: Noisy turns at most this many turns apart are reported as one stretch.
_STRETCH_MERGE_GAP: Final = 3

_TELUGU: Final = re.compile(r"[ఀ-౿]")
_DEVANAGARI: Final = re.compile(r"[ऀ-ॿ]")
_NATIVE_SCRIPT: Final = {
    "te-IN": _TELUGU,
    "tenglish": _TELUGU,
    "hi-IN": _DEVANAGARI,
    "hinglish": _DEVANAGARI,
}


def _turn_snapshot() -> dict[str, float] | None:
    """CPU since the previous turn and available memory, without blocking."""
    return connect_time.machine_snapshot(interval=None)


@dataclass
class Harness:
    """Everything a run needs. Tests supply fakes for the client, tokens, sleep and connect measurement."""

    client: httpx.Client
    tokens: TokenSource
    project_id: str
    redactor: Redactor
    guard: spend_guard.SpendGuard
    validator: HeaderValidator
    run_id: str
    results_dir: Path
    gap_seconds: float
    connect_every: int
    catalog_items: int = DEFAULT_CATALOG_ITEMS
    sleep: Callable[[float], None] = time.sleep
    measure_connect: Callable[[], connect_time.ConnectSample] = connect_time.measure_once
    snapshot: Callable[[], dict[str, float] | None] = _turn_snapshot
    connect_samples: list[connect_time.ConnectSample] = field(default_factory=list)
    turns_done: int = 0

    def after_turn(self) -> None:
        """Between turns: take a connect sample when one is due, then wait for the gap."""
        self.turns_done += 1
        if self.connect_every and self.turns_done % self.connect_every == 0:
            self.connect_samples.append(self.measure_connect())
        self.sleep(self.gap_seconds)


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def _contents_for(turn: Turn) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = [
        {"role": role, "parts": [{"text": text}]} for role, text in turn.history
    ]
    contents.append({"role": "user", "parts": [{"text": turn.user_text}]})
    return contents


def execute_turn(
    h: Harness,
    model: str,
    mode: str,
    turn: Turn,
    *,
    system_text: str | None,
    cache_name: str | None,
    estimate_text: str,
) -> dict[str, Any]:
    """Run one guarded request and return its redacted per-turn record."""
    generation_config = generation_config_for(model, MAX_OUTPUT_TOKENS)
    body = build_request_body(
        _contents_for(turn), generation_config, system_text=system_text, cached_content=cache_name
    )
    upper_bound = spend_guard.gemini_prompt_token_upper_bound(
        estimate_text, turn.user_text, *(text for _, text in turn.history)
    )
    worst_case = spend_guard.gemini_worst_case_units(upper_bound, MAX_OUTPUT_TOKENS)
    access_token = h.tokens.token()
    with h.guard.paid_call(
        spend_guard.VENDOR_VERTEX, model, worst_case, note=f"{mode} {turn.turn_id}"
    ) as call:
        capture = stream_generate(h.client, model_url(h.project_id, model), access_token, body)
        billing = record_outcome(call, capture, model)

    metrics = analyze_capture(capture, h.validator)
    usage = capture.usage_metadata or {}
    header = metrics.header
    return h.redactor.deep(
        {
            "turn_id": turn.turn_id,
            "time_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "model": model,
            "mode": mode,
            "language_mode": turn.language_mode,
            "intent": turn.intent,
            "history_kind": turn.history_kind,
            "expected_status": turn.expected_status,
            "ok": capture.status_code == 200 and capture.exception is None and capture.error_text is None,
            "status_code": capture.status_code,
            "exception": capture.exception,
            "error_text": capture.error_text,
            "finish_reason": capture.finish_reason,
            "traffic_type": usage.get("trafficType"),
            "ttft_ms": metrics.ttft_ms,
            "header_ms": metrics.header_ms,
            "first_clause_ms": metrics.first_clause_ms,
            "first_clause_kind": metrics.first_clause_kind,
            "new_connection_ms": capture.new_connection_ms,
            "header_line": metrics.header_line,
            "header_compliant": header.compliant if header else False,
            "header_within_512_bytes": header.within_512_bytes if header else False,
            "header_status": header.status if header else None,
            "header_errors": list(header.errors) if header else ["no newline in the response"],
            "first_clause_text": metrics.first_clause_text,
            "response_text": capture.text,
            "prompt_tokens": usage.get("promptTokenCount"),
            "cached_tokens": usage.get("cachedContentTokenCount", 0),
            "output_tokens": usage.get("candidatesTokenCount"),
            "thought_tokens": usage.get("thoughtsTokenCount", 0),
            "total_tokens": usage.get("totalTokenCount"),
            "billing": billing.kind,
            "cost_inr": str(billing.cost_inr) if billing.cost_inr is not None else None,
        }
    )


@dataclass
class ModeResult:
    """Outcome of one model and cache mode."""

    model: str
    mode: str
    turns_path: Path
    records: list[dict[str, Any]]
    stopped_reason: str | None = None
    cache_note: str | None = None
    cache_costs: dict[str, Any] | None = None


def _run_turns(
    h: Harness,
    result: ModeResult,
    turns: Sequence[Turn],
    system_text_for_turn: Callable[[], str | None],
    cache_name: str | None,
    estimate_text: str,
) -> None:
    consecutive_failures = 0
    consecutive_429s = 0
    for turn in turns:
        record = execute_turn(
            h,
            result.model,
            result.mode,
            turn,
            system_text=system_text_for_turn(),
            cache_name=cache_name,
            estimate_text=estimate_text,
        )
        record["machine"] = h.snapshot()
        _append_jsonl(result.turns_path, record)
        result.records.append(record)
        if record["ok"]:
            consecutive_failures = 0
            consecutive_429s = 0
        elif record["status_code"] == 429:
            consecutive_429s += 1
        else:
            consecutive_failures += 1
        if consecutive_429s >= MAX_CONSECUTIVE_429S:
            result.stopped_reason = f"stopped after {consecutive_429s} consecutive HTTP 429 responses"
            return
        if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            result.stopped_reason = (
                f"stopped after {consecutive_failures} consecutive failed turns "
                f"(last status {record['status_code']})"
            )
            return
        h.after_turn()


def _new_result(h: Harness, model: str, mode: str) -> ModeResult:
    return ModeResult(
        model=model,
        mode=mode,
        turns_path=h.results_dir / f"turns-{h.run_id}-{model}-{mode}.jsonl",
        records=[],
    )


def run_no_cache(h: Harness, result: ModeResult, turns: Sequence[Turn]) -> None:
    """Every turn gets a fresh salt, so nothing can be served from a cache."""
    estimate_text = compile_prompt_prefix(h.catalog_items, salt="estimate")
    _run_turns(
        h,
        result,
        turns,
        lambda: compile_prompt_prefix(h.catalog_items, salt=f"nocache-{secrets.token_hex(8)}"),
        None,
        estimate_text,
    )


def run_implicit(h: Harness, result: ModeResult, turns: Sequence[Turn]) -> None:
    """One fixed prefix for the whole run, so the automatic cache can warm up."""
    model = result.model
    prefix = compile_prompt_prefix(h.catalog_items, salt=f"implicit-{h.run_id}-{model}")
    _run_turns(h, result, turns, lambda: prefix, None, prefix)


def run_explicit(h: Harness, result: ModeResult, turns: Sequence[Turn]) -> None:
    """Create a short-lived cache, run the turns against it and always delete it."""
    model = result.model
    prefix = compile_prompt_prefix(h.catalog_items, salt=f"explicit-{h.run_id}-{model}")
    upper_bound = spend_guard.gemini_prompt_token_upper_bound(prefix)
    ttl_hours = Decimal(EXPLICIT_CACHE_TTL_S) / Decimal(3600)
    storage_units = {spend_guard.UNIT_CACHE_STORAGE_TOKEN_HOURS: Decimal(upper_bound) * ttl_hours}
    storage = h.guard.reserve(
        spend_guard.VENDOR_VERTEX, model, storage_units, note=f"explicit cache storage {model}"
    )
    access_token = h.tokens.token()
    cache_name: str | None = None
    token_count = upper_bound
    card = spend_guard.GEMINI_PRICES.card(spend_guard.VENDOR_VERTEX, model)
    display_name = f"s2-{h.run_id}-{model}"
    create_did_not_finish = False
    try:
        with h.guard.paid_call(
            spend_guard.VENDOR_VERTEX,
            model,
            {spend_guard.UNIT_INPUT_TOKENS: upper_bound},
            note=f"explicit cache create {model}",
        ) as call:
            try:
                created = create_cached_content(
                    h.client, access_token, h.project_id, model, prefix, EXPLICIT_CACHE_TTL_S, display_name
                )
            except httpx.HTTPError as exc:
                # It may still have been created and billed, so the worst case stays recorded.
                create_did_not_finish = True
                result.stopped_reason = h.redactor.text(
                    f"cache create did not finish: {type(exc).__name__}: {exc}"
                )
            else:
                if created.status_code == 200 and created.name and created.token_count is not None:
                    cache_name = created.name
                    token_count = created.token_count
                    create_units = {spend_guard.UNIT_INPUT_TOKENS: token_count}
                    call.actual(create_units)
                    result.cache_costs = {
                        "cached_token_count": token_count,
                        "create_seconds": created.elapsed_s,
                        "create_inr": str(card.cost_inr(create_units)),
                    }
                else:
                    call.not_billed(f"cache create HTTP {created.status_code}")
                    result.stopped_reason = h.redactor.text(
                        f"cache create failed: HTTP {created.status_code}: {created.error_text}"
                    )
    except BaseException:
        h.guard.settle_worst_case(storage, note="the cache create step did not finish")
        raise
    if create_did_not_finish:
        h.guard.settle_worst_case(storage, note="the create call did not finish, so a cache may exist")
        result.cache_note = _remove_leftover_caches(h, display_name)
        return
    if cache_name is None:
        h.guard.not_billed(storage, note="no cache was created")
        return

    created_at = time.monotonic()
    try:
        _run_turns(h, result, turns, lambda: None, cache_name, prefix)
    finally:
        deleted_status: int | None = None
        try:
            deleted_status = delete_cached_content(h.client, h.tokens.token(), cache_name)
        except Exception as exc:
            # Cleanup must not hide the error that ended the run. The cache still expires with its TTL.
            result.cache_note = h.redactor.text(f"cache delete raised {type(exc).__name__}: {exc}")
        elapsed_seconds = time.monotonic() - created_at
        elapsed_hours = Decimal(str(elapsed_seconds)) / Decimal(3600)
        if deleted_status == 200:
            storage_cost = h.guard.settle(
                storage,
                {spend_guard.UNIT_CACHE_STORAGE_TOKEN_HOURS: Decimal(token_count) * elapsed_hours},
                note="elapsed time from create to delete",
            )
            result.cache_note = "cache deleted"
        else:
            storage_cost = h.guard.settle_worst_case(
                storage, note=f"cache delete status {deleted_status}, full TTL kept"
            )
            if deleted_status is not None:
                result.cache_note = f"cache delete failed with HTTP {deleted_status}; it expires with its TTL"
        if result.cache_costs is not None:
            result.cache_costs["seconds_alive"] = round(elapsed_seconds, 1)
            result.cache_costs["storage_inr"] = str(storage_cost)
            result.cache_costs["delete_status"] = deleted_status


def _remove_leftover_caches(h: Harness, display_name: str) -> str:
    """After a create call that did not finish: find any cache it made, by name, and delete it."""
    try:
        listed = list_cached_contents(h.client, h.tokens.token(), h.project_id)
        matching = [item for item in listed if item.get("displayName") == display_name]
        statuses = [delete_cached_content(h.client, h.tokens.token(), item["name"]) for item in matching]
    except Exception as exc:
        return h.redactor.text(f"could not check for a leftover cache: {type(exc).__name__}: {exc}")
    return f"found {len(matching)} leftover cache(s) after the failed create; delete statuses {statuses}"


_RUNNERS: Final[dict[str, Callable[[Harness, ModeResult, Sequence[Turn]], None]]] = {
    MODE_NO_CACHE: run_no_cache,
    MODE_IMPLICIT: run_implicit,
    MODE_EXPLICIT: run_explicit,
}


def _rtt_ms(samples: Sequence[connect_time.ConnectSample]) -> float | None:
    summary = connect_time.summarize_samples(list(samples))["tcp_connect_one_round_trip"]
    median = summary["p50_ms"]
    return float(median) if median is not None else None


def _is_noisy(record: dict[str, Any]) -> bool:
    machine = record.get("machine")
    if not machine:
        return False
    return (
        machine["cpu_percent"] >= _NOISY_CPU_PERCENT
        or machine["available_memory_mb"] <= _NOISY_AVAILABLE_MEMORY_MB
    )


def noisy_stretches(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs of turns during which the computer was busy. Flagged only: the turns stay in the results."""
    indexes = [index for index, record in enumerate(records) if _is_noisy(record)]
    if not indexes:
        return []
    groups: list[list[int]] = [[indexes[0]]]
    for index in indexes[1:]:
        if index - groups[-1][-1] <= _STRETCH_MERGE_GAP:
            groups[-1].append(index)
        else:
            groups.append([index])
    stretches: list[dict[str, Any]] = []
    for group in groups:
        members = [records[index] for index in range(group[0], group[-1] + 1)]
        machines = [member["machine"] for member in members if member.get("machine")]
        stretches.append(
            {
                "first_turn_index": group[0],
                "last_turn_index": group[-1],
                "turns_in_stretch": len(members),
                "noisy_turns": len(group),
                "start_utc": members[0]["time_utc"],
                "end_utc": members[-1]["time_utc"],
                "max_cpu_percent": max(machine["cpu_percent"] for machine in machines),
                "min_available_memory_mb": min(machine["available_memory_mb"] for machine in machines),
                "ttft_p50_ms_in_stretch": summarize_ms(
                    [member["ttft_ms"] for member in members if member["ttft_ms"] is not None]
                )["p50_ms"],
            }
        )
    return stretches


def _machine_summary(records: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    machines = [record["machine"] for record in records if record.get("machine")]
    if not machines:
        return None
    noisy = [record for record in records if _is_noisy(record)]
    quiet_ttft = [
        record["ttft_ms"] for record in records if not _is_noisy(record) and record["ttft_ms"] is not None
    ]
    noisy_ttft = [record["ttft_ms"] for record in noisy if record["ttft_ms"] is not None]
    return {
        "noisy_thresholds": {
            "cpu_percent_at_or_above": _NOISY_CPU_PERCENT,
            "available_memory_mb_at_or_below": _NOISY_AVAILABLE_MEMORY_MB,
        },
        "cpu_percent": {
            "p50": sorted(machine["cpu_percent"] for machine in machines)[len(machines) // 2],
            "max": max(machine["cpu_percent"] for machine in machines),
        },
        "min_available_memory_mb": min(machine["available_memory_mb"] for machine in machines),
        "noisy_turns": len(noisy),
        "ttft_ms_on_quiet_turns": summarize_ms(quiet_ttft),
        "ttft_ms_on_noisy_turns": summarize_ms(noisy_ttft),
        "stretches": noisy_stretches(records),
    }


def _breakdown(ok: Sequence[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    """Header compliance, status accuracy and TTFT for each value of `key`."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in ok:
        groups.setdefault(str(record[key]), []).append(record)
    summary: dict[str, dict[str, Any]] = {}
    for name, members in sorted(groups.items()):
        compliant = sum(1 for member in members if member["header_compliant"])
        expected = sum(1 for member in members if member["header_status"] == member["expected_status"])
        ttft = [member["ttft_ms"] for member in members if member["ttft_ms"] is not None]
        summary[name] = {
            "n": len(members),
            "header_compliance_rate": round(compliant / len(members), 4),
            "status_as_expected_rate": round(expected / len(members), 4),
            "ttft_ms": summarize_ms(ttft),
        }
    return summary


def _native_script_rates(ok: Sequence[dict[str, Any]]) -> dict[str, float]:
    """Share of replies whose speech contains the language's native script (SC-143)."""
    rates: dict[str, float] = {}
    for language, pattern in _NATIVE_SCRIPT.items():
        members = [record for record in ok if record["language_mode"] == language]
        if members:
            native = sum(
                1 for member in members if pattern.search(member["response_text"].partition("\n")[2])
            )
            rates[language] = round(native / len(members), 4)
    return rates


def _cache_hit_split(ok: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Latency on turns that used cached tokens against turns that did not."""
    hits = [record for record in ok if (record["cached_tokens"] or 0) > 0]
    misses = [record for record in ok if (record["cached_tokens"] or 0) == 0]
    return {
        "turns_with_cached_tokens": len(hits),
        "first_turn_index_with_cached_tokens": next(
            (index for index, record in enumerate(ok) if (record["cached_tokens"] or 0) > 0), None
        ),
        "ttft_ms_when_cached": summarize_ms([r["ttft_ms"] for r in hits if r["ttft_ms"] is not None]),
        "ttft_ms_when_not_cached": summarize_ms([r["ttft_ms"] for r in misses if r["ttft_ms"] is not None]),
        "first_clause_ms_when_cached": summarize_ms(
            [r["first_clause_ms"] for r in hits if r["first_clause_ms"] is not None]
        ),
        "first_clause_ms_when_not_cached": summarize_ms(
            [r["first_clause_ms"] for r in misses if r["first_clause_ms"] is not None]
        ),
    }


def summarize_mode(result: ModeResult, rtt_ms: float | None) -> dict[str, Any]:
    """Stage percentiles, compliance, tokens and cost for one model and cache mode."""
    records = result.records
    ok = [record for record in records if record["ok"]]
    stages: dict[str, Any] = {}
    for stage in _STAGES:
        measured = summarize_ms([record[stage] for record in ok if record[stage] is not None])
        server_side: dict[str, float] | None = None
        if rtt_ms is not None and measured["p50_ms"] is not None and measured["p95_ms"] is not None:
            server_side = {
                "p50_ms": round(float(measured["p50_ms"]) - rtt_ms, 1),
                "p95_ms": round(float(measured["p95_ms"]) - rtt_ms, 1),
            }
        stages[stage] = {"measured_from_this_computer": measured, "server_side_estimate": server_side}

    compliant = sum(1 for record in ok if record["header_compliant"])
    within_limit = sum(1 for record in ok if record["header_within_512_bytes"])
    cached_turns = sum(1 for record in ok if (record["cached_tokens"] or 0) > 0)
    costs = [Decimal(record["cost_inr"]) for record in ok if record["cost_inr"] is not None]

    def mean(name: str) -> float | None:
        values = [record[name] for record in ok if record[name] is not None]
        return round(sum(values) / len(values), 1) if values else None

    by_history: dict[str, dict[str, int]] = {}
    for record in records:
        counts = by_history.setdefault(
            record["history_kind"], {"attempted": 0, "ok": 0, "header_compliant": 0}
        )
        counts["attempted"] += 1
        counts["ok"] += 1 if record["ok"] else 0
        counts["header_compliant"] += 1 if record["ok"] and record["header_compliant"] else 0

    status_counts: dict[str, int] = {}
    for record in records:
        key = str(record["status_code"])
        status_counts[key] = status_counts.get(key, 0) + 1

    return {
        "model": result.model,
        "mode": result.mode,
        "n_attempted": len(records),
        "n_ok": len(ok),
        "status_codes": status_counts,
        "http_429_rate": round(status_counts.get("429", 0) / len(records), 4) if records else None,
        "stopped_reason": result.stopped_reason,
        "cache_note": result.cache_note,
        "cache_costs": result.cache_costs,
        "traffic_types": sorted({str(record["traffic_type"]) for record in ok}),
        "finish_reasons": dict(Counter(str(record["finish_reason"]) for record in ok)),
        "cache_hit_split": _cache_hit_split(ok),
        "by_language_mode": _breakdown(ok, "language_mode"),
        "by_intent": _breakdown(ok, "intent"),
        "speech_native_script_rate": _native_script_rates(ok),
        "machine": _machine_summary(records),
        "stages": stages,
        "header_compliance_rate": round(compliant / len(ok), 4) if ok else None,
        "header_within_512_bytes_rate": round(within_limit / len(ok), 4) if ok else None,
        "turns_with_cached_tokens_rate": round(cached_turns / len(ok), 4) if ok else None,
        "mean_prompt_tokens": mean("prompt_tokens"),
        "mean_cached_tokens": mean("cached_tokens"),
        "mean_output_tokens": mean("output_tokens"),
        "mean_thought_tokens": mean("thought_tokens"),
        "mean_cost_inr_per_turn": str((sum(costs, Decimal(0)) / len(costs)).quantize(Decimal("0.000001")))
        if costs
        else None,
        "history_outcomes": by_history,
    }


def _format_stage(summary: dict[str, Any], stage: str) -> str:
    measured = summary["stages"][stage]["measured_from_this_computer"]
    return f"{measured['p50_ms']}/{measured['p95_ms']}"


def results_table(summaries: Sequence[dict[str, Any]]) -> str:
    """The acceptance table: model, cache mode, n, P50/P95 of each stage, compliance and cost per turn."""
    lines = [
        "| model | cache mode | n | T_llm_ttft P50/P95 ms | T_header P50/P95 ms | T_first_clause P50/P95 ms "
        "| header compliance | cost per turn (INR) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for summary in summaries:
        rate = summary["header_compliance_rate"]
        lines.append(
            f"| {summary['model']} | {summary['mode']} | {summary['n_ok']} "
            f"| {_format_stage(summary, 'ttft_ms')} | {_format_stage(summary, 'header_ms')} "
            f"| {_format_stage(summary, 'first_clause_ms')} "
            f"| {rate if rate is not None else 'n/a'} | {summary['mean_cost_inr_per_turn']} |"
        )
    return "\n".join(lines)


def eligible_models(requested: Sequence[str], results_dir: Path = RESULTS_DIR) -> tuple[list[str], list[str]]:
    """Models that answered 200 in the latest probe, and a note for each one skipped."""
    probe_files = sorted(results_dir.glob("probe-*.json"))
    if not probe_files:
        return [], ["no probe results found: run probe.py first"]
    records = json.loads(probe_files[-1].read_text(encoding="utf-8"))["records"]
    by_model = {record["model"]: record for record in records}
    allowed: list[str] = []
    skipped: list[str] = []
    for model in requested:
        record = by_model.get(model)
        if record is None:
            skipped.append(f"{model}: not in the latest probe")
        elif record["status_code"] != 200:
            skipped.append(
                f"{model}: probe returned HTTP {record['status_code']}, skipped as the brief requires"
            )
        else:
            allowed.append(model)
    return allowed, skipped


def projected_cost_inr(models: Sequence[str], modes: Sequence[str], turns: int) -> Decimal:
    """Planning figure only: assumes 8,000 prompt tokens and 150 output tokens per turn at list prices."""
    total = Decimal(0)
    for model in models:
        card = spend_guard.GEMINI_PRICES.card(spend_guard.VENDOR_VERTEX, model)
        for mode in modes:
            prompt_unit = (
                spend_guard.UNIT_INPUT_TOKENS
                if mode == MODE_NO_CACHE
                else spend_guard.UNIT_CACHED_INPUT_TOKENS
            )
            per_turn = card.cost_inr(
                {
                    prompt_unit: _PROJECTED_PROMPT_TOKENS,
                    spend_guard.UNIT_OUTPUT_TOKENS: _PROJECTED_OUTPUT_TOKENS,
                }
            )
            total += per_turn * turns
    return total


def write_summary(h: Harness, results: Sequence[ModeResult], *, stopped: str | None) -> list[dict[str, Any]]:
    """Write the run summary, connect samples and table, and return the per-mode summaries."""
    rtt_ms = _rtt_ms(h.connect_samples) if h.connect_samples else None
    summaries = [summarize_mode(result, rtt_ms) for result in results]
    totals = h.guard.totals()
    payload = {
        "run_id": h.run_id,
        "finished_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "stopped_early": stopped,
        "concurrency": 1,
        "gap_seconds": h.gap_seconds,
        "percentile_method": "nearest-rank",
        "latency_basis": (
            "measured_from_this_computer is the primary result. server_side_estimate subtracts one "
            "network round trip (the median TCP connect time below) and is a secondary estimate."
        ),
        "one_round_trip_ms": rtt_ms,
        "connect_time": connect_time.summarize_samples(h.connect_samples) if h.connect_samples else None,
        "spend": {
            "phase_total_inr": str(totals.phase_total_inr),
            "spike_total_inr": str(totals.spike_total_inr),
            "open_reservations": totals.open_reservations,
        },
        "modes": summaries,
    }
    h.results_dir.mkdir(parents=True, exist_ok=True)
    (h.results_dir / f"summary-{h.run_id}.json").write_text(
        json.dumps(h.redactor.deep(payload), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (h.results_dir / f"connect-samples-{h.run_id}.json").write_text(
        json.dumps([asdict(sample) for sample in h.connect_samples], indent=2) + "\n", encoding="utf-8"
    )
    return summaries


def run_benchmark(
    h: Harness, models: Sequence[str], modes: Sequence[str], turns: int
) -> tuple[list[dict[str, Any]], str | None]:
    """Run every model and mode. A spend refusal or an unexpected error stops the run, and what was
    measured is still written."""
    plan = build_turn_plan(turns, h.catalog_items)
    h.results_dir.mkdir(parents=True, exist_ok=True)
    results: list[ModeResult] = []
    stopped: str | None = None
    h.snapshot()  # The first CPU reading covers the time since this call.
    try:
        for model in models:
            for mode in modes:
                # Appended before it runs, so a mode cut short still appears in the summary.
                result = _new_result(h, model, mode)
                results.append(result)
                _RUNNERS[mode](h, result, plan)
                print(f"finished {model} {mode}: {len(result.records)} turns", flush=True)
    except spend_guard.SpendGuardError as exc:
        stopped = f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        stopped = h.redactor.text(f"unexpected {type(exc).__name__}: {exc}")
    return write_summary(h, results, stopped=stopped), stopped


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Benchmark Gemini models in asia-south1.")
    parser.add_argument("--env-file", type=Path, default=None, help="path to .env.local")
    parser.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    parser.add_argument("--modes", nargs="+", default=list(CACHE_MODES), choices=list(CACHE_MODES))
    parser.add_argument("--turns", type=int, default=200, help="turns per model and cache mode")
    parser.add_argument("--gap-seconds", type=float, default=1.0, help="wait between requests")
    parser.add_argument("--connect-every", type=int, default=10, help="take a connect sample every N turns")
    parser.add_argument("--catalog-items", type=int, default=DEFAULT_CATALOG_ITEMS)
    parser.add_argument("--dry-run", action="store_true", help="show the plan and make no network call")
    parser.add_argument("--confirm-spend", action="store_true", help="required to spend real money")
    args = parser.parse_args(argv)
    if args.turns < 1 or args.connect_every < 1:
        parser.error("--turns and --connect-every must be at least 1")

    guard = spend_guard.SpendGuard(
        spike=SPIKE_NAME, spike_limit_inr=SPIKE_LIMIT_INR, price_book=spend_guard.GEMINI_PRICES
    )
    remaining = SPIKE_LIMIT_INR - guard.totals().spike_total_inr
    models, skipped = eligible_models(args.models)
    for note in skipped:
        print(f"skipped: {note}")
    projected = projected_cost_inr(models, args.modes, args.turns)
    connect_samples = (len(models) * len(args.modes) * args.turns) // args.connect_every
    print(
        f"plan: models={models} modes={args.modes} turns={args.turns} per model and mode, "
        f"gap={args.gap_seconds}s, about {connect_samples} connect samples"
    )
    print(
        f"projected spend at list prices: Rs {projected:.2f}, "
        f"remaining under the S2 limit of Rs {SPIKE_LIMIT_INR}: Rs {remaining:.2f}"
    )
    if args.dry_run or not args.confirm_spend:
        if not args.dry_run:
            print("Nothing was called. Pass --confirm-spend to run the benchmark.")
            return 2
        return 0
    if not models:
        print("No model is eligible to run.")
        return 1
    if projected > remaining:
        print(f"Refusing to start: the projection exceeds the remaining S2 budget of Rs {remaining:.2f}.")
        return 1

    env_file: Path = args.env_file if args.env_file is not None else find_env_file(S2_DIR)
    config = load_vertex_config(env_file)
    tokens = ServiceAccountTokens(config.credentials_path)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with new_http_client() as client:
        harness = Harness(
            client=client,
            tokens=tokens,
            project_id=config.project_id,
            redactor=Redactor(config.project_id, tokens.client_email),
            guard=guard,
            validator=HeaderValidator(SCHEMA_DIR),
            run_id=run_id,
            results_dir=RESULTS_DIR,
            gap_seconds=args.gap_seconds,
            connect_every=args.connect_every,
            catalog_items=args.catalog_items,
        )
        summaries, stopped = run_benchmark(harness, models, args.modes, args.turns)
    print(results_table(summaries))
    totals = guard.totals()
    print(f"ledger: phase_total_inr={totals.phase_total_inr} spike_total_inr={totals.spike_total_inr}")
    if stopped:
        print(f"STOPPED EARLY: {stopped}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
