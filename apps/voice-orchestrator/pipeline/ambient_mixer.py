"""Continuous background ambient sound mixer for natural real-time phone and browser calls.

Generates (or loads from ``assets/ambient/<preset>.wav``) seamless 24 kHz mono PCM16 office
ambience loops and mixes them cleanly with outgoing agent speech at low background volume so
pauses and conversation feel like a live office environment rather than sterile digital silence.
"""

from __future__ import annotations

import array
import math
import random
import wave
from pathlib import Path
from typing import Final

AMBIENT_PRESETS: Final[dict[str, tuple[str, str]]] = {
    "NONE": ("Silent (No Background)", "Pure clean studio voice with silent pauses."),
    "OFFICE_AMBIENCE": ("Soft Office Room Tone", "Subtle natural office air and quiet room ambience."),
    "OFFICE_TYPING": ("Office + Subtle Typing", "Gentle office room tone with soft distant keyboard clicks."),
    "CALL_CENTER_SOFT": (
        "Gentle Workspace Hum",
        "Warm low-volume office murmur and soft workspace ambience.",
    ),
}
AMBIENT_VOLUME_MIN: Final = 0.0
AMBIENT_VOLUME_MAX: Final = 0.25
AMBIENT_VOLUME_DEFAULT: Final = 0.08

_ASSETS_DIR: Final = Path(__file__).resolve().parents[1] / "assets" / "ambient"
_BASE_LOOP_CACHE: dict[tuple[str, int], array.array[int]] = {}


def normalize_ambient_preset(preset: str | None) -> str:
    candidate = str(preset or "NONE").strip().upper()
    return candidate if candidate in AMBIENT_PRESETS else "NONE"


def clamp_ambient_volume(volume: float | int | None) -> float:
    if volume is None or isinstance(volume, bool):
        return AMBIENT_VOLUME_DEFAULT
    try:
        parsed = float(volume)
    except (TypeError, ValueError):
        return AMBIENT_VOLUME_DEFAULT
    if not math.isfinite(parsed):
        return AMBIENT_VOLUME_DEFAULT
    return max(AMBIENT_VOLUME_MIN, min(AMBIENT_VOLUME_MAX, round(parsed, 3)))


def mix_pcm16(primary: bytes, secondary: bytes) -> bytes:
    """Mix two little-endian signed 16-bit PCM buffers with strict [-32768, 32767] clamping."""
    if not secondary:
        return primary
    if not primary:
        return secondary
    a = array.array("h")
    b = array.array("h")
    a.frombytes(primary[: len(primary) - len(primary) % 2])
    b.frombytes(secondary[: len(secondary) - len(secondary) % 2])
    length = max(len(a), len(b))
    if len(a) < length:
        a.extend([0] * (length - len(a)))
    if len(b) < length:
        b.extend([0] * (length - len(b)))
    out = array.array("h", [0]) * length
    for idx in range(length):
        total = a[idx] + b[idx]
        if total > 32767:
            out[idx] = 32767
        elif total < -32768:
            out[idx] = -32768
        else:
            out[idx] = total
    return out.tobytes()


def _try_load_wav_asset(preset: str, sample_rate: int) -> array.array[int] | None:
    wav_path = _ASSETS_DIR / f"{preset.lower()}.wav"
    if not wav_path.is_file():
        return None
    try:
        with wave.open(str(wav_path), "rb") as reader:
            valid = (
                reader.getnchannels() == 1
                and reader.getsampwidth() == 2
                and reader.getframerate() == sample_rate
            )
            if not valid:
                return None
            raw = reader.readframes(reader.getnframes())
    except (OSError, wave.Error):
        return None
    if not raw:
        return None
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - len(raw) % 2])
    return samples if samples else None


def _synthesize_room_bed(total_samples: int, rng: random.Random) -> list[float]:
    """Synthesize a warm 2-pole low-pass filtered room/HVAC air bed."""
    bed = [0.0] * total_samples
    lp1 = 0.0
    lp2 = 0.0
    for idx in range(total_samples):
        white = rng.uniform(-1.0, 1.0)
        lp1 = 0.94 * lp1 + 0.06 * white
        lp2 = 0.88 * lp2 + 0.12 * lp1
        # Soft low-frequency room air movement + tiny natural pressure drift
        t = idx / 24000.0
        room_air = 0.18 * math.sin(2.0 * math.pi * 58.0 * t) + 0.10 * math.sin(2.0 * math.pi * 116.0 * t)
        bed[idx] = lp2 * 1500.0 + room_air * 380.0
    return bed


def _crossfade_loop(samples: list[float], fade_samples: int) -> array.array[int]:
    n = len(samples)
    fade = min(fade_samples, n // 4)
    if fade > 0:
        for i in range(fade):
            alpha = i / fade
            samples[i] = samples[i] * alpha + samples[n - fade + i] * (1.0 - alpha)
        samples = samples[: n - fade]
    out = array.array("h", [0]) * len(samples)
    for idx, val in enumerate(samples):
        clamped = round(val)
        if clamped > 32767:
            clamped = 32767
        elif clamped < -32768:
            clamped = -32768
        out[idx] = clamped
    return out


def _generate_ambient_loop(
    preset: str, sample_rate: int = 24000, duration_s: float = 8.0
) -> array.array[int]:
    normalized = normalize_ambient_preset(preset)
    if normalized == "NONE":
        return array.array("h")
    key = (normalized, sample_rate)
    cached = _BASE_LOOP_CACHE.get(key)
    if cached is not None:
        return cached

    loaded = _try_load_wav_asset(normalized, sample_rate)
    if loaded is not None:
        _BASE_LOOP_CACHE[key] = loaded
        return loaded

    total = max(sample_rate, int(sample_rate * duration_s))
    rng = random.Random(f"arohha-{normalized}-{sample_rate}")  # noqa: S311 - audio synthesis only
    samples = _synthesize_room_bed(total, rng)

    if normalized == "OFFICE_TYPING":
        cursor = int(0.45 * sample_rate)
        while cursor < total - int(0.4 * sample_rate):
            burst_keys = rng.randint(4, 9)
            for _ in range(burst_keys):
                if cursor >= total - int(0.25 * sample_rate):
                    break
                click_len = int(0.012 * sample_rate)
                peak = rng.uniform(750.0, 1450.0)
                tone_hz = rng.uniform(1100.0, 2100.0)
                hp_prev = 0.0
                for j in range(click_len):
                    env = math.exp(-j / (0.0022 * sample_rate))
                    noise = rng.uniform(-1.0, 1.0)
                    hp = noise - 0.55 * hp_prev
                    hp_prev = noise
                    body = math.sin(2.0 * math.pi * tone_hz * (j / sample_rate))
                    samples[cursor + j] += peak * env * (0.65 * hp + 0.35 * body)
                cursor += int(rng.uniform(0.09, 0.21) * sample_rate)
            cursor += int(rng.uniform(1.1, 2.2) * sample_rate)

    elif normalized == "CALL_CENTER_SOFT":
        m1 = 0.0
        m2 = 0.0
        f_mod = 0.37
        for idx in range(total):
            t = idx / sample_rate
            envelope = (
                0.45
                + 0.35 * math.sin(2.0 * math.pi * f_mod * t + 0.7)
                + 0.2 * math.sin(2.0 * math.pi * 0.71 * t)
            )
            w1 = rng.uniform(-1.0, 1.0)
            m1 = 0.96 * m1 + 0.04 * w1
            m2 = 0.90 * m2 + 0.10 * (m1 - 0.45 * w1)
            formant = 0.35 * math.sin(2.0 * math.pi * 240.0 * t) + 0.25 * math.sin(
                2.0 * math.pi * 430.0 * t + 1.1
            )
            samples[idx] += max(0.1, envelope) * (m2 * 1650.0 + formant * 420.0)

    loop_array = _crossfade_loop(samples, int(0.2 * sample_rate))
    _BASE_LOOP_CACHE[key] = loop_array
    return loop_array


class AmbientAudioMixer:
    """Provides continuous 20 ms ambient frames and offline buffer mixing at low background volume."""

    def __init__(
        self,
        preset: str = "NONE",
        volume: float = AMBIENT_VOLUME_DEFAULT,
        sample_rate: int = 24000,
        frame_ms: int = 20,
    ) -> None:
        self.preset = normalize_ambient_preset(preset)
        self.volume = clamp_ambient_volume(volume)
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.frame_samples = max(1, sample_rate * frame_ms // 1000)
        self.frame_bytes = self.frame_samples * 2
        self._cursor = 0
        self._scaled_bytes = b""

        if self.preset != "NONE" and self.volume > 0.0:
            base = _generate_ambient_loop(self.preset, sample_rate=sample_rate)
            if base:
                # Scale relative to nominal 0.08 baseline so 0.08-0.12 sounds natural on phone codecs.
                scale = self.volume / 0.12
                scaled = array.array("h", [0]) * len(base)
                for idx, sample in enumerate(base):
                    val = round(sample * scale)
                    if val > 32767:
                        val = 32767
                    elif val < -32768:
                        val = -32768
                    scaled[idx] = val
                self._scaled_bytes = scaled.tobytes()

    @property
    def enabled(self) -> bool:
        return self.preset != "NONE" and self.volume > 0.0 and bool(self._scaled_bytes)

    def _pull_bytes(self, byte_count: int) -> bytes:
        if not self.enabled or byte_count <= 0:
            return bytes(max(0, byte_count))
        loop = self._scaled_bytes
        loop_len = len(loop)
        if loop_len == 0:
            return bytes(byte_count)
        out = bytearray()
        remaining = byte_count
        while remaining > 0:
            take = min(remaining, loop_len - self._cursor)
            out.extend(loop[self._cursor : self._cursor + take])
            self._cursor = (self._cursor + take) % loop_len
            remaining -= take
        return bytes(out)

    def next_frame(self) -> bytes:
        return self._pull_bytes(self.frame_bytes)

    def mix_buffer(self, speech_pcm: bytes, *, lead_in_ms: int = 200, tail_ms: int = 300) -> bytes:
        """Mix an entire synthesized utterance with ambient lead-in and tail for Voice Lab previews."""
        aligned = speech_pcm[: len(speech_pcm) - len(speech_pcm) % 2]
        if not self.enabled:
            return aligned
        lead_samples = max(0, self.sample_rate * lead_in_ms // 1000)
        tail_samples = max(0, self.sample_rate * tail_ms // 1000)
        padded = bytes(lead_samples * 2) + aligned + bytes(tail_samples * 2)
        ambient = self._pull_bytes(len(padded))
        return mix_pcm16(padded, ambient)
