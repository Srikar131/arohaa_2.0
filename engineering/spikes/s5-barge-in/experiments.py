"""P0-S5 local measurements: flush tail (E-03), ducking (E-05), media path (E-08), worker attachment (E-09).

Each trial places one call through the local LiveKit SIP service, so the audio the harness captures has
crossed the same bridge a real call would (Opus in the room, the SIP mixer, G.711 RTP). Everything runs in one
process on `perf_counter`. No real call is placed: the far end of the SIP leg is this harness.

These functions need the `media` Docker stack up, so they run under the heavy-step lock, one at a time. E-04
(word truncation with Cartesia and Sarvam) spends money and is added separately with the S5 spend limit.
"""

from __future__ import annotations

import asyncio
import math
import random
import struct
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Final

from gain_stage import DuckingController
from rtp_analysis import (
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


async def media_path_trial(stack: StackEndpoints, queue_ms: int = 100) -> dict[str, Any]:
    """E-08: what reaches the worker from the room, and how long a tone takes to arrive at it."""
    controller = DuckingController(SAMPLE_RATE)

    async def body(worker: ExperimentWorker, call: SipCall) -> dict[str, Any]:
        await asyncio.sleep(0.5)
        sent_at = perf_counter()
        await call.stream_pcm(tone_pcm(0.6))
        await asyncio.sleep(1.0)
        observed = worker.observations
        return {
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


QUEUE_SIZES_MS: Final = _QUEUE_SIZES_MS
START_SECS_SETTINGS: Final = _START_SECS_SETTINGS
