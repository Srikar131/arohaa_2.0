"""Runs the local P0-S5 experiments against the `media` Docker stack and writes raw per-trial JSON.

Take the heavy-step lock first, and bring the stack up with `corepack pnpm stack:up media` from the main
checkout. No real calls are placed and nothing here spends money. E-04 (word truncation, Cartesia and Sarvam)
has its own step under the S5 spend limit.

    python engineering/spikes/s5-barge-in/run_experiments.py --stack-env-file "<stack env file>"
        --experiment e03 --trials 20
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import s5_config  # noqa: F401 (puts the S3 spike and the verifier on sys.path)
from experiments import (
    QUEUE_SIZES_MS,
    START_SECS_SETTINGS,
    StackEndpoints,
    attachment_trial,
    duck_trial,
    flush_trial,
    media_path_trial,
)
from s2_stats import summarize_ms
from s5_config import RESULTS_DIR
from stack_setup import DEFAULT_DID, DEFAULT_ROOM, ensure_trunk_and_dispatch, read_stack_credentials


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
    collected = []
    for _ in range(trials):
        collected.append(await media_path_trial(stack))
        await asyncio.sleep(1.0)
    return [ExperimentResult("e08_media_path", {}, collected)]


async def _run_e09(stack: StackEndpoints, trials: int) -> list[ExperimentResult]:
    collected = []
    for _ in range(trials):
        collected.append(await attachment_trial(stack))
        await asyncio.sleep(1.0)
    return [ExperimentResult("e09_attachment", {}, collected)]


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
    return await _RUNNERS[args.experiment](stack, args.trials)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one local P0-S5 experiment.")
    parser.add_argument(
        "--stack-env-file", type=Path, required=True, help="the local stack's generated env file"
    )
    parser.add_argument("--experiment", choices=sorted(_RUNNERS), required=True)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--livekit-url", default="ws://127.0.0.1:7880")
    parser.add_argument("--did", default=DEFAULT_DID)
    parser.add_argument("--room", default=DEFAULT_ROOM)
    parser.add_argument(
        "--media-advertise-ip", default="192.168.65.254", help="host address reachable from containers"
    )
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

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
