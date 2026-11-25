"""Acoustic front-end for 16 kHz mono linear16 PCM frames on live phone calls.

Indian cellular calls (8 kHz narrowband upsampled, traffic, ceiling fans, speakerphone) suffer
from low-frequency rumble, steady background noise and wide volume swings. This module cleans
each 20 ms frame in pure Python (no external binary dependency) with minimal CPU (<0.2 ms/frame)
before streaming to Sarvam ASR and running local energy+ZCR VAD.
"""

from __future__ import annotations

import array
import math
from dataclasses import dataclass
from typing import Final

SAMPLE_RATE_HZ: Final = 16000
FRAME_MS: Final = 20
FRAME_SAMPLES: Final = SAMPLE_RATE_HZ * FRAME_MS // 1000
FRAME_BYTES: Final = FRAME_SAMPLES * 2

# 100 Hz first-order high-pass filter coefficient at 16 kHz: alpha = rc / (rc + dt) ~= 0.962
_HPF_ALPHA: Final = 0.962
_TARGET_SPEECH_RMS: Final = 3600.0
_MAX_GAIN: Final = 4.5
_MIN_GAIN: Final = 0.35
_NOISE_ALPHA_DOWN: Final = 0.08
_NOISE_ALPHA_UP: Final = 0.015
_MIN_NOISE_FLOOR: Final = 90.0
_MAX_NOISE_FLOOR: Final = 2600.0


@dataclass(frozen=True, slots=True)
class FrameStats:
    """Cleaned PCM frame plus local acoustic measurements."""

    pcm: bytes
    is_speech: bool
    rms: float
    peak: int
    zcr: float
    noise_floor: float


class AudioFrontend:
    """Per-call stateful acoustic preprocessor for 16-bit signed little-endian PCM."""

    def __init__(self, *, target_rms: float = _TARGET_SPEECH_RMS) -> None:
        self._target_rms = target_rms
        self._prev_in = 0.0
        self._prev_hp = 0.0
        self._noise_floor = 180.0
        self._gain = 1.0
        self._hangover_frames = 0

    @property
    def noise_floor(self) -> float:
        return self._noise_floor

    def process(self, pcm: bytes) -> FrameStats:
        """Clean one PCM frame and return cleaned bytes + local VAD decision."""
        if len(pcm) < 2:
            return FrameStats(
                pcm=pcm, is_speech=False, rms=0.0, peak=0, zcr=0.0, noise_floor=self._noise_floor
            )

        usable = len(pcm) - (len(pcm) % 2)
        samples = array.array("h")
        samples.frombytes(pcm[:usable])
        n = len(samples)
        if n == 0:
            return FrameStats(
                pcm=pcm, is_speech=False, rms=0.0, peak=0, zcr=0.0, noise_floor=self._noise_floor
            )

        # 1. High-pass filter (removes DC offset + <100 Hz fan/engine rumble)
        hp = [0.0] * n
        prev_in = self._prev_in
        prev_hp = self._prev_hp
        sq_sum = 0.0
        crossings = 0
        prev_sign = False

        for i, raw in enumerate(samples):
            x = float(raw)
            y = _HPF_ALPHA * (prev_hp + x - prev_in)
            prev_in = x
            prev_hp = y
            hp[i] = y
            sq_sum += y * y
            sign = y >= 0.0
            if i > 0 and sign != prev_sign:
                crossings += 1
            prev_sign = sign

        self._prev_in = prev_in
        self._prev_hp = prev_hp

        raw_rms = math.sqrt(sq_sum / n)
        zcr = crossings / max(1, n - 1)

        # 2. Local speech detection against adaptive noise floor.
        # Speech in 16 kHz generally has ZCR in [0.02, 0.45] and energy noticeably above noise floor.
        speech_threshold = max(self._noise_floor * 2.35, 320.0)
        energy_active = raw_rms >= speech_threshold and 0.015 <= zcr <= 0.55

        if energy_active:
            self._hangover_frames = 8  # ~160 ms hangover preserves trailing soft consonants
            is_speech = True
        elif self._hangover_frames > 0:
            self._hangover_frames -= 1
            is_speech = True
        else:
            is_speech = False
            # Update adaptive noise floor only during non-speech frames.
            alpha = _NOISE_ALPHA_UP if raw_rms > self._noise_floor else _NOISE_ALPHA_DOWN
            self._noise_floor = min(
                _MAX_NOISE_FLOOR,
                max(_MIN_NOISE_FLOOR, (1.0 - alpha) * self._noise_floor + alpha * raw_rms),
            )

        # 3. Soft noise gate + gentle AGC
        if is_speech and raw_rms > 1.0:
            desired_gain = min(_MAX_GAIN, max(_MIN_GAIN, self._target_rms / raw_rms))
            # Smooth attack/release so gain doesn't pump.
            self._gain = 0.78 * self._gain + 0.22 * desired_gain
            frame_gain = self._gain
        else:
            # Attenuate steady background noise smoothly rather than hard-muting to zero
            # (keeps ASR acoustic model clock natural).
            snr_ratio = raw_rms / max(self._noise_floor, 1.0)
            frame_gain = 0.25 if snr_ratio < 1.25 else 0.55

        # 4. Apply gain with soft peak limiting
        out = array.array("h", [0] * n)
        out_sq_sum = 0.0
        out_peak = 0
        for i, y in enumerate(hp):
            scaled = y * frame_gain
            if scaled > 28000.0:
                scaled = 28000.0 + (scaled - 28000.0) * 0.25
            elif scaled < -28000.0:
                scaled = -28000.0 + (scaled + 28000.0) * 0.25
            ival = int(max(-32767.0, min(32767.0, scaled)))
            out[i] = ival
            aval = abs(ival)
            if aval > out_peak:
                out_peak = aval
            out_sq_sum += float(ival * ival)

        out_rms = math.sqrt(out_sq_sum / n)
        return FrameStats(
            pcm=out.tobytes(),
            is_speech=is_speech,
            rms=out_rms,
            peak=out_peak,
            zcr=zcr,
            noise_floor=self._noise_floor,
        )
