"""PCM helpers: WAV round trips, the telephone band, the voice-end sample and 20 ms framing."""

from __future__ import annotations

import io
import math
import struct
import wave

import pytest
from audio_tools import (
    FRAME_BYTES,
    SAMPLE_RATE,
    band_limit_telephony,
    find_voice_end_sample,
    pcm_duration_s,
    read_wav_bytes,
    split_frames,
    write_wav,
)


def tone(frequency: float, seconds: float, amplitude: float = 12000.0) -> bytes:
    samples = int(seconds * SAMPLE_RATE)
    return b"".join(
        struct.pack("<h", int(amplitude * math.sin(2 * math.pi * frequency * n / SAMPLE_RATE)))
        for n in range(samples)
    )


def rms(pcm: bytes) -> float:
    values = struct.unpack(f"<{len(pcm) // 2}h", pcm)
    return math.sqrt(sum(value * value for value in values) / len(values))


def wav_bytes(pcm: bytes, rate: int = SAMPLE_RATE, channels: int = 1, width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(pcm)
    return buffer.getvalue()


def test_read_wav_bytes_returns_pcm_and_rate() -> None:
    pcm = tone(1000, 0.02)
    assert read_wav_bytes(wav_bytes(pcm)) == (pcm, SAMPLE_RATE)


def test_read_wav_refuses_stereo_and_8_bit() -> None:
    with pytest.raises(ValueError, match="mono"):
        read_wav_bytes(wav_bytes(b"\x00\x00\x00\x00", channels=2))
    with pytest.raises(ValueError, match="16-bit"):
        read_wav_bytes(wav_bytes(b"\x00\x00", width=1))


def test_write_wav_round_trip(tmp_path) -> None:
    pcm = tone(440, 0.01)
    target = tmp_path / "out" / "a.wav"
    write_wav(target, pcm)
    assert read_wav_bytes(target.read_bytes()) == (pcm, SAMPLE_RATE)


def test_duration() -> None:
    assert pcm_duration_s(bytes(16000)) == pytest.approx(1.0)


def test_band_limit_keeps_speech_and_removes_rumble() -> None:
    speech_band = band_limit_telephony(tone(1000, 0.5))
    rumble = band_limit_telephony(tone(60, 0.5))
    assert rms(speech_band) > 0.9 * rms(tone(1000, 0.5))
    assert rms(rumble) < 0.2 * rms(tone(60, 0.5))


def test_band_limit_keeps_the_length() -> None:
    pcm = tone(1000, 0.123)
    assert len(band_limit_telephony(pcm)) == len(pcm)


def test_voice_end_of_a_tone_followed_by_silence() -> None:
    pcm = tone(1000, 1.0) + bytes(SAMPLE_RATE)
    end = find_voice_end_sample(pcm)
    assert abs(end - SAMPLE_RATE) <= 8  # within one 5 ms analysis window, 40 samples, in fact far closer


def test_voice_end_ignores_a_very_quiet_tail() -> None:
    pcm = tone(1000, 0.5, amplitude=12000) + tone(1000, 0.3, amplitude=30)
    end = find_voice_end_sample(pcm)
    assert abs(end - 4000) <= 40


def test_voice_end_when_the_clip_never_goes_silent() -> None:
    pcm = tone(800, 0.25)
    assert find_voice_end_sample(pcm) == len(pcm) // 2


def test_voice_end_refuses_silence() -> None:
    with pytest.raises(ValueError, match="silent"):
        find_voice_end_sample(bytes(4000))


def test_split_frames_pads_the_last_frame() -> None:
    frames = split_frames(bytes(FRAME_BYTES + 10))
    assert len(frames) == 2
    assert all(len(frame) == FRAME_BYTES for frame in frames)


def test_split_frames_of_empty_audio() -> None:
    assert split_frames(b"") == []
