"""Gemini for the turn runner: text is delivered as it arrives, so the first clause can go to TTS at once.

The S2 client's `stream_generate` returns only after the stream ends, which is right for a benchmark but
useless to an orchestrator that must act on the first clause while the model is still generating.
`stream_generate_incremental` keeps the S2 client's request construction, SSE parsing and timing semantics (it
reuses `_apply_event`, the same one the S2 benchmark uses) and hands each text chunk to a callback from a
worker thread.

All LLM traffic stays on the `asia-south1` regional host, enforced by `assert_india_host` (FR-02, SC-133,
SC-162).
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Final

import _s3_bootstrap  # noqa: F401
import httpx
from fact_graph import DEFAULT_CATALOG_ITEMS
from prompt_variants import HEADER_STYLE_FULL, compile_s3_prefix
from s2_config import CONNECT_TIMEOUT_S, POOL_TIMEOUT_S, READ_TIMEOUT_S, WRITE_TIMEOUT_S
from s3_config import MAX_OUTPUT_TOKENS, spend_guard
from vertex_client import (
    StreamCapture,
    TextChunk,
    TokenSource,
    _apply_event,
    _auth_headers,
    _request_sent_time,
    assert_india_host,
    build_request_body,
    generation_config_for,
    model_url,
)

MODE_NO_CACHE: Final = "no_cache"
MODE_IMPLICIT: Final = "implicit"
MODE_EXPLICIT: Final = "explicit"
CACHE_MODES: Final = (MODE_NO_CACHE, MODE_IMPLICIT, MODE_EXPLICIT)

#: The transcript is unknown when the call is reserved, so the guard reserves this many extra bytes for it.
_TRANSCRIPT_BYTE_ALLOWANCE: Final = 2048

_DROPPED_RESPONSE_HEADERS: Final = frozenset({"set-cookie", "authorization"})

#: One connection, kept open across the gap between real-time turns. httpx's default expiry of 5 s is shorter
#: than a turn, which would add a TCP and TLS setup to every turn's total that no stage accounts for and that
#: a warm production client does not pay. A turn that still opens one records `llm_new_connection_ms`.
WARM_CONNECTION_LIMITS: Final = httpx.Limits(
    max_connections=1, max_keepalive_connections=1, keepalive_expiry=120.0
)

OnChunk = Callable[[TextChunk], None]
StreamFunction = Callable[[httpx.Client, str, str, Mapping[str, Any], OnChunk], StreamCapture]


def new_warm_http_client() -> httpx.Client:
    """The S2 client's settings, with a connection that survives the gap between real-time turns."""
    return httpx.Client(
        http2=False,
        timeout=httpx.Timeout(
            connect=CONNECT_TIMEOUT_S, read=READ_TIMEOUT_S, write=WRITE_TIMEOUT_S, pool=POOL_TIMEOUT_S
        ),
        limits=WARM_CONNECTION_LIMITS,
    )


def stream_generate_incremental(
    client: httpx.Client,
    url: str,
    access_token: str,
    body: Mapping[str, Any],
    on_chunk: OnChunk,
) -> StreamCapture:
    """Send one streaming request and call `on_chunk` for each text chunk as it arrives. Never retries."""
    assert_india_host(url)
    capture = StreamCapture()

    def trace(event_name: str, _info: Mapping[str, Any]) -> None:
        capture.trace_events.setdefault(event_name, perf_counter())

    capture.started_at = perf_counter()
    try:
        with client.stream(
            "POST", url, headers=_auth_headers(access_token), json=dict(body), extensions={"trace": trace}
        ) as response:
            capture.status_code = response.status_code
            capture.response_headers = {
                name: value
                for name, value in response.headers.items()
                if name.lower() not in _DROPPED_RESPONSE_HEADERS
            }
            capture.headers_received_at = perf_counter()
            if response.status_code != 200:
                capture.error_text = response.read().decode("utf-8", errors="replace")
                return capture
            pending = ""
            for line in response.iter_lines():
                arrival = perf_counter()
                if line.startswith("data:"):
                    pending += line[len("data:") :].lstrip(" ")
                    try:
                        event = json.loads(pending)
                    except json.JSONDecodeError:
                        continue
                    pending = ""
                    chunks_before = len(capture.chunks)
                    if not _apply_event(capture, event, arrival):
                        return capture
                    if len(capture.chunks) > chunks_before:
                        on_chunk(capture.chunks[-1])
                elif not line.strip() and pending:
                    capture.exception = "InvalidStreamEvent: an event ended without valid JSON"
                    return capture
            if pending:
                capture.exception = "InvalidStreamEvent: the stream ended inside an event"
    except httpx.HTTPError as exc:
        capture.exception = f"{type(exc).__name__}: {exc}"
    finally:
        capture.finished_at = perf_counter()
        capture.request_sent_at = _request_sent_time(capture)
    return capture


@dataclass(frozen=True)
class PromptChoice:
    """For one turn: either a system instruction or an explicit cache, and the text used to estimate cost."""

    system_text: str | None
    cache_name: str | None
    estimate_text: str


class PromptSource:
    """Produces the prompt prefix for each turn, in one of the S2 benchmark's cache modes."""

    def __init__(
        self,
        mode: str,
        run_id: str,
        model: str,
        *,
        catalog_items: int = DEFAULT_CATALOG_ITEMS,
        cache_name: str | None = None,
        cache_prefix: str | None = None,
        header_style: str = HEADER_STYLE_FULL,
    ) -> None:
        if mode not in CACHE_MODES:
            raise ValueError(f"unknown cache mode {mode!r}")
        if mode == MODE_EXPLICIT and (cache_name is None or cache_prefix is None):
            raise ValueError("explicit cache mode needs the cache name and its prefix")
        self._mode = mode
        self._catalog_items = catalog_items
        self._header_style = header_style
        self._implicit_prefix = compile_s3_prefix(
            catalog_items, salt=f"implicit-{run_id}-{model}-{header_style}", header_style=header_style
        )
        self._cache_name = cache_name
        self._cache_prefix = cache_prefix

    def for_turn(self) -> PromptChoice:
        if self._mode == MODE_NO_CACHE:
            prefix = compile_s3_prefix(
                self._catalog_items, salt=f"nocache-{secrets.token_hex(8)}", header_style=self._header_style
            )
            return PromptChoice(system_text=prefix, cache_name=None, estimate_text=prefix)
        if self._mode == MODE_IMPLICIT:
            return PromptChoice(
                system_text=self._implicit_prefix, cache_name=None, estimate_text=self._implicit_prefix
            )
        assert self._cache_prefix is not None
        return PromptChoice(system_text=None, cache_name=self._cache_name, estimate_text=self._cache_prefix)


@dataclass
class LlmRequestPlan:
    """What is known about a request before the transcript exists. Built before the timed path starts."""

    model: str
    url: str
    access_token: str
    generation_config: dict[str, Any]
    history_contents: list[dict[str, Any]]
    prompt: PromptChoice
    worst_case_units: dict[str, int]


class StreamHandle:
    """A running generation. `next_chunk` yields text in arrival order and then None at the end."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[TextChunk | None] = asyncio.Queue()
        self._task: asyncio.Future[StreamCapture] | None = None
        self._ended = False

    def _attach(self, task: asyncio.Future[StreamCapture]) -> None:
        self._task = task

    async def next_chunk(self) -> TextChunk | None:
        if self._ended:
            return None
        item = await self.queue.get()
        if item is None:
            self._ended = True
        return item

    async def finish(self) -> StreamCapture:
        """Wait for the stream to end (draining what is left) and return its capture."""
        while not self._ended:
            await self.next_chunk()
        assert self._task is not None
        return await self._task


class GeminiStreamer:
    """Builds and starts Gemini requests. One keep-alive HTTP connection, used by a worker thread."""

    def __init__(
        self,
        client: httpx.Client,
        tokens: TokenSource,
        project_id: str,
        model: str,
        *,
        max_output_tokens: int = MAX_OUTPUT_TOKENS,
        stream_function: StreamFunction = stream_generate_incremental,
    ) -> None:
        self._client = client
        self._tokens = tokens
        self._project_id = project_id
        self.model = model
        self._max_output_tokens = max_output_tokens
        self._stream_function = stream_function
        self._generation_config = generation_config_for(model, max_output_tokens)
        self._url = model_url(project_id, model)

    def prepare(self, prompt: PromptChoice, history: Sequence[tuple[str, str]]) -> LlmRequestPlan:
        """Fetch a token and compute the worst-case cost. Call before the timed path starts."""
        history_contents = [{"role": role, "parts": [{"text": text}]} for role, text in history]
        prompt_upper_bound = spend_guard.gemini_prompt_token_upper_bound(
            prompt.estimate_text, *(text for _, text in history), "x" * _TRANSCRIPT_BYTE_ALLOWANCE
        )
        return LlmRequestPlan(
            model=self.model,
            url=self._url,
            access_token=self._tokens.token(),
            generation_config=dict(self._generation_config),
            history_contents=history_contents,
            prompt=prompt,
            worst_case_units=spend_guard.gemini_worst_case_units(prompt_upper_bound, self._max_output_tokens),
        )

    def start(self, plan: LlmRequestPlan, transcript: str) -> StreamHandle:
        """Start the request in a worker thread. Text chunks reach the returned handle as they arrive."""
        loop = asyncio.get_running_loop()
        handle = StreamHandle()
        contents = [*plan.history_contents, {"role": "user", "parts": [{"text": transcript}]}]
        body = build_request_body(
            contents,
            plan.generation_config,
            system_text=plan.prompt.system_text,
            cached_content=plan.prompt.cache_name,
        )

        def deliver(item: TextChunk | None) -> None:
            loop.call_soon_threadsafe(handle.queue.put_nowait, item)

        def worker() -> StreamCapture:
            try:
                return self._stream_function(self._client, plan.url, plan.access_token, body, deliver)
            finally:
                deliver(None)

        handle._attach(loop.run_in_executor(None, worker))
        return handle
