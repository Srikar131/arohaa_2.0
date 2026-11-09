"""P0-S5 local measurements: flush tail (E-03), word truncation (E-04), ducking (E-05), media path (E-08) and
worker attachment (E-09).

Each trial places one call through the local LiveKit SIP service, so the audio the harness captures has
crossed the same bridge a real call would (Opus in the room, the SIP mixer, G.711 RTP). Everything runs in one
process on `perf_counter`. No real call is placed: the far end of the SIP leg is this harness.

These functions need the `media` Docker stack up, so they run under the heavy-step lock, one at a time. Only
E-04 spends money: it synthesizes its synthetic speech once with Cartesia and Sarvam, under the S5 limit.
"""

from __future__ import annotations

import asyncio
import math
import random
import struct
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Final

from gain_stage import DuckingController
from playback_tracker import PlaybackTracker, TruncationResult, WordTiming
from rtp_analysis import (
    audible_span_seconds,
    duck_time_ms,
    flush_tail_ms,
    packet_levels,
    restore_time_ms,
    stream_continuity,
)
from s5_config import SAMPLE_RATE
from sip_rtp import SipCall, SipCallConfig
from stack_setup import StackCredentials
from worker_pipeline import ExperimentWorker, WorkerSettings, build_access_token

_TONE_FREQUENCY_HZ: Final = 800.0
_TONE_AMPLITUDE: Final = 12000.0
_SETTLE_S: Final = 1.5
_QUEUE_SIZES_MS: Final = (1000, 200, 100, 50, 0)
_START_SECS_SETTINGS: Final = (0.2, 0.1, 0.05)


def tone_pcm(seconds: float, *, amplitude: float = _TONE_AMPLITUDE, rate: int = SAMPLE_RATE) -> bytes:
    """A steady tone as 16-bit PCM: known audio whose level can be read from the captured RTP."""
    samples = int(seconds * rate)
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * _TONE_FREQUENCY_HZ * n / rate)))
        for n in range(samples)
    )


@dataclass(frozen=True)
class StackEndpoints:
    """Where the local stack listens and how the host is reached from inside its containers."""

    credentials: StackCredentials
    sip_host: str = "127.0.0.1"
    sip_port: int = 5060
    did: str = "+15550000001"
    room: str = "s5-experiment-room"
    #: The address written into SDP so the SIP container can send RTP back to this harness: Docker Desktop's
    #: host gateway as seen from a container. SDP needs a literal IP address, not a host name.
    media_advertise_ip: str = "192.168.65.254"
    #: The compose project and service names of the SIP bridge, for sampling its CPU in E-08.
    sip_container: str = "arohha-local-livekit-sip-1"


def _worker_settings(stack: StackEndpoints, queue_ms: int, vad_start_secs: float) -> WorkerSettings:
    credentials = stack.credentials
    token = build_access_token(credentials.api_key, credentials.api_secret, stack.room)
    return WorkerSettings(
        livekit_url=credentials.livekit_url,
        token=token,
        room=stack.room,
        queue_size_ms=queue_ms,
        vad_start_secs=vad_start_secs,
    )


def _sip_call(stack: StackEndpoints) -> SipCall:
    return SipCall(
        SipCallConfig(
            sip_host=stack.sip_host,
            sip_port=stack.sip_port,
            to_user=stack.did,
            media_advertise_ip=stack.media_advertise_ip,
            media_target_host="127.0.0.1",
        )
    )


async def _with_call_and_worker(
    stack: StackEndpoints,
    queue_ms: int,
    vad_start_secs: float,
    controller: DuckingController,
    body: Any,
) -> dict[str, Any]:
    """Start the worker and the call, keep the call's media flowing, run `body`, and always tear down."""
    worker = ExperimentWorker(_worker_settings(stack, queue_ms, vad_start_secs), controller)
    call = _sip_call(stack)
    keepalive: asyncio.Task[None] | None = None
    try:
        await worker.start()
        await call.connect()
        keepalive = asyncio.create_task(call.stream_silence(60.0))
        await asyncio.sleep(_SETTLE_S)
        return await body(worker, call)
    finally:
        if keepalive is not None:
            keepalive.cancel()
        await call.hang_up()
        await worker.stop()


async def flush_trial(stack: StackEndpoints, queue_ms: int) -> dict[str, Any]:
    """E-03: play known audio, interrupt it mid-way, and read when audible RTP stopped arriving."""
    controller = DuckingController(SAMPLE_RATE)

    async def body(worker: ExperimentWorker, call: SipCall) -> dict[str, Any]:
        await worker.play(tone_pcm(4.0))
        await asyncio.sleep(1.5 + random.uniform(0.0, 0.5))  # noqa: S311 (scheduling jitter, not security)
        raised_at = await worker.interrupt()
        await asyncio.sleep(1.5)
        levels = packet_levels(call.captured_packets)
        continuity = stream_continuity(call.captured_packets)
        return {
            "queue_ms": queue_ms,
            "flush_tail_ms": flush_tail_ms(levels, raised_at),
            "packets": continuity.packets,
            "lost_packets": continuity.lost,
            "late_or_duplicate": continuity.late_or_duplicate,
            "max_arrival_gap_ms": continuity.max_arrival_gap_ms,
        }

    return await _with_call_and_worker(stack, queue_ms, 0.2, controller, body)


async def duck_trial(stack: StackEndpoints, queue_ms: int, vad_start_secs: float) -> dict[str, Any]:
    """E-05: the caller starts speaking over the assistant; measure VAD onset to the -12 dB drop in RTP."""
    onsets: list[float] = []
    controller = DuckingController(SAMPLE_RATE)

    def on_onset(moment: float) -> None:
        onsets.append(moment)
        controller.duck()

    worker = ExperimentWorker(
        _worker_settings(stack, queue_ms, vad_start_secs), controller, on_vad_onset=on_onset
    )
    call = _sip_call(stack)
    keepalive: asyncio.Task[None] | None = None
    try:
        await worker.start()
        await call.connect()
        keepalive = asyncio.create_task(call.stream_silence(60.0))
        await asyncio.sleep(_SETTLE_S)
        await worker.play(tone_pcm(5.0))
        await asyncio.sleep(1.5)
        keepalive.cancel()
        caller_voice_at = perf_counter()
        await call.stream_pcm(tone_pcm(0.8, amplitude=9000.0))
        keepalive = asyncio.create_task(call.stream_silence(30.0))
        await asyncio.sleep(1.0)
        restore_commanded_at = perf_counter()
        controller.restore()
        await asyncio.sleep(1.0)
        levels = packet_levels(call.captured_packets)
        onset = onsets[0] if onsets else None
        return {
            "queue_ms": queue_ms,
            "vad_start_secs": vad_start_secs,
            "vad_onset_detected": onset is not None,
            "voice_to_vad_onset_ms": round((onset - caller_voice_at) * 1000.0, 2)
            if onset is not None
            else None,
            "vad_onset_to_duck_rtp_ms": duck_time_ms(levels, onset) if onset is not None else None,
            "voice_to_duck_rtp_ms": duck_time_ms(levels, caller_voice_at),
            "restore_ms": restore_time_ms(levels, restore_commanded_at),
        }
    finally:
        if keepalive is not None:
            keepalive.cancel()
        await call.hang_up()
        await worker.stop()


def container_cpu_percent(container: str, run: Any = subprocess.run) -> float | None:
    """The container's CPU use right now, from `docker stats`, or None if it cannot be read.

    A failed sample must not end a trial, so a missing `docker` or a timeout also gives None.
    """
    try:
        completed = run(
            ["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}}", container],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        return float(completed.stdout.strip().rstrip("%"))
    except ValueError:
        return None


async def media_path_trial(
    stack: StackEndpoints,
    queue_ms: int = 100,
    *,
    jitter_ms: float = 0.0,
    loss_rate: float = 0.0,
    seed: int = 0,
) -> dict[str, Any]:
    """E-08: what reaches the worker from the room, and how long a tone takes to arrive at it."""
    controller = DuckingController(SAMPLE_RATE)

    async def body(worker: ExperimentWorker, call: SipCall) -> dict[str, Any]:
        await asyncio.sleep(0.5)
        sent_at = perf_counter()
        cpu_sample = asyncio.create_task(asyncio.to_thread(container_cpu_percent, stack.sip_container))
        await call.stream_pcm(tone_pcm(0.6), jitter_ms=jitter_ms, loss_rate=loss_rate, seed=seed)
        await asyncio.sleep(1.0)
        observed = worker.observations
        return {
            "jitter_ms": jitter_ms,
            "loss_rate": loss_rate,
            "sip_container_cpu_percent": await cpu_sample,
            "frames_seen": observed.frames,
            "frame_sizes_bytes": sorted(observed.frame_sizes),
            "sample_rates_hz": sorted(observed.sample_rates),
            "tone_sent_to_first_voice_ms": (
                round((observed.first_voice_at - sent_at) * 1000.0, 2)
                if observed.first_voice_at is not None
                else None
            ),
            "note": "Includes the VAD start window; subtract it for the bridge's own share.",
        }

    return await _with_call_and_worker(stack, queue_ms, 0.2, controller, body)


async def attachment_trial(stack: StackEndpoints, poll_interval_s: float = 0.02) -> dict[str, Any]:
    """E-09: from INVITE to a worker in the room, and that exactly one worker ends up in the room."""
    from livekit import api

    credentials = stack.credentials
    http_url = credentials.livekit_url.replace("ws://", "http://").replace("wss://", "https://")
    client = api.LiveKitAPI(http_url, credentials.api_key, credentials.api_secret)
    controller = DuckingController(SAMPLE_RATE)
    call = _sip_call(stack)
    worker = ExperimentWorker(_worker_settings(stack, 100, 0.2), controller)

    async def participants() -> list[Any]:
        response = await client.room.list_participants(api.ListParticipantsRequest(room=stack.room))
        return list(response.participants)

    try:
        invite_task = asyncio.create_task(call.connect())
        invited_at = perf_counter()
        sip_joined_at: float | None = None
        deadline = invited_at + 20.0
        while sip_joined_at is None and perf_counter() < deadline:
            people = await participants()
            if any(person.identity != "arohha-s5-worker" for person in people):
                sip_joined_at = perf_counter()
                break
            await asyncio.sleep(poll_interval_s)
        await worker.start()
        worker_joined_at = perf_counter()
        await asyncio.wait_for(invite_task, 20.0)
        await asyncio.sleep(0.5)
        people = await participants()
        workers = sum(1 for person in people if person.identity == "arohha-s5-worker")
        return {
            "invite_to_sip_participant_ms": (
                round((sip_joined_at - invited_at) * 1000.0, 2) if sip_joined_at is not None else None
            ),
            "invite_to_worker_joined_ms": round((worker_joined_at - invited_at) * 1000.0, 2),
            "workers_in_room": workers,
            "note": "Polling the server API stands in for the webhook dispatcher, which is not built yet.",
        }
    finally:
        await call.hang_up()
        await worker.stop()
        await client.aclose()


@dataclass(frozen=True)
class ClauseAudio:
    """One clause of speech, synthesized ahead of the trial so its place in the audio is known exactly."""

    text: str
    pcm: bytes
    word_timings: tuple[WordTiming, ...] | None = None

    @property
    def duration_s(self) -> float:
        return len(self.pcm) / (2 * SAMPLE_RATE)


def _word_ends(clauses: Sequence[ClauseAudio]) -> list[float]:
    """Where each word of the speech ends, in seconds from the first sample.

    With word timestamps every word has its own end. Without them (Sarvam), every word of a clause ends with
    the clause, which is the granularity the transcript can be truncated at.
    """
    position = 0.0
    ends: list[float] = []
    for clause in clauses:
        if clause.word_timings is not None:
            ends.extend(position + timing.end_s for timing in clause.word_timings)
        else:
            ends.extend([position + clause.duration_s] * len(clause.text.split()))
        position += clause.duration_s
    return ends


def compare_committed_to_heard(
    result: TruncationResult, clauses: Sequence[ClauseAudio], heard_seconds: float
) -> dict[str, Any]:
    """Compare what the transcript kept with what the captured audio shows the caller received (E-04).

    The kept text is always a leading part of the speech, so comparing word counts is enough. Overshoot is
    the rejection trigger: a word kept that the caller never heard.
    """
    ends = _word_ends(clauses)
    committed = len(result.committed_text.split())
    heard = sum(1 for end in ends if end <= heard_seconds)
    committed_end = ends[committed - 1] if committed else 0.0
    return {
        "method": result.method,
        "committed_words": committed,
        "heard_words": heard,
        "overshoot_words": max(0, committed - heard),
        "undershoot_words": max(0, heard - committed),
        "overshoot_ms": round(max(0.0, committed_end - heard_seconds) * 1000.0, 1),
        "undershoot_ms": round(max(0.0, heard_seconds - committed_end) * 1000.0, 1),
        "heard_seconds": round(heard_seconds, 3),
        "estimated_played_s": result.played_position_s,
    }


async def truncation_trial(
    stack: StackEndpoints,
    clauses: Sequence[ClauseAudio],
    *,
    queue_ms: int,
    downstream_offset_s: float,
    interrupt_after_s: float,
) -> dict[str, Any]:
    """E-04: interrupt known speech, truncate the transcript, and compare with the audio received."""
    controller = DuckingController(SAMPLE_RATE)
    tracker = PlaybackTracker(downstream_offset_s=downstream_offset_s)
    position = 0.0
    speech = bytearray()
    for clause in clauses:
        tracker.add_planned_clause(
            clause.text,
            start_s=position,
            end_s=position + clause.duration_s,
            word_timings=clause.word_timings,
        )
        speech.extend(clause.pcm)
        position += clause.duration_s

    async def body(worker: ExperimentWorker, call: SipCall) -> dict[str, Any]:
        await worker.play(bytes(speech))
        await asyncio.sleep(interrupt_after_s)
        queued_s = worker.local_queue_seconds()
        handed_off_s = controller.speech_bytes_processed / (2 * SAMPLE_RATE)
        await worker.interrupt()
        await asyncio.sleep(1.5)
        tracker.set_handed_off_total(handed_off_s)
        result = tracker.truncate(queued_s)
        levels = packet_levels(call.captured_packets)
        comparison = compare_committed_to_heard(result, clauses, audible_span_seconds(levels))
        comparison.update(
            {
                "queue_ms": queue_ms,
                "interrupt_after_s": interrupt_after_s,
                "handed_off_s": round(handed_off_s, 3),
                "queued_s": round(queued_s, 3),
                "committed_text": result.committed_text,
            }
        )
        return comparison

    return await _with_call_and_worker(stack, queue_ms, 0.2, controller, body)


QUEUE_SIZES_MS: Final = _QUEUE_SIZES_MS
START_SECS_SETTINGS: Final = _START_SECS_SETTINGS
