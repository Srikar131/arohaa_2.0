"""Synthetic caller audio: generated once with Sarvam's REST TTS, band-limited, measured and cached on disk.

Every clip is generated from the S2 spike's synthetic turn text. No real voice or real caller is involved, and
only Sarvam (FR-02) is used to generate caller audio. `t0`, the exact sample where the voice ends, is found on
the band-limited clip (see `audio_tools.find_voice_end_sample`). A short leading silence lets the VAD and ASR
session settle.

Each clip is reused across every configuration of a run, so configurations hear identical audio.
"""

from __future__ import annotations

import base64
import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import httpx
from audio_tools import (
    SAMPLE_RATE,
    SILENCE_FRAME,
    band_limit_telephony,
    find_voice_end_sample,
    pcm_duration_s,
    read_wav_bytes,
    split_frames,
    write_wav,
)
from s3_config import (
    AUDIO_DIR,
    LEADING_SILENCE_MS,
    MAX_SILENCE_AFTER_CLIP_S,
    SARVAM_TTS_REST_URL,
    TTS_MODEL_SARVAM,
    LanguageMode,
    spend_guard,
)
from s3_pricing import UNIT_CHARACTERS, VENDOR_SARVAM

_LEADING_SILENCE: Final = bytes(int(SAMPLE_RATE * LEADING_SILENCE_MS / 1000) * 2)
_HTTP_TIMEOUT_S: Final = 30.0
_RATE_LIMIT_ATTEMPTS: Final = 8
_RATE_LIMIT_WAIT_S: Final = 10.0


class CallerAudioError(RuntimeError):
    """A synthetic clip could not be generated."""


class CallerAudioRateLimited(CallerAudioError):
    """Sarvam's REST TTS asked us to slow down (HTTP 429). Not billed, and worth waiting out."""


def retry_rate_limited[T](
    generate: Callable[[], T],
    *,
    sleep: Callable[[float], None] = time.sleep,
    attempts: int = _RATE_LIMIT_ATTEMPTS,
    wait_s: float = _RATE_LIMIT_WAIT_S,
) -> T:
    """Run `generate`, waiting and retrying when the vendor rate-limits it. Clips are made before any timing."""
    for attempt in range(1, attempts + 1):
        try:
            return generate()
        except CallerAudioRateLimited:
            if attempt == attempts:
                raise
            sleep(wait_s * attempt)
    raise CallerAudioError("no attempt was made")  # Unreachable while attempts is at least one.


@dataclass(frozen=True)
class CallerClip:
    """One utterance, ready to stream: 8 kHz 16-bit mono PCM in 20 ms frames."""

    clip_id: str
    text: str
    voice: str
    language_code: str
    pcm: bytes
    frames: tuple[bytes, ...]
    #: The sample just past the last voiced window of `pcm`. Stream position of this sample defines `t0`.
    voice_end_sample: int

    @property
    def duration_s(self) -> float:
        return pcm_duration_s(self.pcm)

    def frame_at(self, index: int) -> bytes:
        """Frame `index`, or silence past the end of the clip."""
        return self.frames[index] if index < len(self.frames) else SILENCE_FRAME

    @property
    def max_frames(self) -> int:
        """Bound on how many frames a turn may stream while waiting for turn completion."""
        return len(self.frames) + int(MAX_SILENCE_AFTER_CLIP_S * 50)


def clip_id_for(text: str, voice: str, language_code: str) -> str:
    """A stable name from the content that shapes the audio."""
    digest = hashlib.sha256(
        f"{TTS_MODEL_SARVAM}|{voice}|{language_code}|{SAMPLE_RATE}|{text}".encode()
    ).hexdigest()
    return digest[:24]


def _generate_wav(
    client: httpx.Client,
    api_key: str,
    text: str,
    voice: str,
    language_code: str,
    guard: spend_guard.SpendGuard,
) -> bytes:
    """Call Sarvam's REST TTS through the spend guard and return the WAV bytes."""
    characters = len(text)
    with guard.paid_call(
        VENDOR_SARVAM, TTS_MODEL_SARVAM, {UNIT_CHARACTERS: characters}, note=f"caller clip {voice}"
    ) as call:
        response = client.post(
            SARVAM_TTS_REST_URL,
            headers={"api-subscription-key": api_key, "Content-Type": "application/json"},
            json={
                "text": text,
                "language_code": language_code,
                "speaker": voice,
                "model": TTS_MODEL_SARVAM,
                "speech_sample_rate": SAMPLE_RATE,
                "output_audio_codec": "wav",
            },
            timeout=_HTTP_TIMEOUT_S,
        )
        if response.status_code != 200:
            call.not_billed(f"HTTP {response.status_code}")
            error = CallerAudioRateLimited if response.status_code == 429 else CallerAudioError
            raise error(f"caller TTS HTTP {response.status_code}: {response.text[:500]}")
        call.actual({UNIT_CHARACTERS: characters})
        payload: Mapping[str, Any] = response.json()
    audios = payload.get("audios")
    if not isinstance(audios, list) or not audios:
        raise CallerAudioError("caller TTS response has no audio")
    return base64.b64decode(audios[0])


def prepare_clip(
    text: str,
    language: LanguageMode,
    *,
    client: httpx.Client | None,
    api_key: str | None,
    guard: spend_guard.SpendGuard | None,
    audio_dir: Path = AUDIO_DIR,
    sleep: Callable[[float], None] = time.sleep,
) -> CallerClip:
    """Return the clip for this text, generating and caching it on first use.

    Only a cache miss costs money. With `client` and `guard` left as None a missing clip is an error, so a run
    can be limited to already-generated audio. A rate-limited generation waits and tries again.
    """
    voice = language.caller_voice
    clip_id = clip_id_for(text, voice, language.language_code)
    path = audio_dir / f"{clip_id}.wav"
    if path.is_file():
        wav_bytes = path.read_bytes()
    else:
        if client is None or guard is None or api_key is None:
            raise CallerAudioError(f"clip {clip_id} is not cached and generation was not enabled")
        wav_bytes = retry_rate_limited(
            lambda: _generate_wav(client, api_key, text, voice, language.language_code, guard), sleep=sleep
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(wav_bytes)
    return clip_from_wav(clip_id, text, voice, language.language_code, wav_bytes)


def clip_from_wav(clip_id: str, text: str, voice: str, language_code: str, wav_bytes: bytes) -> CallerClip:
    """Turn generated WAV bytes into a streamable clip with its measured end of voice."""
    pcm, rate = read_wav_bytes(wav_bytes)
    if rate != SAMPLE_RATE:
        raise CallerAudioError(f"expected {SAMPLE_RATE} Hz audio, got {rate} Hz")
    limited = band_limit_telephony(pcm)
    voice_end = find_voice_end_sample(limited)
    full = _LEADING_SILENCE + limited
    return CallerClip(
        clip_id=clip_id,
        text=text,
        voice=voice,
        language_code=language_code,
        pcm=full,
        frames=tuple(split_frames(full)),
        voice_end_sample=voice_end + len(_LEADING_SILENCE) // 2,
    )


def save_debug_wav(clip: CallerClip, path: Path) -> None:
    """Write the clip as streamed, for listening to a synthetic clip when debugging a run."""
    write_wav(path, clip.pcm)
