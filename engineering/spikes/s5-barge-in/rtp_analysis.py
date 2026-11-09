"""Reads captured RTP: what was audible and when, for the flush, ducking and media-path experiments
(E-03, E-05, E-08).

Everything is computed from packets as received at the local SIP user agent, on the capture's clock, with each
packet decoded to PCM and measured. Packets are not trusted to be in order or complete: gaps in sequence
numbers and in arrival times are reported.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from g711 import ulaw_to_pcm

# Below this level a packet counts as silence. Far below speech and the -12 dB ducked level, and well above
# digital silence.
AUDIBLE_THRESHOLD_DBFS: Final = -50.0
_FULL_SCALE: Final = 32768.0
_SILENCE_DBFS: Final = -120.0


@dataclass(frozen=True)
class RtpPacket:
    """One received RTP packet. `arrival` is seconds on the capture clock."""

    arrival: float
    sequence: int
    timestamp: int
    ssrc: int
    payload_type: int
    payload: bytes


@dataclass(frozen=True)
class AudioLevel:
    """The level of one packet."""

    arrival: float
    level_dbfs: float
    sequence: int


def packet_level_dbfs(payload: bytes) -> float:
    """RMS level of one mu-law payload, in dB relative to full scale."""
    if not payload:
        return _SILENCE_DBFS
    pcm = ulaw_to_pcm(payload)
    samples = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
    if rms <= 0.0:
        return _SILENCE_DBFS
    return 20.0 * math.log10(rms / _FULL_SCALE)


def packet_levels(packets: Sequence[RtpPacket]) -> list[AudioLevel]:
    """Levels of all audio packets (PCMU, payload type 0), in arrival order."""
    return [
        AudioLevel(packet.arrival, packet_level_dbfs(packet.payload), packet.sequence)
        for packet in sorted(packets, key=lambda item: item.arrival)
        if packet.payload_type == 0
    ]


def last_audible_after(levels: Sequence[AudioLevel], moment: float) -> float | None:
    """Arrival time of the last audible packet at or after `moment`, or None if there is none."""
    last: float | None = None
    for level in levels:
        if level.arrival >= moment and level.level_dbfs >= AUDIBLE_THRESHOLD_DBFS:
            last = level.arrival
    return last


def audible_span_seconds(levels: Sequence[AudioLevel], *, packet_s: float = 0.02) -> float:
    """Seconds of audio the caller received: first to last audible packet, plus that last packet's length."""
    audible = [level.arrival for level in levels if level.level_dbfs >= AUDIBLE_THRESHOLD_DBFS]
    if not audible:
        return 0.0
    return audible[-1] - audible[0] + packet_s


def flush_tail_ms(levels: Sequence[AudioLevel], interrupt_time: float) -> float | None:
    """Milliseconds from the interruption to the last audible packet the caller receives."""
    last = last_audible_after(levels, interrupt_time)
    return None if last is None else round((last - interrupt_time) * 1000.0, 2)


def _baseline_level(levels: Sequence[AudioLevel], before: float, window_s: float = 0.4) -> float | None:
    """Average level of the audible packets in the window before `before`."""
    values = [
        level.level_dbfs
        for level in levels
        if before - window_s <= level.arrival < before and level.level_dbfs >= AUDIBLE_THRESHOLD_DBFS
    ]
    return sum(values) / len(values) if values else None


def duck_time_ms(
    levels: Sequence[AudioLevel], onset_time: float, *, reduction_db: float = 10.0
) -> float | None:
    """Milliseconds from the voice onset until the received level has dropped by `reduction_db`.

    The default of 10 dB accepts a -12 dB duck with up to 2 dB of tolerance for codec and measurement error.
    """
    baseline = _baseline_level(levels, onset_time)
    if baseline is None:
        return None
    for level in levels:
        if level.arrival >= onset_time and level.level_dbfs <= baseline - reduction_db:
            return round((level.arrival - onset_time) * 1000.0, 2)
    return None


def restore_time_ms(
    levels: Sequence[AudioLevel], restore_commanded_at: float, *, within_db: float = 3.0
) -> float | None:
    """Milliseconds from the restore command until the level is back within `within_db` of the pre-duck
    level."""
    baseline = _baseline_level(levels, restore_commanded_at - 0.5)
    if baseline is None:
        return None
    for level in levels:
        if level.arrival >= restore_commanded_at and level.level_dbfs >= baseline - within_db:
            return round((level.arrival - restore_commanded_at) * 1000.0, 2)
    return None


@dataclass(frozen=True)
class StreamContinuity:
    """How intact the received audio was."""

    packets: int
    lost: int
    late_or_duplicate: int
    max_arrival_gap_ms: float
    silence_packets: int


def stream_continuity(packets: Sequence[RtpPacket]) -> StreamContinuity:
    """Sequence gaps, arrival gaps and silent packets, for spotting underruns."""
    ordered = sorted(packets, key=lambda packet: packet.arrival)
    lost = 0
    out_of_order = 0
    highest: int | None = None
    max_gap = 0.0
    silence = 0
    for index, packet in enumerate(ordered):
        if packet_level_dbfs(packet.payload) < AUDIBLE_THRESHOLD_DBFS:
            silence += 1
        if index > 0:
            max_gap = max(max_gap, (packet.arrival - ordered[index - 1].arrival) * 1000.0)
        if highest is None:
            highest = packet.sequence
            continue
        difference = (packet.sequence - highest) & 0xFFFF
        if difference == 0 or difference >= 0x8000:
            out_of_order += 1
        else:
            lost += difference - 1
            highest = packet.sequence
    return StreamContinuity(
        packets=len(ordered),
        lost=lost,
        late_or_duplicate=out_of_order,
        max_arrival_gap_ms=round(max_gap, 2),
        silence_packets=silence,
    )
