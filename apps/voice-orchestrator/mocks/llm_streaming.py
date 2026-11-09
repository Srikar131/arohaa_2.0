"""Local stand-in for Gemini streaming on Vertex AI, ``asia-south1``. MOCK_PROVIDER_NOT_FOR_PROD.

It is used while the real adapter does not exist (Sprint 1) and for offline tests afterwards. It
streams a scripted one-line control header and speech in chunks, like ``streamGenerateContent``
in plain-text mode, enforces what Vertex enforces (P0-V1 Q4 and Q5, SC-133, SC-135), and can
simulate slow first tokens, 429s, 5xx responses and mid-stream drops through ``ChaosProfile``.
Nothing here opens a network connection.
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, Self

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    VERTEX_INDIA_MODELS,
    VERTEX_MINIMUM_CACHE_TOKENS,
    DataResidency,
    LlmCachedContent,
    LlmCacheRequest,
    LlmFinishReason,
    LlmFunctionCall,
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
    ProviderRejectedError,
)
from mocks.chaos import ChaosProfile

# A verified header (Doc 03 layer 1) and one spoken clause with no numbers, so the verifier passes it.
DEFAULT_HEADER = '{"status":"VERIFIED"}'
DEFAULT_SPEECH = "నమస్కారం, మీకు ఎలా సహాయం చేయగలను?"


@dataclass(frozen=True, slots=True)
class ScriptedLlmResponse:
    """One queued model response: text streamed in chunks, then optional function calls."""

    text: str
    function_calls: tuple[tuple[str, Mapping[str, object]], ...] = ()
    finish_reason: LlmFinishReason = "STOP"
    thought_signature: str | None = None


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class VertexGeminiLlmMock:
    """Answers ``stream_generate_content`` from a queue of scripted responses."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "vertex_gemini_llm_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(
        self,
        *,
        chaos: ChaosProfile | None = None,
        chunk_chars: int = 24,
        now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        if chunk_chars <= 0:
            raise ValueError("chunk_chars must be positive")
        self._chaos = chaos or ChaosProfile()
        self._chunk_chars = chunk_chars
        self._now = now
        self._script: deque[ScriptedLlmResponse] = deque()
        self._caches: dict[str, tuple[str, dt.datetime]] = {}
        self.requests: list[LlmStreamRequest] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    def queue_response(self, text: str, **options: object) -> None:
        """Queue one scripted response; see ``ScriptedLlmResponse`` for the options."""
        self._script.append(ScriptedLlmResponse(text=text, **options))  # type: ignore[arg-type]

    def _next_response(self) -> ScriptedLlmResponse:
        if self._script:
            return self._script.popleft()
        return ScriptedLlmResponse(text=f"{DEFAULT_HEADER}\n{DEFAULT_SPEECH}")

    def _validate(self, request: LlmStreamRequest) -> None:
        if request.model not in VERTEX_INDIA_MODELS:
            raise ProviderRejectedError(
                f"model {request.model!r} is not available in {VERTEX_INDIA_LOCATION}", vendor_code=404
            )
        last_role = request.contents[-1].role
        if last_role != "user":
            # P0-V1 Q5: Vertex rejects a last turn with role model, so there is no prefill.
            raise ProviderRejectedError(
                "the last content must have role user (no model prefill)", vendor_code=400
            )
        if request.cached_content is not None:
            cached = self._caches.get(request.cached_content)
            if cached is None:
                raise ProviderRejectedError(
                    f"cached content not found: {request.cached_content}", vendor_code=404
                )
            cache_model, expires = cached
            if self._now() >= expires:
                raise ProviderRejectedError("the cached content has expired", vendor_code=404)
            if cache_model != request.model:
                raise ProviderRejectedError(
                    "the cached content belongs to a different model", vendor_code=400
                )

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        await self._chaos.before_call("stream_generate_content")
        self._validate(request)
        self.requests.append(request)
        response = self._next_response()

        emitted = 0
        pieces = _split_text(response.text, self._chunk_chars)
        for piece in pieces:
            await self._chaos.before_chunk("stream_generate_content", emitted)
            yield LlmTextDelta(text=piece, thought_signature=None)
            emitted += 1
        for name, args in response.function_calls:
            await self._chaos.before_chunk("stream_generate_content", emitted)
            yield LlmFunctionCall(name=name, args=args, thought_signature=response.thought_signature)
            emitted += 1
        if response.thought_signature is not None:
            # A signature can arrive in a final part with empty text (P0-V1 Q5).
            await self._chaos.before_chunk("stream_generate_content", emitted)
            yield LlmTextDelta(text="", thought_signature=response.thought_signature)
            emitted += 1
        await self._chaos.before_chunk("stream_generate_content", emitted)
        yield self._finished(request, response)

    def _finished(self, request: LlmStreamRequest, response: ScriptedLlmResponse) -> LlmStreamFinished:
        prompt_text = (request.system_instruction or "") + "".join(item.text for item in request.contents)
        cached_tokens = 0
        if request.cached_content is not None:
            cached_tokens = VERTEX_MINIMUM_CACHE_TOKENS
        prompt_tokens = _estimate_tokens(prompt_text) + cached_tokens
        output_tokens = _estimate_tokens(response.text) + len(response.function_calls) * 8
        usage = LlmUsage(
            prompt_token_count=prompt_tokens,
            cached_content_token_count=cached_tokens,
            candidates_token_count=output_tokens,
            thoughts_token_count=0,
            total_token_count=prompt_tokens + output_tokens,
        )
        return LlmStreamFinished(
            finish_reason=response.finish_reason,
            usage=usage,
            model_version=request.model,
            response_id=uuid.uuid4().hex,
        )

    async def create_cached_content(self, request: LlmCacheRequest) -> LlmCachedContent:
        await self._chaos.before_call("create_cached_content")
        if request.model not in VERTEX_INDIA_MODELS:
            raise ProviderRejectedError(
                f"model {request.model!r} is not available in {VERTEX_INDIA_LOCATION}", vendor_code=404
            )
        tokens = _estimate_tokens(request.system_instruction)
        if tokens < VERTEX_MINIMUM_CACHE_TOKENS:
            raise ProviderRejectedError(
                f"a cache needs at least {VERTEX_MINIMUM_CACHE_TOKENS} tokens, this one has about {tokens}",
                vendor_code=400,
            )
        name = f"projects/mock/locations/{VERTEX_INDIA_LOCATION}/cachedContents/{uuid.uuid4().hex}"
        expires = self._now() + dt.timedelta(seconds=request.ttl_seconds)
        self._caches[name] = (request.model, expires)
        self._chaos.after_effect("create_cached_content")
        return LlmCachedContent(
            name=name,
            model=request.model,
            display_name=request.display_name,
            total_token_count=tokens,
            expire_time=expires,
        )

    async def delete_cached_content(self, name: str) -> None:
        await self._chaos.before_call("delete_cached_content")
        if self._caches.pop(name, None) is None:
            raise ProviderRejectedError(f"cached content not found: {name}", vendor_code=404)

    async def aclose(self) -> None:
        self.closed = True


def _split_text(text: str, chunk_chars: int) -> Sequence[str]:
    """Split on code-point boundaries, never inside a surrogate-free Python character."""
    return [text[start : start + chunk_chars] for start in range(0, len(text), chunk_chars)] or [""]


def header_line(fields: Mapping[str, object]) -> str:
    """A control-header line for test scripts, with a trailing newline."""
    return f"{json.dumps(fields, ensure_ascii=False, separators=(',', ':'))}\n"
