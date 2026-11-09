"""E-06: turn-detection accuracy and timing per language, Silero VAD with Smart Turn v3.2 at 8 kHz.

Each labelled clip is streamed in real time through the detector alone (no vendors), for each VAD `stop_secs`,
and the detector's verdict is compared with the label. T_vad for a finished clip is t0 to turn complete.
Unfinished clips show how often Smart Turn would have spoken over a caller who had not finished. Telugu is
reported separately because Smart Turn does not list it (SC-165). Krisp is mocked (FR-10), so its share is not
in these numbers.

Costs only the Sarvam characters needed to generate clips not already cached under `audio/`.

    uv run --isolated --no-project --python 3.12 --with "pipecat-ai==1.15.0" --with httpx python
        engineering/spikes/s3-turn-latency/run_turn_detection.py --env-file "<path to .env.local>"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import httpx
from caller_clips import CallerClip, prepare_clip
from harness_wiring import load_vendor_keys
from realtime_clock import FramePacer, windows_timer_resolution
from s2_stats import summarize_ms
from s3_config import RESULTS_DIR, SAMPLE_RATE, spend_guard, use_utf8_console
from s3_pricing import build_guard
from turn_cases import EXPECT_COMPLETE, TurnCase, build_cases
from turn_detection import DetectorEvent, SileroSmartTurnDetector, TurnDetector, TurnVerdict

DEFAULT_STOP_SECS: Final = (0.2, 0.15, 0.1)


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    language_mode: str
    expected: str
    stop_secs: float
    vad_stopped: bool
    predicted: str
    t_vad_ms: float | None
    smart_turn_inference_ms: float | None
    fallback_timeout: bool

    @property
    def correct(self) -> bool:
        return self.predicted == self.expected


async def run_case(detector: TurnDetector, case: TurnCase, clip: CallerClip, stop_secs: float) -> CaseResult:
    """Stream one clip in real time through the detector and read off its verdict and timing."""
    detector.begin_turn(clip.voice_end_sample)
    pacer = FramePacer()
    stream_start = pacer.start()
    t0 = stream_start + clip.voice_end_sample / SAMPLE_RATE
    vad_stopped_at: float | None = None
    turn_complete_at: float | None = None
    inference_ms: float | None = None
    predicted = "incomplete"
    fallback = False
    frame_index = 0
    while turn_complete_at is None and frame_index < clip.max_frames:
        frame = clip.frame_at(frame_index)
        await pacer.wait_for_frame(frame_index)
        for event in await detector.on_frame(frame):
            if event is DetectorEvent.VAD_STOPPED and vad_stopped_at is None:
                vad_stopped_at = perf_counter()
                started = perf_counter()
                verdict = await detector.evaluate_turn()
                inference_ms = (perf_counter() - started) * 1000.0
                if verdict is TurnVerdict.COMPLETE:
                    predicted = EXPECT_COMPLETE
                    turn_complete_at = perf_counter()
            elif event is DetectorEvent.TURN_FALLBACK_COMPLETE and turn_complete_at is None:
                fallback = True
                turn_complete_at = perf_counter()
        frame_index += 1
    t_vad_ms = None
    if turn_complete_at is not None and predicted == EXPECT_COMPLETE:
        t_vad_ms = round((turn_complete_at - t0) * 1000.0, 2)
    return CaseResult(
        case_id=case.case_id,
        language_mode=case.language.mode,
        expected=case.expected,
        stop_secs=stop_secs,
        vad_stopped=vad_stopped_at is not None,
        predicted=predicted,
        t_vad_ms=t_vad_ms,
        smart_turn_inference_ms=round(inference_ms, 2) if inference_ms is not None else None,
        fallback_timeout=fallback,
    )


def summarize(results: Sequence[CaseResult]) -> dict[str, Any]:
    """Accuracy per language and timing per stop_secs, over the clips that ran."""
    summary: dict[str, Any] = {}
    for stop_secs in sorted({result.stop_secs for result in results}, reverse=True):
        subset = [result for result in results if result.stop_secs == stop_secs]
        by_language: dict[str, Any] = {}
        for language in sorted({result.language_mode for result in subset}):
            rows = [result for result in subset if result.language_mode == language]
            complete = [row for row in rows if row.expected == EXPECT_COMPLETE]
            incomplete = [row for row in rows if row.expected != EXPECT_COMPLETE]
            by_language[language] = {
                "n": len(rows),
                "accuracy": round(sum(row.correct for row in rows) / len(rows), 4),
                "complete_recognised": sum(row.correct for row in complete),
                "complete_total": len(complete),
                "incomplete_held": sum(row.correct for row in incomplete),
                "incomplete_total": len(incomplete),
                "vad_missed": sum(1 for row in rows if not row.vad_stopped),
                "fallback_timeouts": sum(1 for row in rows if row.fallback_timeout),
            }
        complete_rows = [result for result in subset if result.expected == EXPECT_COMPLETE and result.correct]
        summary[str(stop_secs)] = {
            "by_language": by_language,
            "t_vad_ms_finished_turns": summarize_ms(
                [row.t_vad_ms for row in complete_rows if row.t_vad_ms is not None]
            ),
            "smart_turn_inference_ms": summarize_ms(
                [row.smart_turn_inference_ms for row in subset if row.smart_turn_inference_ms is not None]
            ),
            "predicted_counts": dict(Counter(result.predicted for result in subset)),
        }
    return summary


async def run_all(
    args: argparse.Namespace, guard: spend_guard.SpendGuard
) -> tuple[list[CaseResult], dict[str, Any]]:
    keys = load_vendor_keys(args.env_file)
    cases = build_cases()
    clips: dict[str, CallerClip] = {}
    with httpx.Client(timeout=30.0) as client:
        for case in cases:
            clips[case.case_id] = prepare_clip(
                case.text, case.language, client=client, api_key=keys.sarvam, guard=guard
            )
    results: list[CaseResult] = []
    for stop_secs in args.stop_secs:
        detector = SileroSmartTurnDetector(stop_secs)
        try:
            for case in cases:
                results.append(await run_case(detector, case, clips[case.case_id], stop_secs))
                await asyncio.sleep(0.2)
        finally:
            await detector.close()
    return results, summarize(results)


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Measure turn-detection accuracy per language (E-06).")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--stop-secs", type=float, nargs="+", default=list(DEFAULT_STOP_SECS))
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    guard = build_guard()
    with windows_timer_resolution():
        results, summary = asyncio.run(run_all(args, guard))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    args.results_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": f"turn-detection-{stamp}",
        "krisp_share": "not measured, mocked (FR-10)",
        "note": "Silero VAD with Smart Turn v3.2, 8 kHz band-limited synthetic speech, this computer.",
        "summary": summary,
        "cases": [asdict(result) for result in results],
    }
    path = args.results_dir / f"turn-detection-{stamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
