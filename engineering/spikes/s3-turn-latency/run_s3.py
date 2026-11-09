"""The P0-S3 measurement: end of caller speech to first spoken clause, with real vendors, one turn at a time.

Spends real money, so it does nothing unless `--confirm-spend` is given. `--dry-run` prints the plan and the
projected cost and makes no network call. Each configuration streams the same synthetic caller audio in real
time.

Models take turns within one stream of turns (`--llm-models` alternate turn by turn), so a difference between
them cannot be an artefact of the two running in different time windows, as in the S2 benchmark. Implicit
caching is the default.

    uv run --isolated --no-project --python 3.12 --with httpx --with jsonschema --with referencing
        --with psutil --with google-auth --with requests --with "aiohttp==3.14.5" --with "pipecat-ai==1.15.0"
        python engineering/spikes/s3-turn-latency/run_s3.py --env-file "<path to .env.local>"
        --stop-secs 0.2 0.15 0.1 --asr-models saaras:v3-realtime --tts-vendors sarvam
        --llm-models gemini-3.5-flash-lite gemini-3.5-flash --header-styles full
        --turns 101 --confirm-spend

Every setting listed more than once multiplies the number of runs, so the plan changes one factor at a time:
the run above covers the VAD `stop_secs` values, then one more run each with `--stop-secs 0.2` and one change
(`--asr-models saaras:v4`, `--tts-vendors cartesia`, or `--header-styles claims_only`). Crossing every setting
is far over the S3 limit, and the script refuses to start a run whose projection exceeds the remaining budget.

`AROHHA_SPEND_LEDGER` must point at the shared ledger (s3_pricing). The first turn of every configuration is a
warm-up: it is recorded and paid for but left out of the percentiles, because it opens the connections.
Everything is written as it finishes, so an interrupted run keeps what it measured.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from decimal import Decimal
from itertools import product
from pathlib import Path
from time import perf_counter
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import connect_time
import httpx
from caller_clips import prepare_clip
from fact_graph import DEFAULT_CATALOG_ITEMS
from harness_wiring import build_asr_opener, fetch_cartesia_voices, load_vendor_keys, load_vertex
from header_check import HeaderValidator
from llm_stream import MODE_EXPLICIT, MODE_IMPLICIT, GeminiStreamer, PromptSource, new_warm_http_client
from prompt_variants import HEADER_STYLE_FULL, HEADER_STYLES, compile_s3_prefix
from realtime_clock import FramePacer, windows_timer_resolution
from s3_config import (
    ASR_REALTIME_MODELS,
    LLM_MODELS,
    RESULTS_DIR,
    SCHEMA_DIR,
    SPIKE_LIMIT_INR,
    TTS_MODEL_CARTESIA,
    TTS_MODEL_SARVAM,
    VENDOR_HOSTS,
    spend_guard,
    use_utf8_console,
)
from s3_pricing import (
    UNIT_AUDIO_SECONDS,
    UNIT_CHARACTERS,
    VENDOR_CARTESIA,
    VENDOR_SARVAM,
    build_guard,
    build_price_book,
)
from s3_report import median_round_trip_ms, render_table, summarize_configuration
from synthetic_call import (
    ScheduledTurn,
    build_compiled_maps,
    build_session_facts,
    language_for,
    plan_turns,
)
from tts_clients import CartesiaTts, SarvamTts, TtsClient
from turn_detection import OracleDetector, SileroSmartTurnDetector, SileroVadOnlyDetector
from turn_runner import InterleavedRun, RunConfig, RunServices, TurnRunner, run_interleaved
from vertex_client import (
    Redactor,
    create_cached_content,
    delete_cached_content,
)
from ws_transport import AiohttpConnector

DETECTOR_SILERO: Final = "silero_smart_turn_v3"
DETECTOR_VAD_ONLY: Final = "silero_vad_only"
DETECTOR_ORACLE: Final = "oracle_fixed_silence"

_PROJECTED_AUDIO_SECONDS_PER_TURN: Final = 6.0
_PROJECTED_PROMPT_TOKENS: Final = 8_000
_PROJECTED_OUTPUT_TOKENS: Final = 150
_PROJECTED_TTS_CHARACTERS: Final = 120


def tts_vendor_model(vendor: str) -> str:
    return TTS_MODEL_SARVAM if vendor == VENDOR_SARVAM else TTS_MODEL_CARTESIA


def build_groups(
    stop_secs: Sequence[float],
    asr_models: Sequence[str],
    tts_vendors: Sequence[str],
    llm_models: Sequence[str],
    header_styles: Sequence[str],
    cache_mode: str,
    *,
    detector: str,
    asr_endpoint: str,
    asr_chunk_ms: int,
) -> list[list[RunConfig]]:
    """The cross product of the settings. Each group holds the LLM models that alternate within one run."""
    groups: list[list[RunConfig]] = []
    for stop, asr_model, tts_vendor, header_style in product(
        stop_secs, asr_models, tts_vendors, header_styles
    ):
        group: list[RunConfig] = []
        for llm_model in llm_models:
            config_id = (
                f"stop{int(stop * 1000)}ms-{asr_model.replace(':', '_')}-{tts_vendor}-{llm_model}-"
                f"{cache_mode}-header_{header_style}-chunk{asr_chunk_ms}ms-{asr_endpoint}-{detector}"
            )
            group.append(
                RunConfig(
                    config_id=config_id,
                    detector=detector,
                    vad_stop_secs=stop,
                    asr_endpoint=asr_endpoint,
                    asr_model=asr_model,
                    asr_chunk_ms=asr_chunk_ms,
                    llm_model=llm_model,
                    cache_mode=cache_mode,
                    tts_vendor=tts_vendor,
                    header_style=header_style,
                )
            )
        groups.append(group)
    return groups


def projected_cost_inr(configs: Iterable[RunConfig], turns: int, cache_mode: str) -> Decimal:
    """A planning figure from list prices and typical usage per turn. The ledger holds the real amounts."""
    book = build_price_book()
    total = Decimal(0)
    prompt_unit = (
        spend_guard.UNIT_CACHED_INPUT_TOKENS
        if cache_mode in (MODE_IMPLICIT, MODE_EXPLICIT)
        else spend_guard.UNIT_INPUT_TOKENS
    )
    for config in configs:
        tts_units = {UNIT_CHARACTERS: _PROJECTED_TTS_CHARACTERS}
        asr = book.card(VENDOR_SARVAM, config.asr_model).cost_inr(
            {UNIT_AUDIO_SECONDS: _PROJECTED_AUDIO_SECONDS_PER_TURN}
        )
        tts = book.card(config.tts_vendor, tts_vendor_model(config.tts_vendor)).cost_inr(tts_units)
        llm = book.card(spend_guard.VENDOR_VERTEX, config.llm_model).cost_inr(
            {prompt_unit: _PROJECTED_PROMPT_TOKENS, spend_guard.UNIT_OUTPUT_TOKENS: _PROJECTED_OUTPUT_TOKENS}
        )
        total += (asr + tts + llm) * turns
    return total


def _schedule(
    turns: int, warmup: int, guard: spend_guard.SpendGuard, client: httpx.Client, key: str
) -> list[ScheduledTurn]:
    """The turn plan with its caller audio, generating any clip not already on disk."""
    plan = plan_turns(turns)
    scheduled: list[ScheduledTurn] = []
    for index, turn in enumerate(plan):
        language = language_for(turn)
        clip = prepare_clip(turn.user_text, language, client=client, api_key=key, guard=guard)
        scheduled.append(ScheduledTurn(turn=turn, language=language, clip=clip, warmup=index < warmup))
    return scheduled


def _make_detector(name: str, stop_secs: float) -> Any:
    if name == DETECTOR_SILERO:
        return SileroSmartTurnDetector(stop_secs)
    if name == DETECTOR_VAD_ONLY:
        return SileroVadOnlyDetector(stop_secs)
    if name == DETECTOR_ORACLE:
        return OracleDetector(stop_secs)
    raise ValueError(f"unknown detector {name!r}")


def _make_tts(
    vendor: str, connector: AiohttpConnector, keys: Any, voices: dict[str, str] | None
) -> TtsClient:
    if vendor == VENDOR_SARVAM:
        return SarvamTts(connector, keys.sarvam)
    if voices is None:
        raise ValueError("Cartesia voices were not loaded")
    return CartesiaTts(connector, keys.cartesia, voices)


async def run_all(
    args: argparse.Namespace, groups: list[list[RunConfig]], guard: spend_guard.SpendGuard
) -> int:
    """Run every group in turn. A group's LLM models alternate turn by turn over shared vendor sockets."""
    import aiohttp

    env_file: Path = args.env_file
    keys = load_vendor_keys(env_file)
    vertex_config, tokens, redactor = load_vertex(env_file)
    maps = build_compiled_maps(args.catalog_items)
    session_facts = build_session_facts()
    validator = HeaderValidator(SCHEMA_DIR)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    runs: list[InterleavedRun] = []
    models_per_group = len(groups[0])

    with new_warm_http_client() as http_client, httpx.Client(timeout=30.0) as rest_client:
        voices = (
            fetch_cartesia_voices(rest_client, keys.cartesia)
            if any(config.tts_vendor == VENDOR_CARTESIA for group in groups for config in group)
            else None
        )
        scheduled = _schedule(
            args.turns * models_per_group,
            args.warmup_turns * models_per_group,
            guard,
            rest_client,
            keys.sarvam,
        )
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            connector = AiohttpConnector(session)
            for group in groups:
                shape = group[0]
                detector = _make_detector(shape.detector, shape.vad_stop_secs)
                tts = _make_tts(shape.tts_vendor, connector, keys, voices)
                open_asr = build_asr_opener(
                    connector,
                    keys.sarvam,
                    endpoint=shape.asr_endpoint,
                    model=shape.asr_model,
                    chunk_ms=shape.asr_chunk_ms,
                    min_open_interval_s=args.asr_min_open_interval_s,
                )
                runners: list[TurnRunner] = []
                explicit_caches: list[str] = []
                try:
                    for config in group:
                        prompts = _prompt_source(
                            args,
                            config,
                            run_id,
                            http_client,
                            tokens,
                            vertex_config.project_id,
                            guard,
                            explicit_caches,
                        )
                        services = RunServices(
                            clock=perf_counter,
                            pacer_factory=FramePacer,
                            detector=detector,
                            open_asr=open_asr,
                            tts=tts,
                            llm=GeminiStreamer(
                                http_client, tokens, vertex_config.project_id, config.llm_model
                            ),
                            prompt_source=prompts,
                            guard=guard,
                            maps=maps,
                            session_facts=session_facts,
                            header_validator=validator,
                            redact=redactor.deep,
                        )
                        runners.append(TurnRunner(config, services))
                    run = await run_interleaved(
                        runners,
                        scheduled,
                        run_id=run_id,
                        results_dir=args.results_dir,
                        gap_seconds=args.gap_seconds,
                        connect_every=args.connect_every,
                        connect_hosts=VENDOR_HOSTS,
                        sleep=asyncio.sleep,
                    )
                finally:
                    await tts.close()
                    await detector.close()
                    for cache_name in explicit_caches:
                        _delete_explicit_cache(http_client, tokens, cache_name)
                runs.append(run)
                if run.stopped_reason is not None:
                    print(f"STOPPED: {run.stopped_reason}")
                    break
    return _write_summary(args, run_id, runs, redactor, guard)


def _prompt_source(
    args: argparse.Namespace,
    config: RunConfig,
    run_id: str,
    http_client: httpx.Client,
    tokens: Any,
    project_id: str,
    guard: spend_guard.SpendGuard,
    explicit_caches: list[str],
) -> PromptSource:
    """The prompt for one configuration, creating and remembering an explicit cache when that mode is used."""
    cache_name: str | None = None
    cache_prefix: str | None = None
    if config.cache_mode == MODE_EXPLICIT:
        cache_prefix = compile_s3_prefix(
            args.catalog_items, salt=f"explicit-{run_id}-{config.config_id}", header_style=config.header_style
        )
        cache_name = _create_explicit_cache(
            http_client, tokens, project_id, config.llm_model, cache_prefix, guard, run_id=run_id
        )
        explicit_caches.append(cache_name)
    return PromptSource(
        config.cache_mode,
        run_id,
        config.llm_model,
        catalog_items=args.catalog_items,
        cache_name=cache_name,
        cache_prefix=cache_prefix,
        header_style=config.header_style,
    )


def _create_explicit_cache(
    client: httpx.Client,
    tokens: Any,
    project_id: str,
    model: str,
    prefix: str,
    guard: spend_guard.SpendGuard,
    *,
    run_id: str,
) -> str:
    """Create an explicit cache for a configuration. Its display name lets a leftover be found and removed."""
    upper_bound = spend_guard.gemini_prompt_token_upper_bound(prefix)
    with guard.paid_call(
        spend_guard.VENDOR_VERTEX,
        model,
        {spend_guard.UNIT_INPUT_TOKENS: upper_bound},
        note=f"explicit cache {model}",
    ) as call:
        created = create_cached_content(
            client,
            tokens.token(),
            project_id,
            model,
            prefix,
            ttl_seconds=3600,
            display_name=f"arohha-s3-{run_id}-{model}",
        )
        if created.status_code != 200 or created.name is None or created.token_count is None:
            call.not_billed(f"cache create HTTP {created.status_code}")
            raise RuntimeError(f"explicit cache could not be created: HTTP {created.status_code}")
        call.actual({spend_guard.UNIT_INPUT_TOKENS: created.token_count})
    return created.name


def _delete_explicit_cache(client: httpx.Client, tokens: Any, cache_name: str) -> None:
    status = delete_cached_content(client, tokens.token(), cache_name)
    if status != 200:
        print(f"warning: explicit cache delete returned HTTP {status}; it expires with its TTL")


def _write_summary(
    args: argparse.Namespace,
    run_id: str,
    runs: Sequence[InterleavedRun],
    redactor: Redactor,
    guard: spend_guard.SpendGuard,
) -> int:
    all_samples: dict[str, list[connect_time.ConnectSample]] = {}
    for run in runs:
        for host, samples in run.connect_samples.items():
            all_samples.setdefault(host, []).extend(samples)
    round_trips = {
        host: (median_round_trip_ms(samples) if samples else None) for host, samples in all_samples.items()
    }
    summaries = [
        summarize_configuration(
            result.config.as_dict(), result.records, round_trips, stopped_reason=run.stopped_reason
        )
        for run in runs
        for result in run.results
    ]
    connect_summary = {host: connect_time.summarize_samples(samples) for host, samples in all_samples.items()}
    totals = guard.totals()
    payload = {
        "run_id": run_id,
        "finished_utc": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "percentile_method": "nearest-rank, over turns that completed, excluding warm-up turns",
        "latency_basis": (
            "Measured from this computer on one monotonic clock, one turn at a time, in real time. "
            "T_normalize is an unmeasured budget. Telephone legs are assumed figures from Doc 02. "
            "LLM models within a run alternated turn by turn over the same time window."
        ),
        "connect_time": connect_summary,
        "round_trips_ms": round_trips,
        "machine_snapshots": [snapshot for run in runs for snapshot in run.machine_snapshots],
        "spend": {
            "phase_total_inr": str(totals.phase_total_inr),
            "spike_total_inr": str(totals.spike_total_inr),
            "open_reservations": totals.open_reservations,
        },
        "configurations": summaries,
    }
    args.results_dir.mkdir(parents=True, exist_ok=True)
    (args.results_dir / f"summary-{run_id}.json").write_text(
        json.dumps(redactor.deep(payload), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (args.results_dir / f"connect-samples-{run_id}.json").write_text(
        json.dumps({host: [asdict(s) for s in samples] for host, samples in all_samples.items()}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(render_table(summaries, "stages_measured_from_this_computer"))
    print("\nMumbai estimate (ESTIMATE, not a measurement):")
    print(render_table(summaries, "stages_mumbai_estimate"))
    print(f"ledger: phase_total_inr={totals.phase_total_inr} spike_total_inr={totals.spike_total_inr}")
    return 1 if any(run.stopped_reason for run in runs) else 0


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Measure end of speech to first spoken clause.")
    parser.add_argument("--env-file", type=Path, default=None, help="absolute path to .env.local")
    parser.add_argument("--turns", type=int, default=101, help="turns per LLM model, including warm-up")
    parser.add_argument("--warmup-turns", type=int, default=1)
    parser.add_argument("--stop-secs", type=float, nargs="+", default=[0.2])
    parser.add_argument(
        "--asr-models", nargs="+", default=[ASR_REALTIME_MODELS[0]], choices=list(ASR_REALTIME_MODELS)
    )
    parser.add_argument("--asr-endpoint", choices=["realtime", "ga"], default="realtime")
    parser.add_argument("--asr-chunk-ms", type=int, default=20)
    parser.add_argument(
        "--asr-min-open-interval-s",
        type=float,
        default=0.0,
        help="space out ASR session opens and retry rate-limited ones, before any audio flows",
    )
    parser.add_argument(
        "--tts-vendors", nargs="+", default=[VENDOR_SARVAM], choices=[VENDOR_SARVAM, VENDOR_CARTESIA]
    )
    parser.add_argument(
        "--llm-models",
        nargs="+",
        default=list(LLM_MODELS),
        choices=list(LLM_MODELS),
        help="alternated turn by turn within each run",
    )
    parser.add_argument(
        "--header-styles", nargs="+", default=[HEADER_STYLE_FULL], choices=list(HEADER_STYLES)
    )
    parser.add_argument(
        "--cache-mode", default=MODE_IMPLICIT, choices=["no_cache", MODE_IMPLICIT, MODE_EXPLICIT]
    )
    parser.add_argument(
        "--detector", default=DETECTOR_SILERO, choices=[DETECTOR_SILERO, DETECTOR_VAD_ONLY, DETECTOR_ORACLE]
    )
    parser.add_argument("--catalog-items", type=int, default=DEFAULT_CATALOG_ITEMS)
    parser.add_argument("--gap-seconds", type=float, default=1.0)
    parser.add_argument("--connect-every", type=int, default=4, help="take connect samples every N turns")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--dry-run", action="store_true", help="show the plan and make no network call")
    parser.add_argument("--confirm-spend", action="store_true", help="required to spend real money")
    args = parser.parse_args(argv)
    if args.turns <= args.warmup_turns:
        parser.error("--turns must be greater than --warmup-turns")

    groups = build_groups(
        args.stop_secs,
        args.asr_models,
        args.tts_vendors,
        args.llm_models,
        args.header_styles,
        args.cache_mode,
        detector=args.detector,
        asr_endpoint=args.asr_endpoint,
        asr_chunk_ms=args.asr_chunk_ms,
    )
    configs = [config for group in groups for config in group]
    guard = build_guard()
    remaining = SPIKE_LIMIT_INR - guard.totals().spike_total_inr
    projected = projected_cost_inr(configs, args.turns, args.cache_mode)
    print(
        f"plan: {len(groups)} runs of {len(args.llm_models)} alternating models, "
        f"{args.turns} turns per model ({args.warmup_turns} warm-up excluded)"
    )
    for config in configs:
        print(f"  {config.config_id}")
    print(f"projected spend at list prices: Rs {projected:.2f}, remaining S3 budget: Rs {remaining:.2f}")
    if args.dry_run or not args.confirm_spend:
        if not args.dry_run:
            print("Nothing was called. Pass --confirm-spend to run the measurement.")
            return 2
        return 0
    if args.env_file is None:
        parser.error("--env-file is required to run")
    if projected > remaining:
        print("Refusing to start: the projection exceeds the remaining S3 budget.")
        return 1
    with windows_timer_resolution():
        return asyncio.run(run_all(args, groups, guard))


if __name__ == "__main__":
    sys.exit(main())
