"""The P0-S2 probe: exactly one streaming call per model against asia-south1.

It settles what the vendor check could not verify: whether each model accepts an on-demand request in
`asia-south1`, and what `usageMetadata.trafficType` the response reports.

There are no retries and no fallbacks of any kind. A refusal is recorded and reported, and the model is
skipped. Existing probe results make this script refuse to run again without `--force`, so a second run
cannot spend money by accident.

The one call per model uses the real benchmark request (the compiled prefix with the header protocol and a
synthetic Telugu question), so it also proves the request shape and reports the prefix's real token count.
The prefix is salted, so the probe cannot warm any cache the benchmark will use.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import httpx
from fact_graph import DEFAULT_CATALOG_ITEMS, compile_prompt_prefix
from header_check import HeaderValidator
from s2_billing import record_outcome
from s2_config import (
    INFERENCE_HOST,
    LOCATION,
    MODELS,
    PROBE_MAX_OUTPUT_TOKENS,
    RESULTS_DIR,
    S2_DIR,
    SCHEMA_DIR,
    SPIKE_LIMIT_INR,
    SPIKE_NAME,
    spend_guard,
    use_utf8_console,
)
from turn_metrics import analyze_capture
from vertex_client import (
    Redactor,
    ServiceAccountTokens,
    TokenSource,
    VertexConfig,
    build_request_body,
    find_env_file,
    generation_config_for,
    load_vertex_config,
    model_url,
    new_http_client,
    stream_generate,
)

#: Telugu for "What is the price of root canal treatment?" Synthetic.
PROBE_QUESTION: Final = "రూట్ కెనాల్ చికిత్స ధర ఎంత?"

_LOCATION_HINTS: Final = (
    "location",
    "region",
    "zone",
    "x-goog",
    "x-vertex",
    "x-served",
    "via",
    "server-timing",
)
#: Matches a hint but says nothing about where the request was served.
_NOT_LOCATION: Final = frozenset({"x-goog-request-id"})
_LIBRARIES: Final = ("httpx", "httpcore", "google-auth", "jsonschema", "referencing")


def location_indicator_headers(headers: dict[str, str]) -> dict[str, str]:
    """Response headers whose names could indicate where the request was served."""
    return {
        name: value
        for name, value in headers.items()
        if name.lower() not in _NOT_LOCATION and any(hint in name.lower() for hint in _LOCATION_HINTS)
    }


def library_versions() -> dict[str, str]:
    """Versions of the libraries that shape the measurement."""
    versions: dict[str, str] = {}
    for name in _LIBRARIES:
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def probe_model(
    model: str,
    *,
    client: httpx.Client,
    config: VertexConfig,
    tokens: TokenSource,
    guard: spend_guard.SpendGuard,
    validator: HeaderValidator,
) -> dict[str, Any]:
    """Make the single probe call for one model and return its full record, not yet redacted."""
    system_text = compile_prompt_prefix(salt=f"probe-{secrets.token_hex(8)}")
    contents = [{"role": "user", "parts": [{"text": PROBE_QUESTION}]}]
    generation_config = generation_config_for(model, PROBE_MAX_OUTPUT_TOKENS)
    body = build_request_body(contents, generation_config, system_text=system_text)
    worst_case = spend_guard.gemini_worst_case_units(
        spend_guard.gemini_prompt_token_upper_bound(system_text, PROBE_QUESTION), PROBE_MAX_OUTPUT_TOKENS
    )
    # Fetched before the call is authorized, so an authentication failure cannot be recorded as spending.
    access_token = tokens.token()
    with guard.paid_call(spend_guard.VENDOR_VERTEX, model, worst_case, note=f"probe {model}") as call:
        capture = stream_generate(
            client, model_url(config.project_id, model), access_token, body, keep_raw_events=True
        )
        billing = record_outcome(call, capture, model)
        reserved_inr = call.reservation.estimate_inr
    metrics = analyze_capture(capture, validator)
    usage = capture.usage_metadata or {}
    return {
        "model": model,
        "time_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "request": {
            "host": INFERENCE_HOST,
            "path": (
                f"/v1/projects/<project-id>/locations/{LOCATION}/publishers/google/models/"
                f"{model}:streamGenerateContent?alt=sse"
            ),
            "generation_config": generation_config,
            "user_text": PROBE_QUESTION,
            "system_instruction_chars": len(system_text),
            "system_instruction_utf8_bytes": len(system_text.encode("utf-8")),
            "catalog_items": DEFAULT_CATALOG_ITEMS,
            "retries": "none",
        },
        "status_code": capture.status_code,
        "exception": capture.exception,
        "error_text": capture.error_text,
        "traffic_type": usage.get("trafficType"),
        "usage_metadata": capture.usage_metadata,
        "finish_reason": capture.finish_reason,
        "model_version": capture.model_version,
        "response_id": capture.response_id,
        "prompt_feedback": capture.prompt_feedback,
        "response_headers": capture.response_headers,
        "location_indicator_headers": location_indicator_headers(capture.response_headers),
        "response_text": capture.text,
        "timings_ms_not_a_benchmark": {
            "ttft": metrics.ttft_ms,
            "header": metrics.header_ms,
            "first_clause": metrics.first_clause_ms,
            "new_connection": capture.new_connection_ms,
        },
        "header": {
            "line": metrics.header_line,
            "compliant": metrics.header.compliant if metrics.header else False,
            "within_512_bytes": metrics.header.within_512_bytes if metrics.header else None,
            "errors": list(metrics.header.errors) if metrics.header else ["no newline in the response"],
        },
        "first_clause_text": metrics.first_clause_text,
        "billing": {
            "outcome": billing.kind,
            "reason": billing.reason,
            "reserved_inr": str(reserved_inr),
            "cost_inr": str(billing.cost_inr) if billing.cost_inr is not None else None,
        },
        "raw_stream_events": capture.raw_events,
    }


def _print_summary(records: list[dict[str, Any]], totals: spend_guard.Totals) -> None:
    for record in records:
        print(f"--- {record['model']}")
        for key in (
            "status_code",
            "traffic_type",
            "exception",
            "error_text",
            "finish_reason",
            "model_version",
            "usage_metadata",
            "location_indicator_headers",
            "billing",
            "header",
            "first_clause_text",
            "timings_ms_not_a_benchmark",
        ):
            print(f"{key}: {json.dumps(record[key], ensure_ascii=False)}")
    print(
        f"ledger: phase_total_inr={totals.phase_total_inr} spike_total_inr={totals.spike_total_inr} "
        f"open_reservations={totals.open_reservations}"
    )


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Probe each model once against asia-south1.")
    parser.add_argument("--env-file", type=Path, default=None, help="path to .env.local")
    parser.add_argument("--force", action="store_true", help="run even though probe results already exist")
    args = parser.parse_args(argv)

    existing = sorted(RESULTS_DIR.glob("probe-*.json"))
    if existing and not args.force:
        print(f"Probe results already exist ({existing[-1].name}). Nothing was called. Use --force to rerun.")
        return 2

    env_file: Path = args.env_file if args.env_file is not None else find_env_file(S2_DIR)
    config = load_vertex_config(env_file)
    tokens = ServiceAccountTokens(config.credentials_path)
    redactor = Redactor(config.project_id, tokens.client_email)
    guard = spend_guard.SpendGuard(
        spike=SPIKE_NAME,
        spike_limit_inr=SPIKE_LIMIT_INR,
        price_book=spend_guard.GEMINI_PRICES,
    )
    validator = HeaderValidator(SCHEMA_DIR)

    records: list[dict[str, Any]] = []
    with new_http_client() as client:
        for model in MODELS:
            record = probe_model(
                model,
                client=client,
                config=config,
                tokens=tokens,
                guard=guard,
                validator=validator,
            )
            records.append(redactor.deep(record))

    result = {
        "probe_time_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "note": (
            "Unedited apart from redaction: the project ID, project number, service-account email and "
            "bearer tokens are replaced by placeholders. No retries were made."
        ),
        "library_versions": library_versions(),
        "concurrency": 1,
        "records": records,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_DIR / f"probe-{stamp}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_summary(records, guard.totals())
    print(f"written to {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
