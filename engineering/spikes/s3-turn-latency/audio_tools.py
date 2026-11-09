"""PCM helpers for the synthetic caller audio. Standard library only, so the harness stays light."""

from __future__ import annotations

import io
import math
import sys
import wave
from array import array
from pathlib import Path
from typing import Final

SAMPLE_RATE: Final = 8000
SAMPLE_BYTES: Final = 2
FRAME_MS: Final = 20
FRAME_SAMPLES: Final = SAMPLE_RATE * FRAME_MS // 1000
FRAME_BYTES: Final = FRAME_SAMPLES * SAMPLE_BYTES
SILENCE_FRAME: Final = bytes(FRAME_BYTES)

#: Telephone voiceband edges in Hz, for the 8 kHz band-limiting step.
TELEPHONE_LOW_HZ: Final = 300.0
TELEPHONE_HIGH_HZ: Final = 3400.0
_BUTTERWORTH_Q: Final = 1.0 / math.sqrt(2.0)
_INT16_MIN: Final = -32768
_INT16_MAX: Final = 32767


def _to_samples(pcm: bytes) -> array:
    """Native-order signed 16-bit samples from little-endian PCM."""
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def _from_samples(samples: array) -> bytes:
    if sys.byteorder == "big":
        samples = array("h", samples)
        samples.byteswap()
    return samples.tobytes()


def read_wav_bytes(data: bytes) -> tuple[bytes, int]:
    """Mono 16-bit PCM and its sample rate from WAV bytes. Refuses anything else."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        if wav.getnchannels() != 1:
            raise ValueError(f"expected mono audio, got {wav.getnchannels()} channels")
        if wav.getsampwidth() != SAMPLE_BYTES:
            raise ValueError(f"expected 16-bit audio, got {wav.getsampwidth() * 8}-bit")
        rate = wav.getframerate()
        pcm = wav.readframes(wav.getnframes())
    return pcm, rate


def write_wav(path: Path, pcm: bytes, rate: int = SAMPLE_RATE) -> None:
    """Write mono 16-bit PCM as a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_BYTES)
        wav.setframerate(rate)
        wav.writeframes(pcm)


def pcm_duration_s(pcm: bytes, rate: int = SAMPLE_RATE) -> float:
    return len(pcm) / (SAMPLE_BYTES * rate)


def _biquad_coefficients(kind: str, cutoff_hz: float, rate: int) -> tuple[float, float, float, float, float]:
    """Normalized biquad coefficients from the Audio EQ Cookbook (R. Bristow-Johnson)."""
    omega = 2.0 * math.pi * cutoff_hz / rate
    alpha = math.sin(omega) / (2.0 * _BUTTERWORTH_Q)
    cos_omega = math.cos(omega)
    if kind == "lowpass":
        b0 = (1.0 - cos_omega) / 2.0
        b1 = 1.0 - cos_omega
        b2 = b0
    elif kind == "highpass":
        b0 = (1.0 + cos_omega) / 2.0
        b1 = -(1.0 + cos_omega)
        b2 = b0
    else:
        raise ValueError(f"unknown filter kind {kind!r}")
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_omega
    a2 = 1.0 - alpha
    return b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0


def _apply_biquad(values: list[float], coefficients: tuple[float, float, float, float, float]) -> list[float]:
    b0, b1, b2, a1, a2 = coefficients
    x1 = x2 = y1 = y2 = 0.0
    output: list[float] = []
    append = output.append
    for x0 in values:
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1 = x1, x0
        y2, y1 = y1, y0
        append(y0)
    return output


def band_limit_telephony(pcm: bytes, rate: int = SAMPLE_RATE) -> bytes:
    """Band-limit to the telephone voiceband: a second-order high-pass and low-pass in series."""
    values = [float(sample) for sample in _to_samples(pcm)]
    values = _apply_biquad(values, _biquad_coefficients("highpass", TELEPHONE_LOW_HZ, rate))
    values = _apply_biquad(values, _biquad_coefficients("lowpass", TELEPHONE_HIGH_HZ, rate))
    limited = array("h", (max(_INT16_MIN, min(_INT16_MAX, round(value))) for value in values))
    return _from_samples(limited)


def find_voice_end_sample(
    pcm: bytes,
    rate: int = SAMPLE_RATE,
    *,
    window_ms: float = 5.0,
    relative_threshold_db: float = -40.0,
) -> int:
    """The sample index just past the last voiced sample of a clean clip.

    A sliding window's energy is compared with the loudest window in the clip, to find the last window that
    holds speech. Within that window, the voice ends at the last sample at or above the same relative level,
    so `t0` is exact to a few samples at 8 kHz. Raises `ValueError` when the clip has no energy at all.
    """
    samples = _to_samples(pcm)
    window = max(1, round(rate * window_ms / 1000))
    if len(samples) < window:
        raise ValueError("clip is shorter than one analysis window")

    cumulative = [0.0] * (len(samples) + 1)
    total = 0.0
    for index, sample in enumerate(samples):
        total += float(sample) * float(sample)
        cumulative[index + 1] = total

    def window_energy(end: int) -> float:
        return cumulative[end] - cumulative[end - window]

    peak = max(window_energy(end) for end in range(window, len(samples) + 1))
    if peak <= 0.0:
        raise ValueError("clip is silent")
    threshold = peak * 10.0 ** (relative_threshold_db / 10.0)
    amplitude_floor = math.sqrt(threshold / window)
    for end in range(len(samples), window - 1, -1):
        if window_energy(end) >= threshold:
            for index in range(end - 1, end - window - 1, -1):
                if abs(samples[index]) >= amplitude_floor:
                    return index + 1
            return end
    raise ValueError("no voiced window found")


def split_frames(pcm: bytes) -> list[bytes]:
    """Split PCM into 20 ms frames, padding the last one with silence."""
    frames = [pcm[index : index + FRAME_BYTES] for index in range(0, len(pcm), FRAME_BYTES)]
    if frames and len(frames[-1]) < FRAME_BYTES:
        frames[-1] = frames[-1] + bytes(FRAME_BYTES - len(frames[-1]))
    return frames
