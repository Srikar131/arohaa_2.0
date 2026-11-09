"""G.711, RTP parsing and the analysis of captured packets."""

from __future__ import annotations

import math
import struct

import pytest
from g711 import pcm_to_ulaw, ulaw_silence, ulaw_to_pcm
from rtp_analysis import (
    AudioLevel,
    RtpPacket,
    duck_time_ms,
    flush_tail_ms,
    last_audible_after,
    packet_level_dbfs,
    packet_levels,
    restore_time_ms,
    stream_continuity,
)
from sip_rtp import build_rtp, parse_rtp


def tone_pcm(amplitude: float, samples: int = 160, frequency: float = 1000.0) -> bytes:
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * frequency * n / 8000)))
        for n in range(samples)
    )


def ulaw_tone(amplitude: float) -> bytes:
    return pcm_to_ulaw(tone_pcm(amplitude))


def packet(arrival: float, sequence: int, amplitude: float) -> RtpPacket:
    payload = ulaw_silence(160) if amplitude == 0 else ulaw_tone(amplitude)
    return RtpPacket(
        arrival=arrival, sequence=sequence, timestamp=sequence * 160, ssrc=1, payload_type=0, payload=payload
    )


def test_ulaw_silence_decodes_near_zero() -> None:
    decoded = struct.unpack("<160h", ulaw_to_pcm(ulaw_silence(160)))
    assert max(abs(value) for value in decoded) <= 8


def test_ulaw_round_trip_keeps_a_tone_within_a_small_error() -> None:
    pcm = tone_pcm(10000)
    decoded = ulaw_to_pcm(pcm_to_ulaw(pcm))
    assert len(decoded) == len(pcm)
    original = struct.unpack("<160h", pcm)
    round_trip = struct.unpack("<160h", decoded)
    assert max(abs(a - b) for a, b in zip(original, round_trip, strict=False)) <= 500


def test_ulaw_encodes_one_byte_per_sample() -> None:
    assert len(pcm_to_ulaw(bytes(320))) == 160


def test_tone_level_in_dbfs() -> None:
    level = packet_level_dbfs(ulaw_tone(32767 * 10 ** (-12 / 20)))
    # A sine wave's RMS is 3 dB below its peak.
    assert level == pytest.approx(-15.0, abs=1.0)


def test_silence_level_is_very_low() -> None:
    assert packet_level_dbfs(ulaw_silence(160)) < -60


def test_rtp_round_trip() -> None:
    packet_bytes = build_rtp(sequence=7, timestamp=1120, ssrc=0xABCD1234, payload=b"\xff" * 160)
    parsed = parse_rtp(packet_bytes, arrival=5.0)
    assert parsed is not None
    assert (parsed.sequence, parsed.timestamp, parsed.ssrc, parsed.payload_type) == (7, 1120, 0xABCD1234, 0)
    assert parsed.payload == b"\xff" * 160
    assert parsed.arrival == 5.0


def test_rtp_with_csrc_and_extension_is_parsed() -> None:
    # Version 2, CC=1, extension flag set, payload type 0.
    header = struct.pack("!BBHII", 0x80 | 0x10 | 0x01, 0, 9, 500, 77)
    csrc = struct.pack("!I", 123)
    extension = struct.pack("!HH", 0xBEDE, 1) + b"\x00\x00\x00\x00"
    payload = b"\xaa" * 10
    parsed = parse_rtp(header + csrc + extension + payload, arrival=0.0)
    assert parsed is not None
    assert parsed.payload == payload


def test_rtp_with_padding_is_stripped() -> None:
    header = struct.pack("!BBHII", 0x80 | 0x20, 0, 1, 2, 3)
    parsed = parse_rtp(header + b"\xaa" * 5 + b"\x00\x00\x03", arrival=0.0)
    assert parsed is not None
    assert parsed.payload == b"\xaa" * 5


@pytest.mark.parametrize("data", [b"", b"\x80", b"\x00" * 12, struct.pack("!BBHII", 0x40, 0, 1, 2, 3)])
def test_invalid_rtp_is_ignored(data: bytes) -> None:
    assert parse_rtp(data, arrival=0.0) is None


def test_only_pcmu_counts_as_audio_in_the_levels() -> None:
    packets = [
        RtpPacket(1.0, 1, 0, 1, payload_type=0, payload=ulaw_tone(8000)),
        RtpPacket(1.02, 2, 160, 1, payload_type=101, payload=b"\x00\x01"),  # a telephone-event packet
    ]
    levels = packet_levels(packets)
    assert len(levels) == 1
    assert levels[0].sequence == 1


def test_flush_tail_finds_the_last_audible_packet_after_the_interruption() -> None:
    packets = [packet(10.0 + i * 0.02, i, 10000) for i in range(10)]  # audio until 10.18
    packets += [packet(10.2 + i * 0.02, 10 + i, 0) for i in range(10)]  # then silence
    levels = packet_levels(packets)
    assert last_audible_after(levels, 10.1) == pytest.approx(10.18)
    assert flush_tail_ms(levels, 10.1) == pytest.approx(80.0)


def test_flush_tail_is_none_when_nothing_audible_follows() -> None:
    levels = packet_levels([packet(10.0, 1, 0)])
    assert flush_tail_ms(levels, 9.0) is None


def test_duck_time_finds_the_drop_to_the_ducked_level() -> None:
    packets = [packet(10.0 + i * 0.02, i, 12000) for i in range(25)]  # until 10.48 at full level
    packets += [
        packet(10.5 + i * 0.02, 25 + i, 12000 * 10 ** (-12 / 20)) for i in range(25)
    ]  # then 12 dB lower
    levels = packet_levels(packets)
    assert duck_time_ms(levels, onset_time=10.4) == pytest.approx(100.0, abs=0.01)


def test_duck_time_is_none_when_the_level_never_drops() -> None:
    packets = [packet(10.0 + i * 0.02, i, 12000) for i in range(50)]
    assert duck_time_ms(packet_levels(packets), onset_time=10.5) is None


def test_duck_time_needs_a_baseline_before_the_onset() -> None:
    packets = [packet(10.0 + i * 0.02, i, 12000) for i in range(5)]
    assert duck_time_ms(packet_levels(packets), onset_time=9.0) is None


def test_restore_time_finds_the_return_to_the_earlier_level() -> None:
    levels = [AudioLevel(10.0 + i * 0.02, -15.0, i) for i in range(30)]  # full level until 10.58
    levels += [AudioLevel(10.6 + i * 0.02, -27.0, 30 + i) for i in range(20)]  # ducked until 10.98
    levels += [AudioLevel(11.0 + i * 0.02, -15.0, 50 + i) for i in range(20)]  # restored
    assert restore_time_ms(levels, restore_commanded_at=10.9) == pytest.approx(100.0, abs=0.01)


def test_stream_continuity_counts_loss_reordering_and_gaps() -> None:
    packets = [
        packet(1.00, 1, 8000),
        packet(1.02, 2, 8000),
        packet(1.06, 5, 8000),  # 3 and 4 lost, a 40 ms gap
        packet(1.08, 4, 8000),  # late
        packet(1.10, 6, 0),  # silence
    ]
    result = stream_continuity(packets)
    assert result.packets == 5
    assert result.lost == 2
    assert result.late_or_duplicate == 1
    assert result.max_arrival_gap_ms == pytest.approx(40.0)
    assert result.silence_packets == 1


def test_stream_continuity_handles_sequence_wraparound() -> None:
    packets = [packet(1.00, 65535, 8000), packet(1.02, 0, 8000), packet(1.04, 1, 8000)]
    assert stream_continuity(packets).lost == 0
