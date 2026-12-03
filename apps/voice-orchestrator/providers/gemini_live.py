"""Vertex AI Gemini Live Native Audio bidirectional WebSocket client (``asia-south1``).

Runs native speech-to-speech conversations inside GCP Mumbai (``asia-south1``) with single
consistent HD voices, native Indian multilingual code-switching, natural turn pacing, and live
function calling, while reusing the repository's existing OAuth token transport.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Self

import aiohttp
from google.auth.transport import Request as AuthRequest
from google.oauth2 import service_account

from arohha_contracts.providers import (
    GEMINI_LIVE_DEFAULT_MODEL,
    GEMINI_LIVE_MODELS,
    GEMINI_LIVE_VOICES,
    VERTEX_INDIA_LOCATION,
    DataResidency,
    LlmToolDeclaration,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from providers.vertex_gemini import (
    CREDENTIALS_VARIABLE,
    INFERENCE_HOST,
    PROJECT_VARIABLE,
    _assert_india,
    _token_request,
)

GEMINI_LIVE_WS_URL: Final = (
    f"wss://{INFERENCE_HOST}/ws/google.cloud.aiplatform.v1beta1.LlmBidiService/BidiGenerateContent"
)
_SCOPES: Final = ("https://www.googleapis.com/auth/cloud-platform",)
_MAX_MSG_BYTES: Final = 16 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class GeminiLiveConfig:
    model: str = GEMINI_LIVE_DEFAULT_MODEL
    voice_name: str = "Aoede"
    system_instruction: str = ""
    tool_declarations: tuple[Mapping[str, Any], ...] = ()
    temperature: float = 0.6


@dataclass(frozen=True, slots=True)
class GeminiLiveAudioChunk:
    audio: bytes
    sample_rate_hz: int = 24000


@dataclass(frozen=True, slots=True)
class GeminiLiveInputTranscript:
    text: str


@dataclass(frozen=True, slots=True)
class GeminiLiveOutputTranscript:
    text: str


@dataclass(frozen=True, slots=True)
class GeminiLiveToolCall:
    call_id: str
    name: str
    args: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class GeminiLiveInterrupted:
    pass


@dataclass(frozen=True, slots=True)
class GeminiLiveTurnComplete:
    pass


@dataclass(frozen=True, slots=True)
class GeminiLiveUsage:
    prompt_tokens: int
    response_tokens: int


@dataclass(frozen=True, slots=True)
class GeminiLiveClosed:
    code: int
    reason: str


type GeminiLiveEvent = (
    GeminiLiveAudioChunk
    | GeminiLiveInputTranscript
    | GeminiLiveOutputTranscript
    | GeminiLiveToolCall
    | GeminiLiveInterrupted
    | GeminiLiveTurnComplete
    | GeminiLiveUsage
    | GeminiLiveClosed
)


def tool_declarations_to_gemini(declarations: Sequence[LlmToolDeclaration]) -> tuple[dict[str, Any], ...]:
    """Convert internal ``LlmToolDeclaration`` objects to Vertex Bidi ``functionDeclarations``."""
    return tuple(
        {
            "name": decl.name,
            "description": decl.description,
            "parameters": dict(decl.parameters_json_schema),
        }
        for decl in declarations
    )


def build_setup_payload(project_id: str, config: GeminiLiveConfig) -> dict[str, Any]:
    """Build the initial Vertex BidiGenerateContent ``setup`` message."""
    if config.model not in GEMINI_LIVE_MODELS:
        supported = ", ".join(sorted(GEMINI_LIVE_MODELS))
        raise ProviderRejectedError(
            f"Gemini Live model must be one of {supported}, not {config.model!r}"
        )
    if config.voice_name not in GEMINI_LIVE_VOICES:
        supported_v = ", ".join(GEMINI_LIVE_VOICES)
        raise ProviderRejectedError(
            f"Gemini Live voice must be one of {supported_v}, not {config.voice_name!r}"
        )
    model_path = (
        f"projects/{project_id}/locations/{VERTEX_INDIA_LOCATION}"
        f"/publishers/google/models/{config.model}"
    )
    setup: dict[str, Any] = {
        "model": model_path,
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "temperature": config.temperature,
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": config.voice_name,
                    }
                }
            },
        },
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }
    if config.system_instruction.strip():
        setup["systemInstruction"] = {"parts": [{"text": config.system_instruction.strip()}]}
    if config.tool_declarations:
        setup["tools"] = [{"functionDeclarations": [dict(d) for d in config.tool_declarations]}]
    return {"setup": setup}


def parse_server_message(payload: Mapping[str, Any]) -> list[GeminiLiveEvent]:
    """Decode one JSON message from Vertex BidiGenerateContent into typed events."""
    events: list[GeminiLiveEvent] = []
    server_content = payload.get("serverContent")
    if isinstance(server_content, Mapping):
        if server_content.get("interrupted") is True:
            events.append(GeminiLiveInterrupted())
        in_tx = server_content.get("inputTranscription")
        if isinstance(in_tx, Mapping):
            text = str(in_tx.get("text") or "").strip()
            if text:
                events.append(GeminiLiveInputTranscript(text))
        out_tx = server_content.get("outputTranscription")
        if isinstance(out_tx, Mapping):
            text = str(out_tx.get("text") or "").strip()
            if text:
                events.append(GeminiLiveOutputTranscript(text))
        model_turn = server_content.get("modelTurn")
        if isinstance(model_turn, Mapping):
            parts = model_turn.get("parts")
            if isinstance(parts, Sequence):
                for part in parts:
                    if not isinstance(part, Mapping):
                        continue
                    inline = part.get("inlineData")
                    if not isinstance(inline, Mapping):
                        continue
                    mime = str(inline.get("mimeType") or "").lower()
                    raw_b64 = inline.get("data")
                    if mime.startswith("audio/pcm") and isinstance(raw_b64, str) and raw_b64:
                        with contextlib.suppress(ValueError):
                            events.append(GeminiLiveAudioChunk(base64.b64decode(raw_b64), 24000))
        if server_content.get("turnComplete") is True:
            events.append(GeminiLiveTurnComplete())

    tool_call = payload.get("toolCall")
    if isinstance(tool_call, Mapping):
        fn_calls = tool_call.get("functionCalls")
        if isinstance(fn_calls, Sequence):
            for call in fn_calls:
                if not isinstance(call, Mapping):
                    continue
                name = str(call.get("name") or "").strip()
                if not name:
                    continue
                call_id = str(call.get("id") or name)
                args = call.get("args")
                events.append(
                    GeminiLiveToolCall(
                        call_id=call_id,
                        name=name,
                        args=dict(args) if isinstance(args, Mapping) else {},
                    )
                )

    usage = payload.get("usageMetadata")
    if isinstance(usage, Mapping):
        prompt_tokens = int(usage.get("promptTokenCount") or 0)
        response_tokens = int(usage.get("responseTokenCount") or usage.get("candidatesTokenCount") or 0)
        if prompt_tokens > 0 or response_tokens > 0:
            events.append(GeminiLiveUsage(prompt_tokens=prompt_tokens, response_tokens=response_tokens))

    return events


class GeminiLiveSession:
    """One bidirectional Vertex Gemini Live WebSocket session."""

    def __init__(self, websocket: aiohttp.ClientWebSocketResponse) -> None:
        self._ws = websocket
        self._events: asyncio.Queue[GeminiLiveEvent] = asyncio.Queue()
        self._setup_complete = asyncio.Event()
        self._closed = False
        self._reader = asyncio.create_task(self._read())

    @property
    def closed(self) -> bool:
        return self._closed

    async def _read(self) -> None:
        reason = "closed by Vertex Gemini Live"
        try:
            async for msg in self._ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    raw = msg.data
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    raw = msg.data.decode("utf-8", errors="ignore")
                else:
                    continue
                try:
                    payload = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                if "setupComplete" in payload:
                    self._setup_complete.set()
                for event in parse_server_message(payload):
                    self._events.put_nowait(event)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            reason = f"read failed: {type(error).__name__}"
        self._closed = True
        self._events.put_nowait(GeminiLiveClosed(self._ws.close_code or 1006, reason))

    async def wait_setup_complete(self) -> None:
        try:
            async with asyncio.timeout(10.0):
                await self._setup_complete.wait()
        except TimeoutError:
            raise ProviderTimeoutError("Gemini Live setup timed out") from None

    async def _send_json(self, payload: Mapping[str, Any]) -> None:
        if self._closed:
            raise ProviderUnavailableError("Gemini Live session is closed")
        try:
            await self._ws.send_str(json.dumps(payload, ensure_ascii=False))
        except (aiohttp.ClientError, ConnectionError, RuntimeError) as error:
            raise ProviderUnavailableError(f"Gemini Live send failed: {type(error).__name__}") from None

    async def send_audio(self, pcm_16k: bytes) -> None:
        if not pcm_16k:
            return
        await self._send_json(
            {
                "realtimeInput": {
                    "mediaChunks": [
                        {
                            "mimeType": "audio/pcm;rate=16000",
                            "data": base64.b64encode(pcm_16k).decode("ascii"),
                        }
                    ]
                }
            }
        )

    async def send_text(self, text: str, *, end_of_turn: bool = True) -> None:
        await self._send_json(
            {
                "clientContent": {
                    "turns": [{"role": "user", "parts": [{"text": text}]}],
                    "turnComplete": end_of_turn,
                }
            }
        )

    async def send_tool_response(self, call_id: str, name: str, response: Mapping[str, Any]) -> None:
        await self._send_json(
            {
                "toolResponse": {
                    "functionResponses": [
                        {
                            "id": call_id,
                            "name": name,
                            "response": dict(response),
                        }
                    ]
                }
            }
        )

    async def events(self) -> AsyncIterator[GeminiLiveEvent]:
        while True:
            event = await self._events.get()
            yield event
            if isinstance(event, GeminiLiveClosed):
                return

    async def aclose(self) -> None:
        self._closed = True
        self._reader.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self._reader
        with contextlib.suppress(Exception):
            await self._ws.close()


class GeminiLiveClient:
    """Factory for ``asia-south1`` Vertex Gemini Live native audio sessions."""

    def __init__(self, credentials_path: str, project_id: str) -> None:
        self._credentials: Any = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
            credentials_path, scopes=_SCOPES
        )
        self._project_id = project_id
        self._http: aiohttp.ClientSession | None = None
        self._token_lock = asyncio.Lock()

    @property
    def adapter_name(self) -> str:
        return "gemini_live"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.INDIA

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        credentials = environ.get(CREDENTIALS_VARIABLE, "").strip()
        project = environ.get(PROJECT_VARIABLE, "").strip()
        if not credentials:
            raise ValueError(f"{CREDENTIALS_VARIABLE} is not set")
        if not project:
            raise ValueError(f"{PROJECT_VARIABLE} is not set")
        return cls(credentials, project)

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession()
        return self._http

    async def _access_token(self) -> str:
        async with self._token_lock:
            if not self._credentials.valid or self._credentials.expired:
                await asyncio.to_thread(self._credentials.refresh, AuthRequest(_token_request))
            token = self._credentials.token
            if not isinstance(token, str) or not token:
                raise ProviderUnavailableError("Vertex AI did not return a valid OAuth token")
            return token

    async def open_session(self, config: GeminiLiveConfig) -> GeminiLiveSession:
        _assert_india(GEMINI_LIVE_WS_URL)
        setup_msg = build_setup_payload(self._project_id, config)
        token = await self._access_token()
        try:
            ws = await self._session().ws_connect(
                GEMINI_LIVE_WS_URL,
                headers={"Authorization": f"Bearer {token}"},
                compress=0,
                autoping=True,
                max_msg_size=_MAX_MSG_BYTES,
                timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            )
        except aiohttp.WSServerHandshakeError as error:
            raise ProviderRejectedError(
                f"Gemini Live handshake failed: status {error.status}", vendor_code=error.status
            ) from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(
                f"Gemini Live handshake failed: {type(error).__name__}"
            ) from None
        except TimeoutError:
            raise ProviderTimeoutError("Gemini Live handshake timed out") from None

        session = GeminiLiveSession(ws)
        try:
            await session._send_json(setup_msg)
            await session.wait_setup_complete()
        except BaseException:
            await session.aclose()
            raise
        return session

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None
