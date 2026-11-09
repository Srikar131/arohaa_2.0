"""The Vertex Gemini mock: stream shape, vendor rules and chaos (P0-V1, SC-133, SC-135, SC-162)."""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import AsyncIterator

import pytest
from mocks.chaos import ChaosProfile
from mocks.llm_streaming import VertexGeminiLlmMock, header_line

from arohha_contracts.providers import (
    LlmCacheRequest,
    LlmContent,
    LlmFunctionCall,
    LlmStreamFinished,
    LlmStreamingProvider,
    LlmStreamRequest,
    LlmTextDelta,
    ProviderDataResidencyError,
    ProviderRateLimitedError,
    ProviderRejectedError,
    ProviderUnavailableError,
)


async def collect[T](stream: AsyncIterator[T]) -> list[T]:
    return [item async for item in stream]


async def record_text(stream: AsyncIterator[object], sink: list[str]) -> None:
    async for event in stream:
        if isinstance(event, LlmTextDelta):
            sink.append(event.text)


def request(**overrides: object) -> LlmStreamRequest:
    values: dict[str, object] = {
        "model": "gemini-3.5-flash-lite",
        "contents": (LlmContent(role="user", text="What are your timings?"),),
        "thinking_level": "MINIMAL",
        "max_output_tokens": 128,
        "system_instruction": "You answer calls for a synthetic clinic.",
    }
    values.update(overrides)
    return LlmStreamRequest(**values)  # type: ignore[arg-type]


def test_mock_conforms_to_the_port() -> None:
    adapter: LlmStreamingProvider = VertexGeminiLlmMock()
    assert isinstance(adapter, LlmStreamingProvider)


async def test_the_default_response_is_a_verified_header_then_speech() -> None:
    events = await collect(VertexGeminiLlmMock().stream_generate_content(request()))
    text = "".join(event.text for event in events if isinstance(event, LlmTextDelta))
    header, _, speech = text.partition("\n")
    assert json.loads(header) == {"status": "VERIFIED"}
    assert speech
    finished = events[-1]
    assert isinstance(finished, LlmStreamFinished)
    assert finished.finish_reason == "STOP"
    assert finished.usage.total_token_count == (
        finished.usage.prompt_token_count + finished.usage.candidates_token_count
    )


async def test_scripted_text_is_reassembled_from_chunks() -> None:
    mock = VertexGeminiLlmMock(chunk_chars=5)
    scripted = header_line({"status": "VERIFIED"}) + "We open at ten on Tuesdays."
    mock.queue_response(scripted)
    events = await collect(mock.stream_generate_content(request()))
    deltas = [event for event in events if isinstance(event, LlmTextDelta)]
    assert len(deltas) > 3
    assert "".join(delta.text for delta in deltas) == scripted
    assert isinstance(events[-1], LlmStreamFinished)


async def test_function_calls_and_final_thought_signatures_are_streamed() -> None:
    mock = VertexGeminiLlmMock()
    mock.queue_response(
        "Checking the calendar.",
        function_calls=(("check_slot", {"date": "2026-11-10"}),),
        thought_signature="sig-1",
    )
    events = await collect(mock.stream_generate_content(request()))
    calls = [event for event in events if isinstance(event, LlmFunctionCall)]
    assert calls == [
        LlmFunctionCall(name="check_slot", args={"date": "2026-11-10"}, thought_signature="sig-1")
    ]
    assert LlmTextDelta(text="", thought_signature="sig-1") in events


def test_a_location_outside_india_is_refused_before_anything_is_sent() -> None:
    with pytest.raises(ProviderDataResidencyError, match="asia-south1"):
        request(location="us-central1")
    with pytest.raises(ProviderDataResidencyError):
        LlmCacheRequest(
            model="gemini-3.5-flash",
            system_instruction="x",
            ttl_seconds=60,
            display_name="d",
            location="global",
        )


def test_exactly_one_of_system_instruction_and_cached_content_is_required() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        request(system_instruction=None)
    with pytest.raises(ValueError, match="exactly one"):
        request(cached_content="projects/p/locations/asia-south1/cachedContents/x")


async def test_vendor_rules_are_enforced() -> None:
    mock = VertexGeminiLlmMock()
    with pytest.raises(ProviderRejectedError) as unknown:
        await collect(mock.stream_generate_content(request(model="gemini-2.5-flash")))
    assert unknown.value.vendor_code == 404
    contents = (LlmContent("user", "hi"), LlmContent("model", '{"status":"VERIFIED"}'))
    with pytest.raises(ProviderRejectedError) as prefill:
        await collect(mock.stream_generate_content(request(contents=contents)))
    assert prefill.value.vendor_code == 400


async def test_cached_content_lifecycle() -> None:
    now = [dt.datetime(2026, 11, 9, 12, 0, tzinfo=dt.UTC)]
    mock = VertexGeminiLlmMock(now=lambda: now[0])
    with pytest.raises(ProviderRejectedError) as too_small:
        await mock.create_cached_content(
            LlmCacheRequest(
                model="gemini-3.5-flash", system_instruction="short", ttl_seconds=600, display_name="t"
            )
        )
    assert too_small.value.vendor_code == 400

    cache = await mock.create_cached_content(
        LlmCacheRequest(
            model="gemini-3.5-flash", system_instruction="x" * 20000, ttl_seconds=600, display_name="tenant-1"
        )
    )
    assert cache.name.startswith("projects/mock/locations/asia-south1/cachedContents/")

    events = await collect(
        mock.stream_generate_content(
            request(model="gemini-3.5-flash", system_instruction=None, cached_content=cache.name)
        )
    )
    assert isinstance(events[-1], LlmStreamFinished)
    assert events[-1].usage.cached_content_token_count > 0

    wrong_model = request(model="gemini-3.5-flash-lite", system_instruction=None, cached_content=cache.name)
    with pytest.raises(ProviderRejectedError):
        await collect(mock.stream_generate_content(wrong_model))

    now[0] += dt.timedelta(seconds=601)
    with pytest.raises(ProviderRejectedError):
        await collect(
            mock.stream_generate_content(
                request(model="gemini-3.5-flash", system_instruction=None, cached_content=cache.name)
            )
        )

    await mock.delete_cached_content(cache.name)
    with pytest.raises(ProviderRejectedError) as gone:
        await mock.delete_cached_content(cache.name)
    assert gone.value.vendor_code == 404


async def test_chaos_latency_delays_the_first_event() -> None:
    mock = VertexGeminiLlmMock(chaos=ChaosProfile(latency_ms=60))
    started = time.perf_counter()
    stream = mock.stream_generate_content(request())
    first = await stream.__anext__()
    elapsed_ms = (time.perf_counter() - started) * 1000
    assert isinstance(first, LlmTextDelta)
    assert elapsed_ms >= 50
    async for _ in stream:
        pass


async def test_chaos_rate_limit_then_recovery() -> None:
    mock = VertexGeminiLlmMock(
        chaos=ChaosProfile(fail_next=1, failure_kind="rate_limited", failure_vendor_code=429)
    )
    with pytest.raises(ProviderRateLimitedError) as limited:
        await collect(mock.stream_generate_content(request()))
    assert limited.value.vendor_code == 429
    assert limited.value.retryable is True
    assert (await collect(mock.stream_generate_content(request())))[-1]


async def test_chaos_mid_stream_drop_after_some_text() -> None:
    mock = VertexGeminiLlmMock(chaos=ChaosProfile(stream_break_after_chunks=1))
    seen: list[str] = []
    with pytest.raises(ProviderUnavailableError):
        await record_text(mock.stream_generate_content(request()), seen)
    assert len(seen) == 1


async def test_chaos_failure_rate_is_reproducible_with_a_seed() -> None:
    outcomes: list[list[bool]] = []
    for _ in range(2):
        mock = VertexGeminiLlmMock(chaos=ChaosProfile(failure_rate=0.5, seed=42))
        outcome: list[bool] = []
        for _ in range(20):
            try:
                await collect(mock.stream_generate_content(request()))
                outcome.append(True)
            except ProviderUnavailableError:
                outcome.append(False)
        outcomes.append(outcome)
    assert outcomes[0] == outcomes[1]
    assert True in outcomes[0]
    assert False in outcomes[0]
