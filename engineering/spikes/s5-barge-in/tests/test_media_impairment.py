"""E-08's simulated poor network and its CPU sample. Time is faked, so these do not depend on machine load."""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass
from types import SimpleNamespace

import pytest
import sip_rtp
from experiments import container_cpu_percent
from sip_rtp import SipCall, SipCallConfig

FRAME_BYTES = 320
FRAME_S = 0.02
START = 100.0


class FakeTime:
    def __init__(self) -> None:
        self.now = START

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.0)


@dataclass(frozen=True)
class Sent:
    at: float
    sequence: int
    timestamp: int
    payload_bytes: int


def stream(monkeypatch: pytest.MonkeyPatch, frames: int, **impairment: float) -> tuple[list[Sent], float]:
    """Stream `frames` packets on fake time. Returns what was sent and when the stream finished."""
    fake = FakeTime()
    monkeypatch.setattr(sip_rtp.asyncio, "sleep", fake.sleep)
    call = SipCall(SipCallConfig(sip_host="127.0.0.1", to_user="+15550001"), clock=fake.clock)
    sent: list[Sent] = []

    def record(payload: bytes) -> None:
        sent.append(Sent(fake.now, call._rtp.sequence, call._rtp.timestamp, len(payload)))
        call._skip_packet(len(payload))

    monkeypatch.setattr(call, "send_payload", record)
    asyncio.run(call.stream_pcm(bytes(frames * FRAME_BYTES), **impairment))
    return sent, fake.now


def test_a_clean_stream_sends_on_the_20_ms_grid(monkeypatch: pytest.MonkeyPatch) -> None:
    sent, finished = stream(monkeypatch, 50)
    assert len(sent) == 50
    for slot, packet in enumerate(sent):
        assert packet.at == pytest.approx(START + slot * FRAME_S)
    assert finished == pytest.approx(START + 50 * FRAME_S)


def test_jitter_moves_packets_without_building_up(monkeypatch: pytest.MonkeyPatch) -> None:
    sent, finished = stream(monkeypatch, 2000, jitter_ms=30.0, seed=3)
    assert len(sent) == 2000
    lateness = [packet.at - (START + slot * FRAME_S) for slot, packet in enumerate(sent)]
    assert min(lateness) >= -1e-9
    # 2000 packets of up to 30 ms each would drift by many seconds if the delays added up.
    assert max(lateness) <= 0.030 + 1e-9
    assert max(lateness) > 0.020
    assert finished <= START + 2000 * FRAME_S + 0.010 + 1e-9


def test_jittered_packets_stay_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    sent, _ = stream(monkeypatch, 500, jitter_ms=30.0, seed=11)
    times = [packet.at for packet in sent]
    assert times == sorted(times)
    assert [packet.sequence for packet in sent] == list(range(500))


def test_a_lost_packet_still_uses_up_its_sequence_and_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    sent, finished = stream(monkeypatch, 1000, loss_rate=0.2, seed=5)
    sequences = [packet.sequence for packet in sent]
    assert sequences == sorted(set(sequences))
    assert 700 <= len(sent) <= 900
    assert len(sent) < max(sequences) + 1
    for packet in sent:
        assert packet.timestamp == packet.sequence * 160
        assert packet.payload_bytes == 160
    # A lost packet costs its time slot too: the stream's length does not change.
    assert finished == pytest.approx(START + 1000 * FRAME_S)


def test_the_same_seed_repeats_the_pattern_and_another_seed_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, _ = stream(monkeypatch, 300, jitter_ms=30.0, loss_rate=0.1, seed=7)
    again, _ = stream(monkeypatch, 300, jitter_ms=30.0, loss_rate=0.1, seed=7)
    other, _ = stream(monkeypatch, 300, jitter_ms=30.0, loss_rate=0.1, seed=8)
    assert first == again
    assert [packet.sequence for packet in first] != [packet.sequence for packet in other]


def test_cpu_sample_reads_the_docker_percentage() -> None:
    captured: list[list[str]] = []

    def run(command: list[str], **_kwargs):
        captured.append(command)
        return SimpleNamespace(returncode=0, stdout="12.34%\n")

    assert container_cpu_percent("arohha-local-livekit-sip-1", run=run) == pytest.approx(12.34)
    assert captured[0][:3] == ["docker", "stats", "--no-stream"]
    assert captured[0][-1] == "arohha-local-livekit-sip-1"


@pytest.mark.parametrize(
    "completed",
    [
        SimpleNamespace(returncode=1, stdout=""),
        SimpleNamespace(returncode=0, stdout="--\n"),
    ],
)
def test_cpu_sample_is_none_when_docker_has_no_answer(completed: SimpleNamespace) -> None:
    assert container_cpu_percent("gone", run=lambda *_args, **_kwargs: completed) is None


@pytest.mark.parametrize(
    "error", [FileNotFoundError("docker"), subprocess.TimeoutExpired(cmd="docker", timeout=15)]
)
def test_a_failed_cpu_sample_does_not_raise(error: Exception) -> None:
    def run(*_args, **_kwargs):
        raise error

    assert container_cpu_percent("gone", run=run) is None
