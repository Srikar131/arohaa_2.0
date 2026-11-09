"""Sarvam speech-to-text sockets for the turn runner, with manual endpointing driven by our VAD (SC-141).

`SarvamRealtimeAsr` is the primary path: `wss://api.sarvam.ai/speech-to-text-realtime/ws` with
`endpointing=manual`, so the utterance boundary is `speech_end` from our own turn detection rather than
Sarvam's 500 ms server silence window. `SarvamGaAsr` is the documented GA socket, used only when Realtime is
refused on this key, and such runs are labelled (SC-141).

The tail of the turn must reach Sarvam before the boundary, or the final transcript is cut short, so any
buffered audio is flushed before `speech_end`. Audio is base64 JSON at the chunk size the run selects.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Final, Protocol
from urllib.parse import urlencode

from audio_tools import SAMPLE_BYTES, SAMPLE_RATE
from s3_config import SARVAM_ASR_GA_URL, SARVAM_ASR_REALTIME_URL
from ws_transport import KIND_CLOSED, KIND_TEXT, WsConnection, WsConnector, WsHandshakeError

_OPEN_TIMEOUT_S: Final = 10.0
_FINAL_TIMEOUT_S: Final = 8.0
_CLOSE_TIMEOUT_S: Final = 5.0

#: Sarvam close code: "Invalid model/language_code/parameter, or account not enabled".
CLOSE_CODE_REJECTED: Final = 4000


class AsrError(RuntimeError):
    """The ASR session failed. The message is safe to store with results."""


class AsrNotEnabled(AsrError):
    """The server refused the Realtime session (close code 4000 or an HTTP refusal at the handshake)."""


@dataclass(frozen=True)
class AsrFinal:
    """A finished transcript and when it arrived on the run's clock."""

    text: str
    arrival: float


class AsrSession(Protocol):
    """What the turn runner needs from an open ASR session."""

    endpoint_kind: str
    model: str
    sent_seconds: float
    partial_count: int
    first_partial_at: float | None

    async def speech_start(self) -> None: ...

    async def send_audio(self, frame: bytes) -> None: ...

    async def speech_end(self) -> None: ...

    async def wait_final(self, timeout_s: float = _FINAL_TIMEOUT_S) -> AsrFinal: ...

    async def close(self) -> float | None: ...


@dataclass
class _SessionState:
    """Connection bookkeeping shared by both sockets."""

    control: asyncio.Queue = field(default_factory=asyncio.Queue)
    close_code: int | None = None
    closed: bool = False


class _SarvamSocketBase:
    """Connection, reader task, chunked audio buffering and a bounded wait for server events."""

    endpoint_kind: str = ""
    _handshake_refused_statuses: frozenset[int] = frozenset({401, 402, 403, 404, 429})

    def __init__(
        self,
        connector: WsConnector,
        api_key: str,
        *,
        model: str,
        language_code: str,
        asr_mode: str,
        chunk_ms: int,
        sample_rate: int = SAMPLE_RATE,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        self._connector = connector
        self._api_key = api_key
        self.model = model
        self.language_code = language_code
        self.asr_mode = asr_mode
        self.chunk_ms = chunk_ms
        self.sample_rate = sample_rate
        self._clock = clock
        self._chunk_bytes = max(1, int(sample_rate * SAMPLE_BYTES * chunk_ms / 1000))
        self._buffer = bytearray()
        self._websocket: WsConnection | None = None
        self._reader: asyncio.Task[None] | None = None
        self._state = _SessionState()
        self.sent_seconds = 0.0
        self.partial_count = 0
        self.first_partial_at: float | None = None
        self.last_partial_text: str | None = None
        self.server_errors: list[str] = []
        #: How many rate-limited opens came before this session opened, for the per-turn record.
        self.rate_limit_retries = 0

    def _connection_url(self) -> str:
        raise NotImplementedError

    def _connection_headers(self) -> dict[str, str]:
        raise NotImplementedError

    async def open(self) -> None:
        """Connect and wait for the session to be ready."""
        url = self._connection_url()
        try:
            self._websocket = await self._connector(url, self._connection_headers())
        except WsHandshakeError as exc:
            raise self._handshake_error(exc) from None
        self._reader = asyncio.create_task(self._read_loop())
        try:
            await self._await_ready()
        except AsrError:
            await self._shutdown()
            raise

    def _handshake_error(self, exc: WsHandshakeError) -> AsrError:
        return AsrError(f"{self.endpoint_kind} handshake failed: status {exc.status}, {exc.reason}")

    async def _await_ready(self) -> None:
        """The GA socket has no session-begin event, so it is ready as soon as it connects."""

    async def _read_loop(self) -> None:
        websocket = self._websocket
        assert websocket is not None
        try:
            while True:
                message = await websocket.receive()
                arrival = self._clock()
                if message.kind == KIND_CLOSED:
                    self._state.close_code = message.close_code
                    self._state.closed = True
                    self._state.control.put_nowait(("closed", message.close_code))
                    return
                if message.kind != KIND_TEXT or not isinstance(message.data, str):
                    continue
                try:
                    payload = json.loads(message.data)
                except ValueError:
                    continue
                if isinstance(payload, dict):
                    self._handle_event(payload, arrival)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._state.closed = True
            self._state.control.put_nowait(("failed", f"{type(exc).__name__}: {exc}"))

    def _handle_event(self, payload: dict[str, Any], arrival: float) -> None:
        raise NotImplementedError

    async def _next_control(self, kinds: frozenset[str], timeout_s: float) -> tuple[str, Any]:
        """The next control item of one of `kinds`, or an `AsrError` on a timeout, close or failure."""
        deadline = self._clock() + timeout_s
        while True:
            remaining = deadline - self._clock()
            if remaining <= 0:
                raise AsrError(f"{self.endpoint_kind}: timed out waiting for {sorted(kinds)}")
            try:
                kind, value = await asyncio.wait_for(self._state.control.get(), remaining)
            except TimeoutError:
                raise AsrError(f"{self.endpoint_kind}: timed out waiting for {sorted(kinds)}") from None
            if kind in kinds:
                return kind, value
            if kind == "closed":
                raise self._closed_error(value)
            if kind == "failed":
                raise AsrError(f"{self.endpoint_kind}: {value}")

    def _closed_error(self, close_code: int | None) -> AsrError:
        return AsrError(f"{self.endpoint_kind}: connection closed with code {close_code}")

    async def _send_json(self, payload: dict[str, Any]) -> None:
        if self._websocket is None or self._state.closed:
            raise AsrError(f"{self.endpoint_kind}: the connection is closed")
        try:
            await self._websocket.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception as exc:
            raise AsrError(f"{self.endpoint_kind}: send failed: {type(exc).__name__}") from None

    async def send_audio(self, frame: bytes) -> None:
        self._buffer.extend(frame)
        while len(self._buffer) >= self._chunk_bytes:
            chunk = bytes(self._buffer[: self._chunk_bytes])
            del self._buffer[: self._chunk_bytes]
            await self._send_audio_chunk(chunk)

    async def _flush_audio_buffer(self) -> None:
        if self._buffer:
            chunk = bytes(self._buffer)
            self._buffer.clear()
            await self._send_audio_chunk(chunk)

    async def _send_audio_chunk(self, chunk: bytes) -> None:
        raise NotImplementedError

    def _account_audio(self, chunk: bytes) -> None:
        self.sent_seconds += len(chunk) / (SAMPLE_BYTES * self.sample_rate)

    async def _shutdown(self) -> None:
        if self._websocket is not None:
            with contextlib.suppress(Exception):
                await self._websocket.close()
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader


class SarvamRealtimeAsr(_SarvamSocketBase):
    """The Realtime socket with manual endpointing. Partials are counted, not used, in this harness."""

    endpoint_kind = "realtime"

    def __init__(
        self,
        connector: WsConnector,
        api_key: str,
        *,
        model: str,
        language_code: str,
        asr_mode: str,
        chunk_ms: int,
        stream_type: str = "fast",
        sample_rate: int = SAMPLE_RATE,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        super().__init__(
            connector,
            api_key,
            model=model,
            language_code=language_code,
            asr_mode=asr_mode,
            chunk_ms=chunk_ms,
            sample_rate=sample_rate,
            clock=clock,
        )
        self.stream_type = stream_type
        self.session_config: dict[str, Any] | None = None

    def _connection_url(self) -> str:
        query = urlencode(
            {
                "language_code": self.language_code,
                "model": self.model,
                "stream_type": self.stream_type,
                "mode": self.asr_mode,
                "endpointing": "manual",
                "encoding": "linear16",
                "sample_rate": self.sample_rate,
            }
        )
        return f"{SARVAM_ASR_REALTIME_URL}?{query}"

    def _connection_headers(self) -> dict[str, str]:
        return {"API-SUBSCRIPTION-KEY": self._api_key}

    def _handshake_error(self, exc: WsHandshakeError) -> AsrError:
        if exc.status in self._handshake_refused_statuses:
            return AsrNotEnabled(f"realtime handshake refused: status {exc.status}, {exc.reason}")
        return AsrError(f"realtime handshake failed: status {exc.status}, {exc.reason}")

    async def _await_ready(self) -> None:
        await self._next_control(frozenset({"begun"}), _OPEN_TIMEOUT_S)

    def _closed_error(self, close_code: int | None) -> AsrError:
        if close_code == CLOSE_CODE_REJECTED:
            return AsrNotEnabled("realtime session rejected with close code 4000")
        return AsrError(f"realtime connection closed with code {close_code}")

    def _handle_event(self, payload: dict[str, Any], arrival: float) -> None:
        event = payload.get("event")
        if event == "session.begin":
            config = payload.get("config")
            self.session_config = config if isinstance(config, dict) else None
            self._state.control.put_nowait(("begun", None))
        elif event == "transcript.partial":
            self.partial_count += 1
            if self.first_partial_at is None:
                self.first_partial_at = arrival
            self.last_partial_text = str(payload.get("text", ""))
        elif event == "transcript.final":
            self._state.control.put_nowait(("final", AsrFinal(str(payload.get("text", "")), arrival)))
        elif event == "session.end":
            self._state.control.put_nowait(("ended", payload.get("audio_duration_s")))
        elif event == "error":
            description = f"{payload.get('code')}: {payload.get('message')}"
            self.server_errors.append(description)
            if payload.get("is_fatal", False):
                self._state.control.put_nowait(("failed", description))

    async def speech_start(self) -> None:
        await self._send_json({"event": "speech_start"})

    async def _send_audio_chunk(self, chunk: bytes) -> None:
        await self._send_json({"event": "audio_input", "audio": base64.b64encode(chunk).decode("ascii")})
        self._account_audio(chunk)

    async def speech_end(self) -> None:
        await self._flush_audio_buffer()
        await self._send_json({"event": "speech_end"})

    async def wait_final(self, timeout_s: float = _FINAL_TIMEOUT_S) -> AsrFinal:
        _, final = await self._next_control(frozenset({"final"}), timeout_s)
        return final

    async def close(self) -> float | None:
        """End the session and return the billed seconds from `session.end`, or None if not received."""
        billed: float | None = None
        if self._websocket is not None and not self._state.closed:
            try:
                await self._send_json({"event": "end"})
                _, duration = await self._next_control(frozenset({"ended"}), _CLOSE_TIMEOUT_S)
                billed = float(duration) if duration is not None else None
            except (AsrError, ValueError, TypeError):
                billed = None
        await self._shutdown()
        return billed


class SarvamGaAsr(_SarvamSocketBase):
    """The GA socket `wss://api.sarvam.ai/speech-to-text/ws`: no partials and only a final transcript.

    Used only when Realtime is refused on this key, and always labelled in the results (SC-141).
    """

    endpoint_kind = "ga_websocket"

    def __init__(
        self,
        connector: WsConnector,
        api_key: str,
        *,
        model: str,
        language_code: str,
        asr_mode: str,
        chunk_ms: int,
        sample_rate: int = SAMPLE_RATE,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        super().__init__(
            connector,
            api_key,
            model=model,
            language_code=language_code,
            asr_mode=asr_mode,
            chunk_ms=chunk_ms,
            sample_rate=sample_rate,
            clock=clock,
        )
        self._billed_seconds = 0.0
        self._billed_known = False

    def _connection_url(self) -> str:
        query = urlencode(
            {
                "language-code": self.language_code,
                "model": self.model,
                "mode": self.asr_mode,
                "sample_rate": self.sample_rate,
                "input_audio_codec": "pcm_s16le",
                "flush_signal": "true",
            }
        )
        return f"{SARVAM_ASR_GA_URL}?{query}"

    def _connection_headers(self) -> dict[str, str]:
        return {"Api-Subscription-Key": self._api_key}

    def _handle_event(self, payload: dict[str, Any], arrival: float) -> None:
        message_type = payload.get("type")
        data = payload.get("data")
        if message_type == "data" and isinstance(data, dict):
            metrics = data.get("metrics")
            if isinstance(metrics, dict) and isinstance(metrics.get("audio_duration"), int | float):
                self._billed_seconds += float(metrics["audio_duration"])
                self._billed_known = True
            self._state.control.put_nowait(("final", AsrFinal(str(data.get("transcript", "")), arrival)))
        elif message_type == "error" and isinstance(data, dict):
            description = f"{data.get('code')}: {data.get('error')}"
            self.server_errors.append(description)
            self._state.control.put_nowait(("failed", description))

    async def speech_start(self) -> None:
        """The GA socket has no utterance-start signal."""

    async def _send_audio_chunk(self, chunk: bytes) -> None:
        await self._send_json(
            {
                "audio": {
                    "data": base64.b64encode(chunk).decode("ascii"),
                    "sample_rate": str(self.sample_rate),
                    "encoding": "audio/wav",
                }
            }
        )
        self._account_audio(chunk)

    async def speech_end(self) -> None:
        await self._flush_audio_buffer()
        await self._send_json({"type": "flush"})

    async def wait_final(self, timeout_s: float = _FINAL_TIMEOUT_S) -> AsrFinal:
        _, final = await self._next_control(frozenset({"final"}), timeout_s)
        return final

    async def close(self) -> float | None:
        """Close the socket. Billed seconds come from the transcript metrics when the server sent them."""
        await self._shutdown()
        return self._billed_seconds if self._billed_known else None
