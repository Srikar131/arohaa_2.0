"""Incremental streaming from Gemini: region lock, delivery order, errors, prompt modes and request shape."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from llm_stream import (
    MODE_EXPLICIT,
    MODE_IMPLICIT,
    MODE_NO_CACHE,
    WARM_CONNECTION_LIMITS,
    GeminiStreamer,
    PromptChoice,
    PromptSource,
    new_warm_http_client,
    stream_generate_incremental,
)
from s2_config import INFERENCE_HOST
from vertex_client import RegionViolation, StreamCapture, TextChunk

URL = (
    f"https://{INFERENCE_HOST}/v1/projects/p/locations/asia-south1/publishers/google/models/m:"
    "streamGenerateContent?alt=sse"
)


def sse(*events: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(event, ensure_ascii=False)}\n\n" for event in events).encode("utf-8")


def text_event(
    text: str, *, finish: str | None = None, usage: dict[str, Any] | None = None
) -> dict[str, Any]:
    candidate: dict[str, Any] = {"content": {"parts": [{"text": text}]}}
    if finish:
        candidate["finishReason"] = finish
    event: dict[str, Any] = {"candidates": [candidate]}
    if usage:
        event["usageMetadata"] = usage
    return event


def client_returning(response: httpx.Response) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda request: response))


def test_the_connection_outlives_the_gap_between_real_time_turns() -> None:
    # A real-time turn takes around 8 to 12 s, so httpx's 5 s default would reconnect on every turn.
    assert WARM_CONNECTION_LIMITS.keepalive_expiry is not None
    assert WARM_CONNECTION_LIMITS.keepalive_expiry >= 60.0
    assert WARM_CONNECTION_LIMITS.max_connections == 1
    with new_warm_http_client() as client:
        assert isinstance(client, httpx.Client)


def test_a_foreign_host_is_refused_before_sending() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client, pytest.raises(RegionViolation):
        stream_generate_incremental(
            client, "https://aiplatform.googleapis.com/x", "t", {}, lambda chunk: None
        )
    assert calls == []


def test_chunks_are_delivered_in_order_as_they_arrive() -> None:
    body = sse(
        text_event('{"status":"VERIFIED"}\n'),
        text_event("Hello there, "),
        text_event("how are you?", finish="STOP", usage={"promptTokenCount": 10, "candidatesTokenCount": 5}),
    )
    delivered: list[TextChunk] = []
    with client_returning(httpx.Response(200, content=body)) as client:
        capture = stream_generate_incremental(client, URL, "t", {}, delivered.append)
    assert [chunk.text for chunk in delivered] == ['{"status":"VERIFIED"}\n', "Hello there, ", "how are you?"]
    assert capture.text == '{"status":"VERIFIED"}\nHello there, how are you?'
    assert capture.status_code == 200
    assert capture.finish_reason == "STOP"
    assert capture.usage_metadata == {"promptTokenCount": 10, "candidatesTokenCount": 5}


def test_a_non_200_response_is_captured_without_chunks() -> None:
    delivered: list[TextChunk] = []
    with client_returning(httpx.Response(429, content=b"slow down")) as client:
        capture = stream_generate_incremental(client, URL, "t", {}, delivered.append)
    assert delivered == []
    assert capture.status_code == 429
    assert capture.error_text == "slow down"


def test_a_broken_event_is_reported() -> None:
    with client_returning(httpx.Response(200, content=b"data: {not json\n\n")) as client:
        capture = stream_generate_incremental(client, URL, "t", {}, lambda chunk: None)
    assert capture.exception is not None


def test_prompt_source_modes() -> None:
    no_cache = PromptSource(MODE_NO_CACHE, "run", "m", catalog_items=2)
    first, second = no_cache.for_turn(), no_cache.for_turn()
    assert first.system_text != second.system_text  # a fresh salt per turn
    implicit = PromptSource(MODE_IMPLICIT, "run", "m", catalog_items=2)
    assert implicit.for_turn().system_text == implicit.for_turn().system_text
    explicit = PromptSource(
        MODE_EXPLICIT, "run", "m", catalog_items=2, cache_name="projects/x", cache_prefix="prefix"
    )
    choice = explicit.for_turn()
    assert choice.system_text is None
    assert choice.cache_name == "projects/x"
    assert choice.estimate_text == "prefix"


def test_explicit_mode_needs_a_cache() -> None:
    with pytest.raises(ValueError, match="explicit"):
        PromptSource(MODE_EXPLICIT, "run", "m")
    with pytest.raises(ValueError, match="unknown"):
        PromptSource("unknown", "run", "m")


class StaticTokens:
    def token(self) -> str:
        return "access-token"


def make_streamer(stream_function: Any) -> GeminiStreamer:
    return GeminiStreamer(
        client=None,  # type: ignore[arg-type]
        tokens=StaticTokens(),
        project_id="proj",
        model="gemini-3.5-flash-lite",
        stream_function=stream_function,
    )


def test_prepare_builds_the_plan_and_reserves_for_the_transcript() -> None:
    streamer = make_streamer(lambda *args: StreamCapture())
    prompt = PromptChoice(system_text="system", cache_name=None, estimate_text="system")
    history = [("user", "hello"), ("model", "world")]
    plan = streamer.prepare(prompt, history)
    assert plan.url.startswith(f"https://{INFERENCE_HOST}/v1/projects/proj/locations/asia-south1/")
    assert plan.access_token == "access-token"
    assert plan.history_contents == [
        {"role": "user", "parts": [{"text": "hello"}]},
        {"role": "model", "parts": [{"text": "world"}]},
    ]
    # The reservation covers the prefix, the history and an allowance for the transcript.
    assert plan.worst_case_units["input_tokens"] > 2000
    assert plan.worst_case_units["output_tokens"] > 0


def test_start_delivers_chunks_and_the_end_marker_to_the_handle() -> None:
    captured_body: dict[str, Any] = {}

    def fake_stream(client: Any, url: str, token: str, body: Any, on_chunk: Any) -> StreamCapture:
        captured_body.update(body)
        for index, text in enumerate(["one ", "two."]):
            on_chunk(TextChunk(arrival=float(index), text=text))
        capture = StreamCapture()
        capture.status_code = 200
        return capture

    async def scenario() -> tuple[list[str], StreamCapture]:
        streamer = make_streamer(fake_stream)
        prompt = PromptChoice(system_text="sys", cache_name=None, estimate_text="sys")
        plan = streamer.prepare(prompt, [])
        handle = streamer.start(plan, "the transcript")
        texts: list[str] = []
        while (chunk := await handle.next_chunk()) is not None:
            texts.append(chunk.text)
        return texts, await handle.finish()

    texts, capture = asyncio.run(scenario())
    assert texts == ["one ", "two."]
    assert capture.status_code == 200
    assert captured_body["contents"] == [{"role": "user", "parts": [{"text": "the transcript"}]}]
    assert captured_body["systemInstruction"] == {"parts": [{"text": "sys"}]}


def test_start_with_an_explicit_cache_sends_no_system_instruction() -> None:
    bodies: list[dict[str, Any]] = []

    def fake_stream(client: Any, url: str, token: str, body: Any, on_chunk: Any) -> StreamCapture:
        bodies.append(dict(body))
        return StreamCapture()

    async def scenario() -> None:
        streamer = make_streamer(fake_stream)
        prompt = PromptChoice(system_text=None, cache_name="projects/x/cachedContents/1", estimate_text="p")
        handle = streamer.start(streamer.prepare(prompt, []), "text")
        await handle.finish()

    asyncio.run(scenario())
    assert bodies[0]["cachedContent"] == "projects/x/cachedContents/1"
    assert "systemInstruction" not in bodies[0]


def test_an_exception_in_the_stream_function_reaches_finish() -> None:
    def failing_stream(client: Any, url: str, token: str, body: Any, on_chunk: Any) -> StreamCapture:
        raise RuntimeError("boom")

    async def scenario() -> None:
        streamer = make_streamer(failing_stream)
        prompt = PromptChoice(system_text="s", cache_name=None, estimate_text="s")
        handle = streamer.start(streamer.prepare(prompt, []), "text")
        assert await handle.next_chunk() is None
        await handle.finish()

    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(scenario())
