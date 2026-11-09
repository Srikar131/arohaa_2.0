"""Generating caller audio: a rate limit is waited out and is never billed, and the guard records every call."""

from __future__ import annotations

import base64
import csv
import io
import math
import struct
import wave
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from caller_clips import CallerAudioError, CallerAudioRateLimited, prepare_clip, retry_rate_limited
from s3_config import LANGUAGE_MODES, spend_guard
from s3_pricing import build_price_book

TE = LANGUAGE_MODES["te-IN"]
TEXT = "రూట్ కెనాల్ ధర ఎంత?"


def tone_wav() -> bytes:
    rate = 8000
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 800 * n / rate))) for n in range(rate // 2)
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return buffer.getvalue()


def guard_at(path: Path) -> spend_guard.SpendGuard:
    return spend_guard.SpendGuard(
        spike="S3",
        spike_limit_inr=Decimal("800"),
        price_book=build_price_book(),
        ledger_path=path,
    )


def client_answering(statuses: list[int]) -> httpx.Client:
    remaining = list(statuses)

    def handler(request: httpx.Request) -> httpx.Response:
        status = remaining.pop(0)
        if status == 200:
            return httpx.Response(200, json={"audios": [base64.b64encode(tone_wav()).decode("ascii")]})
        return httpx.Response(status, json={"error": {"code": "rate_limit_exceeded_error"}})

    return httpx.Client(transport=httpx.MockTransport(handler))


def statuses_in(ledger: Path) -> list[str]:
    with ledger.open(newline="", encoding="utf-8") as handle:
        return [row["status"] for row in csv.DictReader(handle)]


def test_a_rate_limited_clip_is_waited_out(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.csv"
    sleeps: list[float] = []
    with client_answering([429, 429, 200]) as client:
        clip = prepare_clip(
            TEXT,
            TE,
            client=client,
            api_key="k",
            guard=guard_at(ledger),
            audio_dir=tmp_path / "audio",
            sleep=sleeps.append,
        )
    assert clip.frames
    assert sleeps == [10.0, 20.0]
    assert statuses_in(ledger) == [
        spend_guard.STATUS_RESERVED,
        spend_guard.STATUS_NOT_BILLED,
        spend_guard.STATUS_RESERVED,
        spend_guard.STATUS_NOT_BILLED,
        spend_guard.STATUS_RESERVED,
        spend_guard.STATUS_SETTLED,
    ]


def test_a_cached_clip_makes_no_call(tmp_path: Path) -> None:
    audio_dir = tmp_path / "audio"
    with client_answering([200]) as client:
        first = prepare_clip(
            TEXT, TE, client=client, api_key="k", guard=guard_at(tmp_path / "l.csv"), audio_dir=audio_dir
        )
    again = prepare_clip(TEXT, TE, client=None, api_key=None, guard=None, audio_dir=audio_dir)
    assert again.clip_id == first.clip_id


def test_a_different_error_is_not_retried(tmp_path: Path) -> None:
    sleeps: list[float] = []
    with client_answering([500]) as client, pytest.raises(CallerAudioError, match="500"):
        prepare_clip(
            TEXT,
            TE,
            client=client,
            api_key="k",
            guard=guard_at(tmp_path / "l.csv"),
            audio_dir=tmp_path / "audio",
            sleep=sleeps.append,
        )
    assert sleeps == []


def test_retries_are_bounded() -> None:
    sleeps: list[float] = []

    def always_limited() -> str:
        raise CallerAudioRateLimited("HTTP 429")

    with pytest.raises(CallerAudioRateLimited):
        retry_rate_limited(always_limited, sleep=sleeps.append, attempts=3, wait_s=5.0)
    assert sleeps == [5.0, 10.0]


def test_retry_returns_the_first_success() -> None:
    assert retry_rate_limited(lambda: "done", sleep=lambda _s: None) == "done"
