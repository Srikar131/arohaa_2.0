"""The parts of the experiment harness that run without Docker, LiveKit or Pipecat."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from experiments import QUEUE_SIZES_MS, START_SECS_SETTINGS, StackEndpoints, tone_pcm
from gain_stage import DuckingController
from run_experiments import ExperimentResult, _summarize_trials
from stack_setup import DEFAULT_DID, DEFAULT_ROOM, StackCredentials, read_stack_credentials
from worker_pipeline import ExperimentWorker, WorkerSettings

CREDENTIALS = StackCredentials("ws://127.0.0.1:7880", "key", "secret")


def worker_with_queue(queue_ms: int) -> ExperimentWorker:
    settings = WorkerSettings(livekit_url="ws://x", token="t", room="r", queue_size_ms=queue_ms)
    return ExperimentWorker(settings, DuckingController())


def test_tone_is_the_requested_length_and_amplitude() -> None:
    pcm = tone_pcm(0.25, amplitude=1000.0)
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    assert len(samples) == 2000
    assert max(abs(value) for value in samples) <= 1000
    assert max(abs(value) for value in samples) > 900


@pytest.mark.parametrize(("queue_ms", "chunks"), [(1000, 4), (200, 4), (100, 4), (50, 4), (0, 1)])
def test_the_unbuffered_path_writes_exactly_10_ms_chunks(queue_ms: int, chunks: int) -> None:
    assert worker_with_queue(queue_ms).chunks_10ms == chunks


def test_the_experiment_plan_covers_every_queue_size_in_the_brief() -> None:
    assert set(QUEUE_SIZES_MS) == {1000, 200, 100, 50, 0}
    assert 0.2 in START_SECS_SETTINGS


def test_stack_endpoints_defaults_are_local() -> None:
    stack = StackEndpoints(credentials=CREDENTIALS)
    assert stack.sip_host == "127.0.0.1"
    assert stack.did == DEFAULT_DID
    assert stack.room == DEFAULT_ROOM


def test_stack_credentials_are_read_without_exposing_values(tmp_path: Path) -> None:
    env_file = tmp_path / "stack.env"
    env_file.write_text(
        'LIVEKIT_API_KEY=abc\nLIVEKIT_API_SECRET="def"\n# comment\nOTHER=1\n', encoding="utf-8"
    )
    credentials = read_stack_credentials(env_file)
    assert credentials == StackCredentials("ws://127.0.0.1:7880", "abc", "def")


def test_missing_stack_credentials_are_refused(tmp_path: Path) -> None:
    env_file = tmp_path / "stack.env"
    env_file.write_text("LIVEKIT_API_KEY=abc\n", encoding="utf-8")
    with pytest.raises(ValueError, match="LIVEKIT_API_SECRET"):
        read_stack_credentials(env_file)


def test_trial_summary_covers_numeric_measurements_only() -> None:
    result = ExperimentResult(
        experiment="e03",
        settings={"queue_ms": 100},
        trials=[
            {"flush_tail_ms": 80.0, "lost_packets": 0, "note": "x", "vad_onset_detected": True},
            {"flush_tail_ms": 100.0, "lost_packets": 2, "note": "y", "vad_onset_detected": False},
        ],
    )
    summary = _summarize_trials(result)
    assert set(summary) == {"flush_tail_ms", "lost_packets"}
    assert summary["flush_tail_ms"]["n"] == 2
    assert summary["flush_tail_ms"]["p50_ms"] == 80.0
    assert summary["flush_tail_ms"]["max_ms"] == 100.0
