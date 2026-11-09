"""E-06: turn-detection accuracy and timing per language at 8 kHz, for the detectors the founder can choose.

Labelled synthetic clips, ten finished and ten unfinished sentences per language mode, go through two
detectors. Telugu is reported separately because Smart Turn does not list it (SC-165). Krisp is mocked
(FR-10), so its share is not in these numbers. The only spend is the Sarvam characters to generate clips not
already cached in `audio/`.

    * Silero VAD with Smart Turn v3.2, streamed in real time, for each VAD `stop_secs` (`--stop-secs`). Smart
      Turn is asked at every VAD stop, as Pipecat 1.15.0 does. `T_vad` for a finished clip is `t0` to turn
      complete.
    * Silero alone, for each silence window (`--vad-only-secs`). The turn ends at the first VAD stop, with no
      semantic check. The clips run faster than real time and times come from the sample clock, which is exact
      because no model runs and nothing depends on wall-clock time. Add the VAD's own few milliseconds of
      processing to compare it with a real-time figure.

Definitions, reported per language:

    early cut        a finished sentence whose turn ended before the voice ended, at a pause inside it. The
                     caller would be answered while still talking.
    false endpoint   an unfinished sentence whose turn was declared finished. Silero alone cannot tell them
                     apart, so every unfinished sentence followed by enough silence counts. Only the silence
                     window decides how long the caller gets before that happens.

    uv run --isolated --no-project --python 3.12 --with "pipecat-ai==1.15.0" --with httpx python
        engineering/spikes/s3-turn-latency/run_turn_detection.py --env-file "<path to .env.local>"
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import httpx
from caller_clips import CallerClip, prepare_clip
from harness_wiring import load_vendor_keys
from realtime_clock import FRAME_SECONDS, FramePacer, windows_timer_resolution
from s2_stats import summarize_ms
from s3_config import RESULTS_DIR, SAMPLE_RATE, spend_guard, use_utf8_console
from s3_pricing import build_guard
from turn_cases import EXPECT_COMPLETE, TurnCase, build_cases
from turn_detection import (
    DetectorEvent,
    SileroSmartTurnDetector,
    SileroVadOnlyDetector,
    TurnDetector,
    TurnVerdict,
)

DEFAULT_STOP_SECS: Final = (0.2, 0.15, 0.1)
DEFAULT_VAD_ONLY_SECS: Final = (0.3, 0.4, 0.5)
_MS: Final = 1000.0


@dataclass(frozen=True)
class CaseResult:
    """One clip through Silero and Smart Turn."""

    case_id: str
    language_mode: str
    expected: str
    stop_secs: float
    vad_stopped: bool
    predicted: str
    t_vad_ms: float | None
    smart_turn_inference_ms: float | None
    fallback_timeout: bool
    vad_stop_count: int = 0
    early_cut: bool = False
    smart_turn_probability: float | None = None

    @property
    def correct(self) -> bool:
        return self.predicted == self.expected

    @property
    def false_endpoint(self) -> bool:
        return self.expected != EXPECT_COMPLETE and self.predicted == EXPECT_COMPLETE


@dataclass(frozen=True)
class VadOnlyResult:
    """One clip through Silero alone, on the sample clock."""

    case_id: str
    language_mode: str
    expected: str
    silence_secs: float
    vad_stopped: bool
    t_vad_ms: float | None
    early_cut: bool


async def run_case(
    detector: TurnDetector,
    case: TurnCase,
    clip: CallerClip,
    stop_secs: float,
    *,
    pacer_factory: Callable[[], FramePacer] = FramePacer,
    clock: Callable[[], float] = perf_counter,
) -> CaseResult:
    """Stream one clip in real time through the detector, asking Smart Turn at every VAD stop."""
    detector.begin_turn(clip.voice_end_sample)
    pacer = pacer_factory()
    stream_start = pacer.start()
    t0 = stream_start + clip.voice_end_sample / SAMPLE_RATE
    stops = 0
    turn_complete_at: float | None = None
    inference_ms: float | None = None
    probability: float | None = None
    predicted = "incomplete"
    fallback = False
    frame_index = 0
    while turn_complete_at is None and frame_index < clip.max_frames:
        frame = clip.frame_at(frame_index)
        await pacer.wait_for_frame(frame_index)
        for event in await detector.on_frame(frame):
            if event is DetectorEvent.VAD_STOPPED:
                stops += 1
                started = clock()
                verdict = await detector.evaluate_turn()
                inference_ms = (clock() - started) * _MS
                probability = getattr(detector, "last_probability", None)
                if verdict is TurnVerdict.COMPLETE:
                    predicted = EXPECT_COMPLETE
                    turn_complete_at = clock()
            elif event is DetectorEvent.TURN_FALLBACK_COMPLETE and turn_complete_at is None:
                fallback = True
                turn_complete_at = clock()
        frame_index += 1
    finished_early = turn_complete_at is not None and predicted == EXPECT_COMPLETE and turn_complete_at < t0
    t_vad_ms = None
    if turn_complete_at is not None and predicted == EXPECT_COMPLETE:
        t_vad_ms = round((turn_complete_at - t0) * _MS, 2)
    return CaseResult(
        case_id=case.case_id,
        language_mode=case.language.mode,
        expected=case.expected,
        stop_secs=stop_secs,
        vad_stopped=stops > 0,
        predicted=predicted,
        t_vad_ms=t_vad_ms,
        smart_turn_inference_ms=round(inference_ms, 2) if inference_ms is not None else None,
        fallback_timeout=fallback,
        vad_stop_count=stops,
        early_cut=case.expected == EXPECT_COMPLETE and finished_early,
        smart_turn_probability=probability,
    )


async def run_vad_only_case(
    detector: TurnDetector, case: TurnCase, clip: CallerClip, silence_secs: float
) -> VadOnlyResult:
    """One clip through Silero alone: the turn ends at the first VAD stop. Times are on the sample clock."""
    detector.begin_turn(clip.voice_end_sample)
    voice_end_ms = clip.voice_end_sample / SAMPLE_RATE * _MS
    for frame_index in range(clip.max_frames):
        for event in await detector.on_frame(clip.frame_at(frame_index)):
            if event is DetectorEvent.VAD_STOPPED:
                stop_ms = (frame_index + 1) * FRAME_SECONDS * _MS
                return VadOnlyResult(
                    case_id=case.case_id,
                    language_mode=case.language.mode,
                    expected=case.expected,
                    silence_secs=silence_secs,
                    vad_stopped=True,
                    t_vad_ms=round(stop_ms - voice_end_ms, 2),
                    early_cut=case.expected == EXPECT_COMPLETE and stop_ms < voice_end_ms,
                )
    return VadOnlyResult(
        case_id=case.case_id,
        language_mode=case.language.mode,
        expected=case.expected,
        silence_secs=silence_secs,
        vad_stopped=False,
        t_vad_ms=None,
        early_cut=False,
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
                "early_cut": sum(1 for row in complete if row.early_cut),
                "false_endpoints": sum(1 for row in incomplete if row.false_endpoint),
            }
        complete_rows = [
            result
            for result in subset
            if result.expected == EXPECT_COMPLETE and result.correct and not result.early_cut
        ]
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


def summarize_vad_only(results: Sequence[VadOnlyResult]) -> dict[str, Any]:
    """Early-cut and false-endpoint rates per language and silence window, and T_vad for clean finishes."""
    summary: dict[str, Any] = {}
    for silence_secs in sorted({result.silence_secs for result in results}):
        subset = [result for result in results if result.silence_secs == silence_secs]
        by_language: dict[str, Any] = {}
        for language in sorted({result.language_mode for result in subset}):
            rows = [result for result in subset if result.language_mode == language]
            finished = [row for row in rows if row.expected == EXPECT_COMPLETE]
            unfinished = [row for row in rows if row.expected != EXPECT_COMPLETE]
            clean = [row.t_vad_ms for row in finished if row.t_vad_ms is not None and not row.early_cut]
            by_language[language] = {
                "finished_total": len(finished),
                "early_cut": sum(1 for row in finished if row.early_cut),
                "unfinished_total": len(unfinished),
                "false_endpoints": sum(1 for row in unfinished if row.vad_stopped),
                "vad_missed": sum(1 for row in rows if not row.vad_stopped),
                "t_vad_ms_finished_not_cut": summarize_ms(clean),
            }
        all_clean = [
            row.t_vad_ms
            for row in subset
            if row.expected == EXPECT_COMPLETE and row.t_vad_ms is not None and not row.early_cut
        ]
        summary[str(silence_secs)] = {
            "by_language": by_language,
            "t_vad_ms_finished_not_cut": summarize_ms(all_clean),
        }
    return summary


async def _prepare_clips(
    cases: Sequence[TurnCase], args: argparse.Namespace, guard: spend_guard.SpendGuard
) -> dict[str, CallerClip]:
    keys = load_vendor_keys(args.env_file)
    clips: dict[str, CallerClip] = {}
    with httpx.Client(timeout=30.0) as client:
        for case in cases:
            clips[case.case_id] = prepare_clip(
                case.text, case.language, client=client, api_key=keys.sarvam, guard=guard
            )
    return clips


async def run_vad_only(
    cases: Sequence[TurnCase], clips: dict[str, CallerClip], windows: Sequence[float]
) -> list[VadOnlyResult]:
    results: list[VadOnlyResult] = []
    for silence_secs in windows:
        detector = SileroVadOnlyDetector(silence_secs)
        try:
            for case in cases:
                results.append(await run_vad_only_case(detector, case, clips[case.case_id], silence_secs))
        finally:
            await detector.close()
    return results


async def run_smart_turn(
    cases: Sequence[TurnCase], clips: dict[str, CallerClip], stop_values: Sequence[float]
) -> list[CaseResult]:
    results: list[CaseResult] = []
    for stop_secs in stop_values:
        detector = SileroSmartTurnDetector(stop_secs)
        try:
            for case in cases:
                results.append(await run_case(detector, case, clips[case.case_id], stop_secs))
                await asyncio.sleep(0.2)
        finally:
            await detector.close()
    return results


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(description="Measure turn-detection accuracy per language (E-06).")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--stop-secs", type=float, nargs="*", default=list(DEFAULT_STOP_SECS))
    parser.add_argument("--vad-only-secs", type=float, nargs="*", default=list(DEFAULT_VAD_ONLY_SECS))
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    guard = build_guard()
    cases = build_cases()

    async def run_all() -> tuple[list[CaseResult], list[VadOnlyResult]]:
        clips = await _prepare_clips(cases, args, guard)
        vad_only = await run_vad_only(cases, clips, args.vad_only_secs)
        smart_turn = await run_smart_turn(cases, clips, args.stop_secs)
        return smart_turn, vad_only

    with windows_timer_resolution():
        results, vad_only_results = asyncio.run(run_all())
    summary = summarize(results)
    vad_only_summary = summarize_vad_only(vad_only_results)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    args.results_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": f"turn-detection-{stamp}",
        "krisp_share": "not measured, mocked (FR-10)",
        "note": (
            "Silero VAD with Smart Turn v3.2 and Silero alone, 8 kHz band-limited synthetic speech, this "
            "computer. Smart Turn results are real time. Silero-alone times are on the sample clock."
        ),
        "summary": summary,
        "cases": [asdict(result) for result in results],
        "vad_only_summary": vad_only_summary,
        "vad_only_cases": [asdict(result) for result in vad_only_results],
    }
    path = args.results_dir / f"turn-detection-{stamp}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"smart_turn": summary, "vad_only": vad_only_summary}, ensure_ascii=False, indent=2))
    print(f"written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
