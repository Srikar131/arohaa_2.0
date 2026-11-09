"""Runs the local P0-S5 experiments against the `media` Docker stack and writes raw per-trial JSON.

Take the heavy-step lock first, and bring the stack up with `corepack pnpm stack:up media` from the main
checkout. No real calls are placed. Only E-04 spends money: it synthesizes its synthetic speech once per
vendor, under the S5 spend limit, so it also needs `--env-file` and `AROHHA_SPEND_LEDGER`.

    python engineering/spikes/s5-barge-in/run_experiments.py --stack-env-file "<stack env file>"
        --experiment e03 --trials 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import s5_config  # noqa: F401 (puts the S3 spike and the verifier on sys.path)
from experiments import (
    QUEUE_SIZES_MS,
    START_SECS_SETTINGS,
    ClauseAudio,
    StackEndpoints,
    attachment_trial,
    duck_trial,
    flush_trial,
    media_path_trial,
    truncation_trial,
)
from harness_wiring import fetch_cartesia_voices, load_vendor_keys
from playback_tracker import WordTiming
from s2_stats import summarize_ms
from s3_config import LANGUAGE_MODES, spend_guard
from s3_pricing import UNIT_CHARACTERS, build_guard
from s5_config import RESULTS_DIR, SPIKE_LIMIT_INR, SPIKE_NAME
from stack_setup import DEFAULT_DID, DEFAULT_ROOM, ensure_trunk_and_dispatch, read_stack_credentials
from tts_clients import CartesiaTts, SarvamTts, TtsClient
from ws_transport import AiohttpConnector

#: Synthetic speech for E-04: three clauses, with enough words to interrupt at different points (FR-08).
_TRUNCATION_CLAUSES: Final = (
    "The consultation fee is five hundred rupees,",
    "an X-ray if needed is three hundred rupees extra,",
    "and the doctor is available on Monday morning at ten.",
)
#: Starting value until E-03 and E-08 measure the delay after `AudioSource`. E-04 reports it with its results.
_DOWNSTREAM_OFFSET_S: Final = 0.12
_TRUNCATION_QUEUE_MS: Final = 100


@dataclass(frozen=True)
class ExperimentResult:
    experiment: str
    settings: dict[str, Any]
    trials: list[dict[str, Any]]


async def _run_e03(stack: StackEndpoints, trials: int) -> list[ExperimentResult]:
    results: list[ExperimentResult] = []
    for queue_ms in QUEUE_SIZES_MS:
        collected = []
        for _ in range(trials):
            collected.append(await flush_trial(stack, queue_ms))
            await asyncio.sleep(1.0)
        results.append(ExperimentResult("e03_flush_tail", {"queue_ms": queue_ms}, collected))
    return results


async def _run_e05(stack: StackEndpoints, trials: int) -> list[ExperimentResult]:
    results: list[ExperimentResult] = []
    for queue_ms in QUEUE_SIZES_MS:
        for vad_start_secs in START_SECS_SETTINGS:
            collected = []
            for _ in range(trials):
                collected.append(await duck_trial(stack, queue_ms, vad_start_secs))
                await asyncio.sleep(1.0)
            results.append(
                ExperimentResult(
                    "e05_ducking", {"queue_ms": queue_ms, "vad_start_secs": vad_start_secs}, collected
                )
            )
    return results


async def _run_e08(stack: StackEndpoints, trials: int) -> list[ExperimentResult]:
    """Clean, jittery and jittery-with-loss caller audio.

    The brief compares `enable_jitter_buffer` off and on. That setting belongs to the stack, not this script,
    so run this once against each stack variant and keep both result files.
    """
    results: list[ExperimentResult] = []
    for jitter_ms, loss_rate in ((0.0, 0.0), (30.0, 0.0), (30.0, 0.02)):
        collected = []
        for trial in range(trials):
            collected.append(
                await media_path_trial(stack, jitter_ms=jitter_ms, loss_rate=loss_rate, seed=trial)
            )
            await asyncio.sleep(1.0)
        results.append(
            ExperimentResult("e08_media_path", {"jitter_ms": jitter_ms, "loss_rate": loss_rate}, collected)
        )
    return results


async def _run_e09(stack: StackEndpoints, trials: int) -> list[ExperimentResult]:
    collected = []
    for _ in range(trials):
        collected.append(await attachment_trial(stack))
        await asyncio.sleep(1.0)
    return [ExperimentResult("e09_attachment", {}, collected)]


async def _synthesize(
    tts: TtsClient, guard: spend_guard.SpendGuard, texts: tuple[str, ...]
) -> list[ClauseAudio]:
    """Synthesize the E-04 speech once, through the spend guard, keeping the audio and any word timing."""
    language = LANGUAGE_MODES["en-IN"]
    clauses: list[ClauseAudio] = []
    for text in texts:
        with guard.paid_call(
            tts.vendor, tts.model, {UNIT_CHARACTERS: len(text)}, note=f"E-04 {tts.vendor}"
        ) as call:
            result = await tts.speak(text, language)
            if result.error is not None or result.audio is None:
                call.not_billed(f"synthesis failed: {result.error}")
                raise RuntimeError(f"{tts.vendor} synthesis failed: {result.error}")
            call.actual({UNIT_CHARACTERS: len(text)})
        timings = tuple(WordTiming(word, start, end) for word, start, end in result.word_timings) or None
        clauses.append(ClauseAudio(text=text, pcm=bytes(result.audio), word_timings=timings))
    return clauses


async def _run_e04(stack: StackEndpoints, trials: int, args: argparse.Namespace) -> list[ExperimentResult]:
    """Word truncation on both voices: Cartesia with word timestamps, Sarvam clause by clause."""
    import aiohttp
    import httpx

    keys = load_vendor_keys(args.env_file)
    guard = build_guard(SPIKE_NAME, SPIKE_LIMIT_INR)
    with httpx.Client(timeout=30.0) as client:
        voices = fetch_cartesia_voices(client, keys.cartesia)
    results: list[ExperimentResult] = []
    async with aiohttp.ClientSession() as session:
        connector = AiohttpConnector(session)
        vendors: tuple[tuple[str, TtsClient], ...] = (
            (
                "cartesia",
                CartesiaTts(connector, keys.cartesia, voices, collect_audio=True, add_timestamps=True),
            ),
            ("sarvam", SarvamTts(connector, keys.sarvam, collect_audio=True)),
        )
        for name, tts in vendors:
            try:
                clauses = await _synthesize(tts, guard, _TRUNCATION_CLAUSES)
            finally:
                await tts.close()
            speech_seconds = sum(clause.duration_s for clause in clauses)
            collected = []
            for _ in range(trials):
                # Somewhere between the first word and the end of the speech.
                interrupt_after = random.uniform(0.8, max(1.0, speech_seconds - 0.4))  # noqa: S311
                collected.append(
                    await truncation_trial(
                        stack,
                        clauses,
                        queue_ms=_TRUNCATION_QUEUE_MS,
                        downstream_offset_s=_DOWNSTREAM_OFFSET_S,
                        interrupt_after_s=interrupt_after,
                    )
                )
                await asyncio.sleep(1.0)
            results.append(
                ExperimentResult(
                    "e04_word_truncation",
                    {
                        "vendor": name,
                        "queue_ms": _TRUNCATION_QUEUE_MS,
                        "downstream_offset_s": _DOWNSTREAM_OFFSET_S,
                    },
                    collected,
                )
            )
    return results


_RUNNERS = {"e03": _run_e03, "e05": _run_e05, "e08": _run_e08, "e09": _run_e09}


def _summarize_trials(result: ExperimentResult) -> dict[str, Any]:
    """P50 and P95 of every numeric measurement across a result's trials."""
    numeric_keys = sorted(
        {
            key
            for trial in result.trials
            for key, value in trial.items()
            if isinstance(value, int | float) and not isinstance(value, bool)
        }
    )
    summary: dict[str, Any] = {}
    for key in numeric_keys:
        values = [float(trial[key]) for trial in result.trials if isinstance(trial.get(key), int | float)]
        summary[key] = summarize_ms(values)
    return summary


async def _main(args: argparse.Namespace) -> list[ExperimentResult]:
    credentials = read_stack_credentials(args.stack_env_file, livekit_url=args.livekit_url)
    await ensure_trunk_and_dispatch(credentials, did=args.did, room=args.room)
    stack = StackEndpoints(
        credentials=credentials,
        did=args.did,
        room=args.room,
        media_advertise_ip=args.media_advertise_ip,
    )
    if args.experiment == "e04":
        return await _run_e04(stack, args.trials, args)
    return await _RUNNERS[args.experiment](stack, args.trials)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one local P0-S5 experiment.")
    parser.add_argument(
        "--stack-env-file", type=Path, required=True, help="the local stack's generated env file"
    )
    parser.add_argument("--experiment", choices=[*sorted(_RUNNERS), "e04"], required=True)
    parser.add_argument("--env-file", type=Path, default=None, help="absolute path to .env.local (e04 only)")
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--livekit-url", default="ws://127.0.0.1:7880")
    parser.add_argument("--did", default=DEFAULT_DID)
    parser.add_argument("--room", default=DEFAULT_ROOM)
    parser.add_argument(
        "--media-advertise-ip", default="192.168.65.254", help="host address reachable from containers"
    )
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)
    if args.experiment == "e04" and args.env_file is None:
        parser.error("--env-file is required for e04")

    results = asyncio.run(_main(args))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    payload = [
        {
            "experiment": result.experiment,
            "settings": result.settings,
            "summary": _summarize_trials(result),
            "trials": result.trials,
        }
        for result in results
    ]
    args.results_dir.mkdir(parents=True, exist_ok=True)
    path = args.results_dir / f"{args.experiment}-{stamp}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            [{key: item[key] for key in ("experiment", "settings", "summary")} for item in payload], indent=2
        )
    )
    print(f"written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
