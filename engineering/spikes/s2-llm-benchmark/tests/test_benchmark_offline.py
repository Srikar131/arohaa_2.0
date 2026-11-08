"""The probe and benchmark end to end against a fake Vertex. No network, and every ledger is a temp file."""

from __future__ import annotations

import csv
import io
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import benchmark
import connect_time
import httpx
import probe
import pytest
from fact_graph import compile_prompt_prefix
from header_check import HeaderValidator
from s2_billing import KIND_ACTUAL, KIND_NOT_BILLED, KIND_WORST_CASE, record_outcome
from s2_config import INFERENCE_HOST, MODELS, SCHEMA_DIR, spend_guard, use_utf8_console
from vertex_client import Redactor, StreamCapture, VertexConfig

PROJECT = "synthetic-project"
MODEL = "gemini-3.5-flash-lite"
GOOD_TEXT = '{"status":"VERIFIED","escalation":false}\nNamaste ji. How can I help?'


class FakeTokens:
    def token(self) -> str:
        return "fake-access-token"


def sse_stream(text: str, usage: dict[str, Any]) -> bytes:
    events = [
        {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}], "modelVersion": MODEL},
        {
            "candidates": [{"content": {"role": "model", "parts": []}, "finishReason": "STOP"}],
            "usageMetadata": usage,
        },
    ]
    return "".join(f"data: {json.dumps(event)}\r\n\r\n" for event in events).encode("utf-8")


def usage_with(*, prompt: int = 8000, cached: int = 0, output: int = 40) -> dict[str, Any]:
    return {
        "promptTokenCount": prompt,
        "cachedContentTokenCount": cached,
        "candidatesTokenCount": output,
        "totalTokenCount": prompt + output,
        "trafficType": "ON_DEMAND",
    }


class FakeVertex:
    """Records every request and answers like the real service."""

    def __init__(
        self,
        *,
        status: int = 200,
        cached: int = 0,
        create_status: int = 200,
        delete_status: int = 200,
        create_times_out: bool = False,
    ) -> None:
        self.status = status
        self.cached = cached
        self.create_status = create_status
        self.delete_status = delete_status
        self.create_times_out = create_times_out
        self.leftovers: list[dict[str, str]] = []
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == INFERENCE_HOST
        if request.method == "DELETE":
            return httpx.Response(self.delete_status, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"cachedContents": self.leftovers})
        if request.url.path.endswith("/cachedContents"):
            if self.create_times_out:
                # As seen in the pre-flight run: the client times out, but the cache is still created.
                self.leftovers.append(
                    {
                        "name": f"projects/{PROJECT}/locations/asia-south1/cachedContents/77",
                        "displayName": json.loads(request.content)["displayName"],
                    }
                )
                raise httpx.ReadTimeout("The read operation timed out", request=request)
            if self.create_status != 200:
                return httpx.Response(self.create_status, text="cache refused")
            return httpx.Response(
                200,
                json={
                    "name": f"projects/{PROJECT}/locations/asia-south1/cachedContents/42",
                    "usageMetadata": {"totalTokenCount": 8000},
                },
            )
        if self.status != 200:
            return httpx.Response(self.status, text=f"refused for projects/{PROJECT}")
        return httpx.Response(200, content=sse_stream(GOOD_TEXT, usage_with(cached=self.cached)))

    def streamed_bodies(self) -> list[dict[str, Any]]:
        return [
            json.loads(request.content)
            for request in self.requests
            if request.url.path.endswith(":streamGenerateContent")
        ]


def connect_sample() -> connect_time.ConnectSample:
    return connect_time.ConnectSample(
        time_utc="2026-11-08T00:00:00+00:00",
        dns_ms=1.0,
        tcp_ms=20.0,
        tls_ms=30.0,
        tcp_plus_tls_ms=50.0,
        remote_ip="192.0.2.1",
        tls_version="TLSv1.3",
        error=None,
    )


def make_guard(ledger: Path, limit: str = "800") -> spend_guard.SpendGuard:
    return spend_guard.SpendGuard(
        spike="S2",
        spike_limit_inr=Decimal(limit),
        price_book=spend_guard.GEMINI_PRICES,
        ledger_path=ledger,
    )


def make_harness(tmp_path: Path, vertex: FakeVertex, guard: spend_guard.SpendGuard) -> benchmark.Harness:
    return benchmark.Harness(
        client=httpx.Client(transport=httpx.MockTransport(vertex)),
        tokens=FakeTokens(),
        project_id=PROJECT,
        redactor=Redactor(PROJECT, "svc@example.invalid"),
        guard=guard,
        validator=HeaderValidator(SCHEMA_DIR),
        run_id="testrun",
        results_dir=tmp_path,
        gap_seconds=0.0,
        connect_every=2,
        sleep=lambda _seconds: None,
        measure_connect=connect_sample,
        snapshot=lambda: {"cpu_percent": 10.0, "available_memory_mb": 2000.0},
    )


def ledger_rows(ledger: Path) -> list[dict[str, str]]:
    with ledger.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


# ---- billing rules --------------------------------------------------------------------------------


def reserved_call(
    ledger: Path,
) -> tuple[spend_guard.SpendGuard, spend_guard.Reservation, spend_guard.PaidCall]:
    guard = make_guard(ledger)
    reservation = guard.reserve(spend_guard.VENDOR_VERTEX, MODEL, {spend_guard.UNIT_INPUT_TOKENS: 100})
    return guard, reservation, spend_guard.PaidCall(reservation)


def test_a_200_with_usage_is_billed_at_actual_usage(tmp_path: Path) -> None:
    _, _, call = reserved_call(tmp_path / "l.csv")
    capture = StreamCapture(status_code=200, usage_metadata=usage_with(prompt=8000, cached=0, output=150))
    outcome = record_outcome(call, capture, MODEL)
    assert outcome.kind == KIND_ACTUAL
    assert outcome.cost_inr == Decimal("0.301732")


def test_a_non_200_is_not_billed(tmp_path: Path) -> None:
    _, _, call = reserved_call(tmp_path / "l.csv")
    outcome = record_outcome(call, StreamCapture(status_code=403, error_text="denied"), MODEL)
    assert outcome.kind == KIND_NOT_BILLED
    assert outcome.cost_inr == Decimal(0)


@pytest.mark.parametrize(
    "capture",
    [
        StreamCapture(status_code=200, exception="ReadTimeout: stalled", usage_metadata=usage_with()),
        StreamCapture(status_code=200, error_text="stream failed", usage_metadata=usage_with()),
        StreamCapture(status_code=200, usage_metadata=None),
        StreamCapture(status_code=None, exception="ConnectError: no route"),
        StreamCapture(status_code=200, usage_metadata={"candidatesTokenCount": 5}),
    ],
)
def test_an_uncertain_call_keeps_the_worst_case(tmp_path: Path, capture: StreamCapture) -> None:
    _, _, call = reserved_call(tmp_path / "l.csv")
    assert record_outcome(call, capture, MODEL).kind == KIND_WORST_CASE


# ---- cache modes ------------------------------------------------------------------------------


def turns(count: int) -> list[Any]:
    return benchmark.build_turn_plan(count)


def test_no_cache_mode_salts_every_request_differently(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    result = benchmark._new_result(h, MODEL, benchmark.MODE_NO_CACHE)
    benchmark.run_no_cache(h, result, turns(3))
    first_lines = [
        body["systemInstruction"]["parts"][0]["text"].splitlines()[0] for body in vertex.streamed_bodies()
    ]
    assert len(set(first_lines)) == 3
    assert all(line.startswith("[cache-salt nocache-") for line in first_lines)


def test_implicit_mode_sends_an_identical_prefix(tmp_path: Path) -> None:
    vertex = FakeVertex(cached=7000)
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    result = benchmark._new_result(h, MODEL, benchmark.MODE_IMPLICIT)
    benchmark.run_implicit(h, result, turns(3))
    prefixes = {body["systemInstruction"]["parts"][0]["text"] for body in vertex.streamed_bodies()}
    assert len(prefixes) == 1
    assert next(iter(prefixes)).startswith(f"[cache-salt implicit-testrun-{MODEL}]")


def test_explicit_mode_references_the_cache_and_deletes_it(tmp_path: Path) -> None:
    vertex = FakeVertex(cached=8000)
    ledger = tmp_path / "l.csv"
    h = make_harness(tmp_path, vertex, make_guard(ledger))
    result = benchmark._new_result(h, MODEL, benchmark.MODE_EXPLICIT)
    benchmark.run_explicit(h, result, turns(2))

    bodies = vertex.streamed_bodies()
    assert len(bodies) == 2
    for body in bodies:
        assert body["cachedContent"].endswith("/cachedContents/42")
        assert "systemInstruction" not in body
    assert [request.method for request in vertex.requests].count("DELETE") == 1
    assert result.cache_note == "cache deleted"
    notes = [row["note"] for row in ledger_rows(ledger)]
    assert any("explicit cache storage" in note for note in notes)
    assert any("explicit cache create" in note for note in notes)
    statuses = [row["status"] for row in ledger_rows(ledger) if row["status"] != "RESERVED"]
    assert all(status == "SETTLED" for status in statuses)
    assert h.guard.totals().open_reservations == 0


def test_explicit_mode_deletes_the_cache_even_when_a_spend_stop_ends_the_run(tmp_path: Path) -> None:
    model = "gemini-3.5-flash"
    prefix = compile_prompt_prefix(salt=f"explicit-testrun-{model}")
    upper_bound = spend_guard.gemini_prompt_token_upper_bound(prefix)
    card = spend_guard.GEMINI_PRICES.card(spend_guard.VENDOR_VERTEX, model)
    # Enough to reserve the cache storage and creation, but not the first turn after them.
    limit = card.cost_inr({spend_guard.UNIT_CACHE_STORAGE_TOKEN_HOURS: Decimal(upper_bound) / 2})
    limit += card.cost_inr({spend_guard.UNIT_INPUT_TOKENS: upper_bound}) + Decimal("0.5")

    vertex = FakeVertex()
    ledger = tmp_path / "l.csv"
    guard = make_guard(ledger, limit=str(limit))
    h = make_harness(tmp_path, vertex, guard)
    result = benchmark._new_result(h, model, benchmark.MODE_EXPLICIT)
    with pytest.raises(spend_guard.SpendLimitExceeded):
        benchmark.run_explicit(h, result, turns(50))
    assert vertex.streamed_bodies() == []
    assert [request.method for request in vertex.requests].count("DELETE") == 1
    assert guard.totals().open_reservations == 0


def test_a_failed_cache_create_runs_no_turns_and_bills_nothing(tmp_path: Path) -> None:
    vertex = FakeVertex(create_status=400)
    guard = make_guard(tmp_path / "l.csv")
    h = make_harness(tmp_path, vertex, guard)
    result = benchmark._new_result(h, MODEL, benchmark.MODE_EXPLICIT)
    benchmark.run_explicit(h, result, turns(3))
    assert vertex.streamed_bodies() == []
    assert result.stopped_reason is not None
    assert "cache refused" in result.stopped_reason
    assert guard.totals().phase_total_inr == Decimal(0)


def test_a_create_that_times_out_keeps_the_worst_case_and_the_run_goes_on(tmp_path: Path) -> None:
    vertex = FakeVertex(create_times_out=True)
    ledger = tmp_path / "l.csv"
    h = make_harness(tmp_path, vertex, make_guard(ledger))
    summaries, stopped = benchmark.run_benchmark(
        h, [MODEL], [benchmark.MODE_EXPLICIT, benchmark.MODE_NO_CACHE], 1
    )
    assert stopped is None
    assert summaries[0]["n_attempted"] == 0
    assert "cache create did not finish" in summaries[0]["stopped_reason"]
    assert "found 1 leftover" in summaries[0]["cache_note"]
    assert summaries[1]["n_ok"] == 1
    # The leftover was found by its unique display name and deleted.
    deletes = [request for request in vertex.requests if request.method == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0].url.path.endswith("/cachedContents/77")
    statuses = [row["status"] for row in ledger_rows(ledger)]
    assert statuses.count("SETTLED_WORST_CASE") == 2
    assert h.guard.totals().open_reservations == 0


def test_only_the_cache_with_this_runs_display_name_is_removed(tmp_path: Path) -> None:
    vertex = FakeVertex(create_times_out=True)
    vertex.leftovers.append(
        {"name": f"projects/{PROJECT}/locations/asia-south1/cachedContents/5", "displayName": "someone-else"}
    )
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_EXPLICIT], 1)
    deletes = [request.url.path for request in vertex.requests if request.method == "DELETE"]
    assert len(deletes) == 1
    assert deletes[0].endswith("/cachedContents/77")


def test_cache_create_uses_a_run_specific_display_name(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    result = benchmark._new_result(h, MODEL, benchmark.MODE_EXPLICIT)
    benchmark.run_explicit(h, result, turns(1))
    create = next(r for r in vertex.requests if r.method == "POST" and r.url.path.endswith("/cachedContents"))
    assert json.loads(create.content)["displayName"] == f"s2-testrun-{MODEL}"


def test_a_failed_delete_keeps_the_full_storage_estimate(tmp_path: Path) -> None:
    vertex = FakeVertex(delete_status=500)
    ledger = tmp_path / "l.csv"
    h = make_harness(tmp_path, vertex, make_guard(ledger))
    result = benchmark._new_result(h, MODEL, benchmark.MODE_EXPLICIT)
    benchmark.run_explicit(h, result, turns(1))
    assert result.cache_note is not None
    assert "500" in result.cache_note
    assert any(row["status"] == "SETTLED_WORST_CASE" for row in ledger_rows(ledger))


# ---- the run loop ------------------------------------------------------------------------------


def test_a_run_writes_turn_records_and_settles_every_reservation(tmp_path: Path) -> None:
    vertex = FakeVertex()
    ledger = tmp_path / "l.csv"
    h = make_harness(tmp_path, vertex, make_guard(ledger))
    summaries, stopped = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 4)
    assert stopped is None

    lines = (tmp_path / f"turns-testrun-{MODEL}-no_cache.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 4
    record = json.loads(lines[0])
    assert record["ok"] is True
    assert record["header_compliant"] is True
    assert record["traffic_type"] == "ON_DEMAND"
    assert record["prompt_tokens"] == 8000
    assert record["ttft_ms"] is not None
    assert record["billing"] == KIND_ACTUAL

    assert summaries[0]["n_ok"] == 4
    assert summaries[0]["header_compliance_rate"] == 1.0
    assert summaries[0]["stages"]["ttft_ms"]["measured_from_this_computer"]["n"] == 4
    assert h.guard.totals().open_reservations == 0
    assert sum(1 for row in ledger_rows(ledger) if row["status"] == "SETTLED") == 4


def test_the_summary_file_holds_primary_and_secondary_latency(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 4)
    payload = json.loads((tmp_path / "summary-testrun.json").read_text(encoding="utf-8"))
    assert payload["concurrency"] == 1
    assert payload["one_round_trip_ms"] == 20.0
    assert payload["connect_time"]["n_attempted"] == 2
    stage = payload["modes"][0]["stages"]["ttft_ms"]
    assert set(stage) == {"measured_from_this_computer", "server_side_estimate"}


def test_nothing_written_contains_the_project_id_or_the_token(tmp_path: Path) -> None:
    vertex = FakeVertex(status=403)
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 2)
    for path in tmp_path.iterdir():
        text = path.read_text(encoding="utf-8")
        assert PROJECT not in text, path.name
        assert "fake-access-token" not in text, path.name


def test_consecutive_failures_stop_the_mode(tmp_path: Path) -> None:
    vertex = FakeVertex(status=500)
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    summaries, stopped = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 50)
    assert stopped is None
    assert summaries[0]["n_attempted"] == 5
    assert summaries[0]["n_ok"] == 0
    assert "consecutive failed" in summaries[0]["stopped_reason"]
    assert summaries[0]["status_codes"] == {"500": 5}


def test_429s_are_measured_for_longer_and_then_capped(tmp_path: Path) -> None:
    vertex = FakeVertex(status=429)
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    summaries, stopped = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 60)
    assert stopped is None
    assert summaries[0]["n_attempted"] == 30
    assert summaries[0]["status_codes"] == {"429": 30}
    assert summaries[0]["http_429_rate"] == 1.0
    assert "429" in summaries[0]["stopped_reason"]
    assert h.guard.totals().phase_total_inr == Decimal(0)


def test_a_429_is_not_retried_and_the_next_turn_goes_on(tmp_path: Path) -> None:
    responses = iter([429, 200, 429, 200])

    class Flaky(FakeVertex):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.status = next(responses)
            return super().__call__(request)

    vertex = Flaky()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    summaries, _ = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 4)
    assert len(vertex.requests) == 4
    assert summaries[0]["n_attempted"] == 4
    assert summaries[0]["n_ok"] == 2
    assert summaries[0]["http_429_rate"] == 0.5


def test_every_turn_record_carries_a_machine_snapshot(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 3)
    lines = (tmp_path / f"turns-testrun-{MODEL}-no_cache.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    for line in lines:
        assert json.loads(line)["machine"] == {"cpu_percent": 10.0, "available_memory_mb": 2000.0}


def test_noisy_stretches_are_flagged_and_no_turn_is_dropped(tmp_path: Path) -> None:
    quiet = {"cpu_percent": 10.0, "available_memory_mb": 2000.0}
    busy = {"cpu_percent": 90.0, "available_memory_mb": 2000.0}
    short_of_memory = {"cpu_percent": 10.0, "available_memory_mb": 300.0}
    readings = iter(
        [quiet, quiet, busy, quiet, busy, quiet, quiet, quiet, quiet, quiet, short_of_memory, quiet]
    )
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    h.snapshot = lambda: next(readings)
    summaries, _ = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 11)
    summary = summaries[0]
    assert summary["n_ok"] == 11
    machine = summary["machine"]
    assert machine["noisy_turns"] == 3
    assert [(s["first_turn_index"], s["last_turn_index"]) for s in machine["stretches"]] == [(1, 3), (9, 9)]
    assert machine["ttft_ms_on_quiet_turns"]["n"] == 8
    assert machine["ttft_ms_on_noisy_turns"]["n"] == 3
    assert summary["stages"]["ttft_ms"]["measured_from_this_computer"]["n"] == 11


def test_explicit_cache_costs_are_in_the_summary(tmp_path: Path) -> None:
    vertex = FakeVertex(cached=8000)
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    summaries, _ = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_EXPLICIT], 2)
    costs = summaries[0]["cache_costs"]
    assert costs["cached_token_count"] == 8000
    assert costs["delete_status"] == 200
    assert Decimal(costs["create_inr"]) > 0
    assert Decimal(costs["storage_inr"]) >= 0
    assert summaries[0]["cache_note"] == "cache deleted"
    assert summaries[0]["cache_hit_split"]["turns_with_cached_tokens"] == 2


def test_an_unexpected_error_still_writes_the_summary(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))

    class FailsOnThird:
        calls = 0

        def token(self) -> str:
            FailsOnThird.calls += 1
            if FailsOnThird.calls == 3:
                raise ConnectionError("token refresh failed for projects/synthetic-project")
            return "fake-access-token"

    h.tokens = FailsOnThird()
    summaries, stopped = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 10)
    assert stopped is not None
    assert "ConnectionError" in stopped
    assert PROJECT not in stopped
    assert summaries[0]["n_attempted"] == 2
    assert (tmp_path / "summary-testrun.json").exists()


def test_the_summary_breaks_down_language_intent_and_native_script(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    summaries, _ = benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 25)
    summary = summaries[0]
    assert set(summary["by_language_mode"]) == {"en-IN", "hi-IN", "hinglish", "te-IN", "tenglish"}
    assert set(summary["by_intent"]) == {"hours", "policy", "price", "small_talk", "unknown"}
    assert summary["by_intent"]["unknown"]["status_as_expected_rate"] == 0.0
    # The fake always answers in English, so no language mode reports native script.
    assert summary["speech_native_script_rate"]["te-IN"] == 0.0
    assert summary["finish_reasons"] == {"STOP": 25}


def test_a_spend_stop_ends_the_run_and_keeps_partial_results(tmp_path: Path) -> None:
    vertex = FakeVertex()
    guard = make_guard(tmp_path / "l.csv", limit="20")
    h = make_harness(tmp_path, vertex, guard)
    summaries, stopped = benchmark.run_benchmark(h, ["gemini-3.5-flash"], [benchmark.MODE_NO_CACHE], 200)
    assert stopped is not None
    assert "SpendLimitExceeded" in stopped
    assert 0 < summaries[0]["n_attempted"] < 200
    assert guard.totals().spike_total_inr <= Decimal(20)
    assert (tmp_path / "summary-testrun.json").exists()


def test_no_request_asks_for_thoughts_a_schema_or_another_consumption_option(tmp_path: Path) -> None:
    vertex = FakeVertex()
    h = make_harness(tmp_path, vertex, make_guard(tmp_path / "l.csv"))
    benchmark.run_benchmark(h, [MODEL], [benchmark.MODE_NO_CACHE], 2)
    for request in vertex.requests:
        assert "x-vertex-ai-llm-request-type" not in {name.lower() for name in request.headers}
    for body in vertex.streamed_bodies():
        text = json.dumps(body)
        assert "includeThoughts" not in text
        assert "responseSchema" not in text
        assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}


# ---- eligibility and gates --------------------------------------------------------------------


def write_probe(folder: Path, statuses: dict[str, int]) -> None:
    records = [{"model": model, "status_code": status} for model, status in statuses.items()]
    (folder / "probe-20261108T000000Z.json").write_text(json.dumps({"records": records}), encoding="utf-8")


def test_a_refused_model_is_skipped(tmp_path: Path) -> None:
    write_probe(tmp_path, {"gemini-3.5-flash-lite": 200, "gemini-3.5-flash": 403, "gemini-2.5-flash": 404})
    allowed, skipped = benchmark.eligible_models(MODELS, tmp_path)
    assert allowed == ["gemini-3.5-flash-lite"]
    assert len(skipped) == 2
    assert "403" in skipped[0]


def test_without_a_probe_nothing_is_eligible(tmp_path: Path) -> None:
    allowed, skipped = benchmark.eligible_models(MODELS, tmp_path)
    assert allowed == []
    assert "probe" in skipped[0]


def test_the_latest_probe_wins(tmp_path: Path) -> None:
    write_probe(tmp_path, {MODEL: 403})
    records = [{"model": MODEL, "status_code": 200}]
    (tmp_path / "probe-20261109T000000Z.json").write_text(json.dumps({"records": records}), encoding="utf-8")
    assert benchmark.eligible_models([MODEL], tmp_path)[0] == [MODEL]


def test_projected_cost_is_within_the_s2_limit_for_the_planned_run() -> None:
    projected = benchmark.projected_cost_inr(MODELS, benchmark.CACHE_MODES, 200)
    assert Decimal(300) < projected < Decimal(800)


def test_benchmark_without_confirmation_spends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(benchmark, "eligible_models", lambda _requested: ([MODEL], []))
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", str(tmp_path / "ledger.csv"))

    def fail_if_called(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("no client may be built without --confirm-spend")

    monkeypatch.setattr(benchmark, "new_http_client", fail_if_called)
    assert benchmark.main(["--models", MODEL, "--turns", "2"]) == 2
    assert "Nothing was called" in capsys.readouterr().out
    assert not (tmp_path / "ledger.csv").exists()


def test_the_run_refuses_when_the_projection_exceeds_the_remaining_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ledger = tmp_path / "ledger.csv"
    guard = spend_guard.SpendGuard(
        spike="S2",
        spike_limit_inr=Decimal("800"),
        price_book=PriceBookWithTestRupee(),
        ledger_path=ledger,
    )
    reservation = guard.reserve("test-vendor", "test-model", {"units": 790})
    guard.settle(reservation, {"units": 790})

    monkeypatch.setattr(benchmark, "eligible_models", lambda _requested: ([MODEL], []))
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", str(ledger))

    def fail_if_called(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("no client may be built when the budget is short")

    monkeypatch.setattr(benchmark, "new_http_client", fail_if_called)
    assert benchmark.main(["--models", MODEL, "--turns", "200", "--confirm-spend"]) == 1
    assert "Refusing to start" in capsys.readouterr().out


def PriceBookWithTestRupee() -> spend_guard.PriceBook:
    return spend_guard.PriceBook(
        [
            spend_guard.PriceCard(
                vendor="test-vendor",
                model="test-model",
                currency="INR",
                per_unit={"units": Decimal(1)},
                source="test",
            )
        ]
    )


def test_dry_run_makes_no_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AROHHA_SPEND_LEDGER", str(tmp_path / "ledger.csv"))

    def fail_if_called(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a dry run must not build a client")

    monkeypatch.setattr(benchmark, "new_http_client", fail_if_called)
    assert benchmark.main(["--dry-run", "--turns", "2"]) == 0
    assert "projected spend" in capsys.readouterr().out


# ---- the probe ----------------------------------------------------------------------------------


def run_probe_model(tmp_path: Path, vertex: FakeVertex, model: str) -> dict[str, Any]:
    guard = make_guard(tmp_path / "l.csv")
    config = VertexConfig(project_id=PROJECT, location="asia-south1", credentials_path=tmp_path / "sa.json")
    with httpx.Client(transport=httpx.MockTransport(vertex)) as client:
        return probe.probe_model(
            model,
            client=client,
            config=config,
            tokens=FakeTokens(),
            guard=guard,
            validator=HeaderValidator(SCHEMA_DIR),
        )


def test_probe_records_status_traffic_type_and_cost(tmp_path: Path) -> None:
    vertex = FakeVertex()
    record = run_probe_model(tmp_path, vertex, MODEL)
    assert record["status_code"] == 200
    assert record["traffic_type"] == "ON_DEMAND"
    assert record["billing"]["outcome"] == KIND_ACTUAL
    assert record["usage_metadata"]["promptTokenCount"] == 8000
    assert len(record["raw_stream_events"]) == 2
    assert len(vertex.requests) == 1


def test_probe_records_a_refusal_with_its_error_text_and_no_charge(tmp_path: Path) -> None:
    vertex = FakeVertex(status=403)
    record = run_probe_model(tmp_path, vertex, MODEL)
    assert record["status_code"] == 403
    assert "refused" in record["error_text"]
    assert record["billing"]["outcome"] == KIND_NOT_BILLED
    assert len(vertex.requests) == 1


def test_probe_uses_each_models_own_thinking_control(tmp_path: Path) -> None:
    vertex = FakeVertex()
    run_probe_model(tmp_path, vertex, "gemini-2.5-flash")
    run_probe_model(tmp_path, vertex, "gemini-3.5-flash")
    bodies = vertex.streamed_bodies()
    assert bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    assert bodies[1]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}


def test_probe_salts_its_prefix(tmp_path: Path) -> None:
    vertex = FakeVertex()
    run_probe_model(tmp_path, vertex, MODEL)
    assert vertex.streamed_bodies()[0]["systemInstruction"]["parts"][0]["text"].startswith(
        "[cache-salt probe-"
    )


def test_probe_refuses_to_run_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "probe-20261108T000000Z.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(probe, "RESULTS_DIR", tmp_path)

    def fail_if_called(_path: Path) -> None:
        raise AssertionError("no configuration should be loaded when refusing")

    monkeypatch.setattr(probe, "load_vertex_config", fail_if_called)
    assert probe.main([]) == 2
    assert "already exist" in capsys.readouterr().out


def test_location_hints_pick_out_only_relevant_headers() -> None:
    headers = {
        "server": "scaffolding",
        "x-goog-foo": "1",
        "x-goog-request-id": "abc",
        "x-served-by": "a",
        "date": "today",
        "via": "b",
    }
    assert set(probe.location_indicator_headers(headers)) == {"x-goog-foo", "x-served-by", "via"}


def test_console_output_survives_telugu_on_a_legacy_code_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Part 1 probe crashed printing Telugu to a cp1252 console after writing its results."""
    legacy = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", legacy)
    use_utf8_console()
    print("రూట్ కెనాల్")
    legacy.flush()
    assert legacy.buffer.getvalue().decode("utf-8").strip() == "రూట్ కెనాల్"


def test_console_setup_tolerates_a_stream_without_reconfigure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdout", object())
    use_utf8_console()
