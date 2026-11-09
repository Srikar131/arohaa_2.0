"""In-memory stand-ins for the vendors, driven by a virtual clock so tests are fast and exact."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from sarvam_asr import AsrError, AsrFinal
from tts_clients import TtsResult
from vertex_client import StreamCapture, TextChunk
from ws_transport import KIND_CLOSED, KIND_TEXT, WsMessage


class VirtualClock:
    """Time moves only when a test (or a fake) says so."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeWebSocket:
    """A scripted WebSocket. Tests push server messages and read what the client sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.incoming: asyncio.Queue[WsMessage] = asyncio.Queue()
        self.closed = False

    async def send_text(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def receive(self) -> WsMessage:
        return await self.incoming.get()

    async def close(self) -> None:
        self.closed = True

    def server_json(self, payload: Mapping[str, Any]) -> None:
        self.incoming.put_nowait(WsMessage(KIND_TEXT, data=json.dumps(payload)))

    def server_close(self, code: int | None) -> None:
        self.incoming.put_nowait(WsMessage(KIND_CLOSED, close_code=code))


class FakeConnector:
    """Hands out a prepared socket and records the URL and headers used."""

    def __init__(self, websocket: FakeWebSocket) -> None:
        self.websocket = websocket
        self.urls: list[str] = []
        self.headers: list[dict[str, str]] = []

    async def __call__(self, url: str, headers: Mapping[str, str]) -> FakeWebSocket:
        self.urls.append(url)
        self.headers.append(dict(headers))
        return self.websocket


class FakeAsr:
    """An ASR session whose final transcript arrives a fixed time after the turn ends."""

    endpoint_kind = "realtime"

    def __init__(
        self,
        clock: VirtualClock,
        *,
        model: str = "saaras:v3-realtime",
        transcript: str = "transcript text",
        final_delay_s: float = 0.12,
        wait_final_error: str | None = None,
        billed_seconds: float | None = 2.0,
        segment_finals: list[str | None] | None = None,
    ) -> None:
        self.clock = clock
        self.model = model
        self.transcript = transcript
        self.final_delay_s = final_delay_s
        self.wait_final_error = wait_final_error
        self.billed = billed_seconds
        #: One entry per segment. None means the server never finalized that segment.
        self.segment_finals = list(segment_finals) if segment_finals is not None else None
        self.final_timeouts: list[float] = []
        self.sent_seconds = 0.0
        self.partial_count = 3
        self.first_partial_at: float | None = None
        self.speech_started = False
        self.speech_starts = 0
        self.speech_ends = 0
        self.speech_end_at: float | None = None
        self.closed = False

    async def speech_start(self) -> None:
        self.speech_started = True
        self.speech_starts += 1

    async def send_audio(self, frame: bytes) -> None:
        self.sent_seconds += len(frame) / 16000

    async def speech_end(self) -> None:
        self.speech_end_at = self.clock()
        self.speech_ends += 1

    async def wait_final(self, timeout_s: float = 8.0) -> AsrFinal:
        self.final_timeouts.append(timeout_s)
        if self.wait_final_error is not None:
            raise AsrError(self.wait_final_error)
        if self.segment_finals is not None:
            text = self.segment_finals.pop(0)
            if text is None:
                raise AsrError("realtime: timed out waiting for ['final']")
            self.clock.advance(self.final_delay_s)
            return AsrFinal(text, self.clock())
        self.clock.advance(self.final_delay_s)
        return AsrFinal(self.transcript, self.clock())

    async def close(self) -> float | None:
        self.closed = True
        return self.billed


class FakeTts:
    """A TTS client whose first audio arrives a fixed time after the text is written."""

    vendor = "sarvam"
    model = "bulbul:v4-flash"

    def __init__(self, clock: VirtualClock, *, ttfb_s: float = 0.15, error: str | None = None) -> None:
        self.clock = clock
        self.ttfb_s = ttfb_s
        self.error = error
        self.spoken: list[str] = []
        self.prepared: list[str] = []

    async def prepare(self, language: Any) -> None:
        self.prepared.append(language.mode)

    async def speak(self, text: str, language: Any) -> TtsResult:
        self.spoken.append(text)
        sent_at = self.clock()
        if self.error is not None:
            return TtsResult(sent_at=sent_at, error=self.error)
        self.clock.advance(self.ttfb_s)
        return TtsResult(
            sent_at=sent_at, first_audio_at=self.clock(), finished_at=self.clock(), audio_bytes=4000
        )

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        return None


class FakeStreamHandle:
    """A generation that releases scripted text chunks, each after a scripted delay on the virtual clock."""

    def __init__(self, clock: VirtualClock, chunks: list[tuple[float, str]], capture: StreamCapture) -> None:
        self.clock = clock
        self.remaining = list(chunks)
        self.capture = capture

    async def next_chunk(self) -> TextChunk | None:
        if not self.remaining:
            return None
        delay, text = self.remaining.pop(0)
        self.clock.advance(delay)
        chunk = TextChunk(arrival=self.clock(), text=text)
        self.capture.chunks.append(chunk)
        return chunk

    async def finish(self) -> StreamCapture:
        while self.remaining:
            await self.next_chunk()
        return self.capture


class FakeLlm:
    """Stands in for `GeminiStreamer`, scripted with what the "model" produces for a turn."""

    def __init__(
        self,
        clock: VirtualClock,
        chunks: list[tuple[float, str]],
        *,
        status_code: int = 200,
        error_text: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> None:
        self.clock = clock
        self.chunks = chunks
        self.status_code = status_code
        self.error_text = error_text
        self.usage = usage if usage is not None else {"promptTokenCount": 100, "candidatesTokenCount": 20}
        self.started_with: list[str] = []

    def prepare(self, prompt: Any, history: Any) -> Any:
        from llm_stream import LlmRequestPlan

        return LlmRequestPlan(
            model="gemini-3.5-flash-lite",
            url="https://asia-south1-aiplatform.googleapis.com/x",
            access_token="token",
            generation_config={},
            history_contents=[],
            prompt=prompt,
            worst_case_units={"input_tokens": 2000, "output_tokens": 1024},
        )

    def start(self, plan: Any, transcript: str) -> FakeStreamHandle:
        self.started_with.append(transcript)
        capture = StreamCapture()
        capture.request_sent_at = self.clock()
        capture.status_code = self.status_code
        capture.error_text = self.error_text
        capture.usage_metadata = self.usage
        return FakeStreamHandle(self.clock, self.chunks if self.status_code == 200 else [], capture)
