"""One small end-to-end run of a few turns against real vendors, to prove the request shapes.

This answers "does each vendor accept our requests with these keys": whether Sarvam Realtime is enabled, which
ASR and Gemini models answer, the Sarvam and Cartesia TTS message shapes, and that the verifier and clause
chunker work on real output. It is not a measurement: turn detection uses a fixed-silence oracle because the
VAD packages are not installed for this run, the machine and the network may be busy, and the sample size is
tiny. No latency from this file may be reported as a result.

It refuses to run twice (`--force` overrides) so a repeat cannot spend money by accident. Keys come only from
`--env-file`, and every paid call goes through the spend guard.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import connect_time
import httpx
from caller_clips import prepare_clip
from harness_wiring import build_asr_opener, fetch_cartesia_voices, load_vendor_keys, load_vertex
from header_check import HeaderValidator
from llm_stream import MODE_IMPLICIT, GeminiStreamer, PromptSource
from prompt_variants import HEADER_STYLE_CLAIMS_ONLY, HEADER_STYLE_FULL
from realtime_clock import FramePacer, windows_timer_resolution
from s3_config import (
    ASR_GA_MODEL,
    RESULTS_DIR,
    SCHEMA_DIR,
    VENDOR_HOSTS,
    spend_guard,
    use_utf8_console,
)
from s3_pricing import VENDOR_CARTESIA, VENDOR_SARVAM, build_guard
from synthetic_call import ScheduledTurn, build_compiled_maps, build_session_facts, language_for, plan_turns
from tts_clients import CartesiaTts, SarvamTts
from turn_detection import OracleDetector
from turn_runner import RunConfig, RunServices, TurnRunner
from vertex_client import new_http_client
from ws_transport import AiohttpConnector

_PLAN_SIZE: Final = 25
_ORACLE_STOP_SECS: Final = 0.2


@dataclass(frozen=True)
class SmokeCase:
    """One smoke turn: which plan index, and the vendor combination it should exercise."""

    plan_index: int
    asr_model: str
    asr_chunk_ms: int
    llm_model: str
    tts_vendor: str
    header_style: str = HEADER_STYLE_FULL


#: Five turns, one per language mode, covering both ASR models, both Gemini models, both TTS vendors,
#: both ASR chunk sizes (20 ms as in the brief, 50 ms as Pipecat sends) and both header styles.
_CASES: Final = (
    SmokeCase(0, "saaras:v3-realtime", 20, "gemini-3.5-flash-lite", VENDOR_SARVAM),
    SmokeCase(6, "saaras:v4", 20, "gemini-3.5-flash", VENDOR_SARVAM),
    SmokeCase(
        12, "saaras:v3-realtime", 50, "gemini-3.5-flash-lite", VENDOR_CARTESIA, HEADER_STYLE_CLAIMS_ONLY
    ),
    SmokeCase(18, "saaras:v4", 50, "gemini-3.5-flash", VENDOR_CARTESIA),
    SmokeCase(24, "saaras:v3-realtime", 20, "gemini-3.5-flash-lite", VENDOR_SARVAM),
)


def _sample(host: str) -> dict[str, Any]:
    sample = connect_time.measure_once(host)
    return {"host": host, "tcp_ms": sample.tcp_ms, "tls_ms": sample.tls_ms, "error": sample.error}


async def _run_smoke(args: argparse.Namespace, guard: spend_guard.SpendGuard) -> dict[str, Any]:
    import aiohttp

    keys = load_vendor_keys(args.env_file)
    vertex_config, tokens, redactor = load_vertex(args.env_file)
    maps = build_compiled_maps()
    session_facts = build_session_facts()
    validator = HeaderValidator(SCHEMA_DIR)
    run_id = "smoke-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    plan = plan_turns(_PLAN_SIZE)
    report: dict[str, Any] = {
        "run_id": run_id,
        "note": (
            "NOT A MEASUREMENT. Proves request shapes only: a fixed-silence oracle stands in for turn "
            "detection, the machine and network may be busy, and the sample is 5 turns."
        ),
        "turns": [],
        "realtime_available": None,
        "realtime_detail": None,
    }

    with new_http_client() as http_client, httpx.Client(timeout=30.0) as rest_client:
        report["cartesia_voices"] = None
        voices: dict[str, str] | None = None
        try:
            voices = fetch_cartesia_voices(rest_client, keys.cartesia)
            report["cartesia_voices"] = voices
        except RuntimeError as exc:
            report["cartesia_voices_error"] = str(exc)

        scheduled: dict[int, ScheduledTurn] = {}
        for case in _CASES:
            turn = plan[case.plan_index]
            language = language_for(turn)
            clip = prepare_clip(
                turn.user_text, language, client=rest_client, api_key=keys.sarvam, guard=guard
            )
            scheduled[case.plan_index] = ScheduledTurn(turn=turn, language=language, clip=clip)

        timeout = aiohttp.ClientTimeout(total=None, sock_connect=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            connector = AiohttpConnector(session)
            detector = OracleDetector(_ORACLE_STOP_SECS)
            sarvam_tts = SarvamTts(connector, keys.sarvam)
            cartesia_tts = CartesiaTts(connector, keys.cartesia, voices) if voices is not None else None
            try:
                for case in _CASES:
                    await asyncio.sleep(1.0)
                    report["turns"].append(
                        await _run_case(
                            case=case,
                            scheduled=scheduled[case.plan_index],
                            connector=connector,
                            keys=keys,
                            tokens=tokens,
                            project_id=vertex_config.project_id,
                            http_client=http_client,
                            sarvam_tts=sarvam_tts,
                            cartesia_tts=cartesia_tts,
                            detector=detector,
                            guard=guard,
                            maps=maps,
                            session_facts=session_facts,
                            validator=validator,
                            redactor=redactor,
                            run_id=run_id,
                            report=report,
                        )
                    )
            finally:
                await sarvam_tts.close()
                if cartesia_tts is not None:
                    await cartesia_tts.close()
        report["connect_samples"] = {host: [_sample(host) for _ in range(3)] for host in VENDOR_HOSTS}
    totals = guard.totals()
    report["ledger"] = {
        "phase_total_inr": str(totals.phase_total_inr),
        "spike_total_inr": str(totals.spike_total_inr),
        "open_reservations": totals.open_reservations,
    }
    report["warning"] = redactor.text("Timings in this file are not a benchmark.")
    return redactor.deep(report)


async def _run_case(
    *,
    case: SmokeCase,
    scheduled: ScheduledTurn,
    connector: AiohttpConnector,
    keys: Any,
    tokens: Any,
    project_id: str,
    http_client: Any,
    sarvam_tts: SarvamTts,
    cartesia_tts: CartesiaTts | None,
    detector: OracleDetector,
    guard: spend_guard.SpendGuard,
    maps: Any,
    session_facts: Any,
    validator: HeaderValidator,
    redactor: Any,
    run_id: str,
    report: dict[str, Any],
) -> dict[str, Any]:
    tts = sarvam_tts if case.tts_vendor == VENDOR_SARVAM else cartesia_tts
    if tts is None:
        return {"plan_index": case.plan_index, "skipped": "Cartesia voices were not available"}
    llm = GeminiStreamer(http_client, tokens, project_id, case.llm_model)
    prompts = PromptSource(MODE_IMPLICIT, run_id, case.llm_model, header_style=case.header_style)
    endpoint = "ga" if report["realtime_available"] is False else "realtime"
    model = ASR_GA_MODEL if endpoint == "ga" else case.asr_model
    config = RunConfig(
        config_id=(
            f"smoke-{case.plan_index}-{endpoint}-{model.replace(':', '_')}-"
            f"{case.tts_vendor}-{case.llm_model}-header_{case.header_style}"
        ),
        detector=detector.name,
        vad_stop_secs=_ORACLE_STOP_SECS,
        asr_endpoint=endpoint,
        asr_model=model,
        asr_chunk_ms=case.asr_chunk_ms,
        llm_model=case.llm_model,
        cache_mode=MODE_IMPLICIT,
        tts_vendor=case.tts_vendor,
        header_style=case.header_style,
    )
    open_asr = build_asr_opener(
        connector, keys.sarvam, endpoint=endpoint, model=model, chunk_ms=case.asr_chunk_ms
    )
    services = RunServices(
        clock=perf_counter,
        pacer_factory=FramePacer,
        detector=detector,
        open_asr=open_asr,
        tts=tts,
        llm=llm,
        prompt_source=prompts,
        guard=guard,
        maps=maps,
        session_facts=session_facts,
        header_validator=validator,
        redact=redactor.deep,
    )
    record = await TurnRunner(config, services).run_turn(scheduled)
    if record["failed_stage"] == "asr_not_enabled":
        report["realtime_available"] = False
        report["realtime_detail"] = record["failure_detail"]
    elif endpoint == "realtime" and report["realtime_available"] is None and record.get("transcript"):
        report["realtime_available"] = True
    return record


def _print_summary(report: dict[str, Any]) -> None:
    print(f"run: {report['run_id']}")
    print(f"note: {report['note']}")
    print(f"Sarvam Realtime available: {report['realtime_available']} ({report['realtime_detail']})")
    print(f"Cartesia voices: {report.get('cartesia_voices')}")
    for turn in report["turns"]:
        if "skipped" in turn:
            print(f"--- skipped: {turn['skipped']}")
            continue
        config = turn["config"]
        print(f"--- {config['config_id']}")
        print(f"    language={turn['language_mode']} intent={turn['intent']}")
        print(f"    ok={turn['ok']} failed={turn['failed_stage']}")
        print(f"    detail={turn['failure_detail']}")
        print(f"    transcript={turn['transcript']!r}")
        print(f"    header={turn['header_line']!r} compliant={turn.get('header_compliant')}")
        print(f"    first clause={turn['first_clause_text']!r} kind={turn.get('first_clause_kind')}")
        print(f"    verifier={turn['verifier_outcome']} spoken_source={turn.get('spoken_source')}")
        print(f"    tts audio bytes={turn.get('tts_audio_bytes')} error={turn.get('tts_error')}")
        print(f"    llm status={turn.get('llm_status_code')} traffic={turn.get('llm_traffic_type')}")
        print(f"    timings (NOT A BENCHMARK)={json.dumps(turn['stages_ms'])}")
    print(f"ledger: {report['ledger']}")


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="One small real-vendor smoke test of the S3 harness.")
    parser.add_argument("--env-file", type=Path, required=True, help="absolute path to .env.local")
    parser.add_argument("--force", action="store_true", help="run even though smoke results already exist")
    args = parser.parse_args(argv)

    existing = sorted(RESULTS_DIR.glob("smoke-*.json"))
    if existing and not args.force:
        print(f"Smoke results already exist ({existing[-1].name}). Nothing was called. Use --force to rerun.")
        return 2

    guard = build_guard()
    with windows_timer_resolution():
        report = asyncio.run(_run_smoke(args, guard))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{report['run_id']}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _print_summary(report)
    print(f"written to {path}")
    return 0 if all(turn.get("ok") or "skipped" in turn for turn in report["turns"]) else 1


if __name__ == "__main__":
    sys.exit(main())
