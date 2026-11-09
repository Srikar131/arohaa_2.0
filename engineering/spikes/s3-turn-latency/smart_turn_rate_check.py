"""Does Smart Turn judge the same sentences differently at 8 kHz and at 16 kHz? (A side check for E-06.)

Smart Turn v3.2 is a 16 kHz model, and Pipecat resamples telephone audio up to feed it. If losing the upper
band were why it calls finished sentences unfinished, the same sentences at 16 kHz would score differently, so
this compares, for every E-06 case:

    8 kHz    the harness's band-limited clip, exactly as the turn runner streams it
    16 kHz   the same text and voice from Sarvam at 16 kHz, not band-limited

Both go through Silero and Smart Turn faster than real time. Neither depends on wall-clock time for this: the
model sees the whole buffered segment either way. The only spend is the Sarvam characters for 16 kHz clips not
already cached under `audio/16k/`, and it needs `--confirm-spend`.

    uv run --isolated --no-project --python 3.12 --with "pipecat-ai==1.15.0" --with httpx python
        engineering/spikes/s3-turn-latency/smart_turn_rate_check.py --env-file "<path to .env.local>"
        --confirm-spend
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import statistics
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import httpx
from audio_tools import read_wav_bytes
from caller_clips import CallerAudioError, CallerAudioRateLimited, prepare_clip, retry_rate_limited
from harness_wiring import load_vendor_keys
from s3_config import (
    AUDIO_DIR,
    LEADING_SILENCE_MS,
    RESULTS_DIR,
    SARVAM_TTS_REST_URL,
    TTS_MODEL_SARVAM,
    LanguageMode,
    spend_guard,
    use_utf8_console,
)
from s3_pricing import UNIT_CHARACTERS, VENDOR_SARVAM, build_guard
from turn_cases import EXPECT_COMPLETE, TurnCase, build_cases
from turn_detection import DetectorEvent, SileroSmartTurnDetector, TurnDetector, TurnVerdict

WIDE_RATE: Final = 16000
NARROW_RATE: Final = 8000
_STOP_SECS: Final = 0.2
_TRAILING_SILENCE_S: Final = 0.6
_FRAME_MS: Final = 20
_HTTP_TIMEOUT_S: Final = 30.0
WIDE_AUDIO_DIR: Final = AUDIO_DIR / "16k"


@dataclass(frozen=True)
class Verdict:
    """What Smart Turn decided for one clip, at its last evaluation."""

    complete: bool
    probability: float | None
    vad_stops: int


@dataclass(frozen=True)
class CaseComparison:
    """One sentence at both sample rates."""

    case_id: str
    language_mode: str
    expected: str
    narrow: Verdict
    wide: Verdict


def split_pcm(pcm: bytes, rate: int) -> list[bytes]:
    """20 ms frames at this rate, padding the last one with silence."""
    frame_bytes = rate * _FRAME_MS // 1000 * 2
    frames = [pcm[index : index + frame_bytes] for index in range(0, len(pcm), frame_bytes)]
    if frames and len(frames[-1]) < frame_bytes:
        frames[-1] = frames[-1] + bytes(frame_bytes - len(frames[-1]))
    return frames


async def judge(detector: TurnDetector, frames: Sequence[bytes], rate: int) -> Verdict:
    """Play the frames and some silence through the detector, asking Smart Turn at every VAD stop."""
    detector.begin_turn(0)
    silence = bytes(rate * _FRAME_MS // 1000 * 2)
    trailing = [silence] * round(_TRAILING_SILENCE_S * 1000 / _FRAME_MS)
    stops = 0
    probability: float | None = None
    for frame in [*frames, *trailing]:
        for event in await detector.on_frame(frame):
            if event is DetectorEvent.VAD_STOPPED:
                stops += 1
                verdict = await detector.evaluate_turn()
                probability = getattr(detector, "last_probability", None)
                if verdict is TurnVerdict.COMPLETE:
                    return Verdict(True, probability, stops)
    return Verdict(False, probability, stops)


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 3) if values else None


def summarize(comparisons: Sequence[CaseComparison]) -> dict[str, Any]:
    """Per language: how often each rate called finished sentences complete and held unfinished ones."""
    summary: dict[str, Any] = {}
    languages = sorted({comparison.language_mode for comparison in comparisons})
    for language in [*languages, "all"]:
        rows = [c for c in comparisons if language == "all" or c.language_mode == language]
        finished = [c for c in rows if c.expected == EXPECT_COMPLETE]
        unfinished = [c for c in rows if c.expected != EXPECT_COMPLETE]
        summary[language] = {
            "finished_total": len(finished),
            "finished_called_complete_8k": sum(c.narrow.complete for c in finished),
            "finished_called_complete_16k": sum(c.wide.complete for c in finished),
            "unfinished_total": len(unfinished),
            "unfinished_held_8k": sum(not c.narrow.complete for c in unfinished),
            "unfinished_held_16k": sum(not c.wide.complete for c in unfinished),
            "same_verdict_at_both_rates": sum(c.narrow.complete == c.wide.complete for c in rows),
            "median_probability_finished_8k": _median(
                [c.narrow.probability for c in finished if c.narrow.probability is not None]
            ),
            "median_probability_finished_16k": _median(
                [c.wide.probability for c in finished if c.wide.probability is not None]
            ),
            "median_probability_unfinished_8k": _median(
                [c.narrow.probability for c in unfinished if c.narrow.probability is not None]
            ),
            "median_probability_unfinished_16k": _median(
                [c.wide.probability for c in unfinished if c.wide.probability is not None]
            ),
        }
    return summary


def render(summary: Mapping[str, Any]) -> str:
    header = (
        "| language | finished called complete, 8 kHz | 16 kHz | unfinished held, 8 kHz | 16 kHz | "
        "same verdict at both | median P(complete) finished, 8 kHz | 16 kHz |"
    )
    lines = [header, "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for language, row in summary.items():
        finished = row["finished_total"]
        unfinished = row["unfinished_total"]
        lines.append(
            f"| {language} | {row['finished_called_complete_8k']}/{finished} | "
            f"{row['finished_called_complete_16k']}/{finished} | "
            f"{row['unfinished_held_8k']}/{unfinished} | {row['unfinished_held_16k']}/{unfinished} | "
            f"{row['same_verdict_at_both_rates']}/{finished + unfinished} | "
            f"{row['median_probability_finished_8k']} | {row['median_probability_finished_16k']} |"
        )
    return "\n".join(lines)


def wide_clip_path(case: TurnCase, audio_dir: Path = WIDE_AUDIO_DIR) -> Path:
    language = case.language
    digest = hashlib.sha256(
        f"{TTS_MODEL_SARVAM}|{language.caller_voice}|{language.language_code}|{WIDE_RATE}|{case.text}".encode()
    ).hexdigest()
    return audio_dir / f"{digest[:24]}.wav"


def _generate_wide_wav(
    client: httpx.Client, api_key: str, text: str, language: LanguageMode, guard: spend_guard.SpendGuard
) -> bytes:
    """Sarvam's REST TTS at 16 kHz, through the spend guard."""
    characters = len(text)
    with guard.paid_call(
        VENDOR_SARVAM, TTS_MODEL_SARVAM, {UNIT_CHARACTERS: characters}, note="16 kHz check clip"
    ) as call:
        response = client.post(
            SARVAM_TTS_REST_URL,
            headers={"api-subscription-key": api_key, "Content-Type": "application/json"},
            json={
                "text": text,
                "language_code": language.language_code,
                "speaker": language.caller_voice,
                "model": TTS_MODEL_SARVAM,
                "speech_sample_rate": WIDE_RATE,
                "output_audio_codec": "wav",
            },
            timeout=_HTTP_TIMEOUT_S,
        )
        if response.status_code != 200:
            call.not_billed(f"HTTP {response.status_code}")
            error = CallerAudioRateLimited if response.status_code == 429 else CallerAudioError
            raise error(f"16 kHz TTS HTTP {response.status_code}: {response.text[:300]}")
        call.actual({UNIT_CHARACTERS: characters})
        payload = response.json()
    audios = payload.get("audios")
    if not isinstance(audios, list) or not audios:
        raise CallerAudioError("16 kHz TTS response has no audio")
    return base64.b64decode(audios[0])


def wide_frames(
    case: TurnCase, client: httpx.Client, api_key: str, guard: spend_guard.SpendGuard, *, may_spend: bool
) -> list[bytes]:
    """The case's 16 kHz frames, generating and caching the clip on first use."""
    path = wide_clip_path(case)
    if path.is_file():
        wav_bytes = path.read_bytes()
    else:
        if not may_spend:
            raise CallerAudioError(f"{path.name} is not cached and --confirm-spend was not given")
        wav_bytes = retry_rate_limited(
            lambda: _generate_wide_wav(client, api_key, case.text, case.language, guard)
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wav_bytes)
    pcm, rate = read_wav_bytes(wav_bytes)
    if rate != WIDE_RATE:
        raise CallerAudioError(f"expected {WIDE_RATE} Hz audio, got {rate} Hz")
    lead_in = bytes(WIDE_RATE * LEADING_SILENCE_MS // 1000 * 2)
    return split_pcm(lead_in + pcm, WIDE_RATE)


def select_cases(
    cases: Sequence[TurnCase], languages: Sequence[str] | None, *, finished_only: bool
) -> list[TurnCase]:
    """The cases to compare, so a quick check can stay small."""
    return [
        case
        for case in cases
        if (not languages or case.language.mode in languages)
        and (not finished_only or case.expected == EXPECT_COMPLETE)
    ]


async def run_all(args: argparse.Namespace, guard: spend_guard.SpendGuard) -> list[CaseComparison]:
    keys = load_vendor_keys(args.env_file)
    cases = select_cases(build_cases(), args.languages, finished_only=args.finished_only)
    narrow_detector = SileroSmartTurnDetector(_STOP_SECS, sample_rate=NARROW_RATE)
    wide_detector = SileroSmartTurnDetector(_STOP_SECS, sample_rate=WIDE_RATE)
    comparisons: list[CaseComparison] = []
    try:
        with httpx.Client(timeout=_HTTP_TIMEOUT_S) as client:
            for case in cases:
                clip = prepare_clip(case.text, case.language, client=client, api_key=keys.sarvam, guard=guard)
                wide = wide_frames(case, client, keys.sarvam, guard, may_spend=args.confirm_spend)
                comparisons.append(
                    CaseComparison(
                        case_id=case.case_id,
                        language_mode=case.language.mode,
                        expected=case.expected,
                        narrow=await judge(narrow_detector, clip.frames, NARROW_RATE),
                        wide=await judge(wide_detector, wide, WIDE_RATE),
                    )
                )
    finally:
        await narrow_detector.close()
        await wide_detector.close()
    return comparisons


def main(argv: list[str] | None = None) -> int:
    use_utf8_console()
    parser = argparse.ArgumentParser(
        description="Compare Smart Turn at 8 kHz and 16 kHz on the E-06 sentences."
    )
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--confirm-spend", action="store_true", help="allow generating missing 16 kHz clips")
    parser.add_argument("--languages", nargs="*", default=None, help="only these language modes")
    parser.add_argument("--finished-only", action="store_true", help="only the finished sentences")
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    args = parser.parse_args(argv)

    guard = build_guard()
    comparisons = asyncio.run(run_all(args, guard))
    summary = summarize(comparisons)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    args.results_dir.mkdir(parents=True, exist_ok=True)
    path = args.results_dir / f"smart-turn-rate-check-{stamp}.json"
    payload = {
        "note": "Smart Turn v3.2 verdicts on the E-06 sentences at 8 kHz (telephone) and 16 kHz (full band).",
        "summary": summary,
        "cases": [asdict(comparison) for comparison in comparisons],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(render(summary))
    print(f"written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
