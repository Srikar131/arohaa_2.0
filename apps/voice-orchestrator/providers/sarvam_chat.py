"""Sarvam's own chat models as the call's language model, an India-hosted choice beside Gemini.

The endpoint speaks the OpenAI chat-completions format and streams server-sent events
(https://docs.sarvam.ai/api-reference/chat/chat-completions, read 2026-11-13). Reasoning is
switched off on every request: left on, the model spends its output tokens thinking before
the caller hears a word.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final, Self

import aiohttp

from arohha_contracts.providers import (
    DataResidency,
    LlmCachedContent,
    LlmCacheRequest,
    LlmFinishReason,
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
    ProviderError,
    ProviderRateLimitedError,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

SARVAM_CHAT_URL: Final = "https://api.sarvam.ai/v1/chat/completions"
# ``-conversations`` is the variant Sarvam describes for real-time voice-agent work.
SARVAM_CHAT_MODELS: Final = frozenset({"sarvam-105b-conversations", "sarvam-105b"})
API_KEY_VARIABLE: Final = "SARVAM_API_KEY"

_TOTAL_TIMEOUT_S: Final = 30.0
_FINISH_REASONS: Final[Mapping[str, LlmFinishReason]] = {
    "stop": "STOP",
    "length": "MAX_TOKENS",
    "content_filter": "SAFETY",
}


def _status_error(status: int) -> ProviderError:
    message = f"Sarvam chat answered with HTTP {status}"
    if status == 429:
        return ProviderRateLimitedError(message, vendor_code=status)
    if 400 <= status < 500:
        return ProviderRejectedError(message, vendor_code=status)
    return ProviderUnavailableError(message, vendor_code=status)


class SarvamChatLlm:
    """Streaming chat on ``sarvam-105b``. It has no context cache."""

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._http: aiohttp.ClientSession | None = None

    @property
    def adapter_name(self) -> str:
        return "sarvam_chat"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.INDIA

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        key = environ.get(API_KEY_VARIABLE, "").strip()
        if not key:
            raise ValueError(f"{API_KEY_VARIABLE} is not set")
        return cls(key)

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_TOTAL_TIMEOUT_S))
        return self._http

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        if request.model not in SARVAM_CHAT_MODELS:
            raise ProviderRejectedError(f"{request.model!r} is not a Sarvam chat model")
        if request.system_instruction is None:
            raise ProviderRejectedError("Sarvam chat has no context cache; send the system instruction")
        messages: list[dict[str, str]] = [{"role": "system", "content": request.system_instruction}]
        messages.extend(
            {"role": "assistant" if turn.role == "model" else "user", "content": turn.text}
            for turn in request.contents
        )
        body: dict[str, Any] = {
            "model": request.model,
            "messages": messages,
            "max_tokens": request.max_output_tokens,
            "stream": True,
            "reasoning_effort": None,
            "stream_options": {"include_usage": True},
        }
        headers = {"api-subscription-key": self._api_key}
        finish: LlmFinishReason | None = None
        usage: Mapping[str, Any] = {}
        response_id = ""
        try:
            async with self._session().post(SARVAM_CHAT_URL, headers=headers, json=body) as response:
                if response.status != 200:
                    raise _status_error(response.status)
                async for raw in response.content:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[len("data:") :].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except ValueError:
                        raise ProviderUnavailableError("Sarvam chat sent an event that is not JSON") from None
                    if isinstance(event.get("error"), Mapping):
                        raise ProviderUnavailableError("Sarvam chat reported an error in the stream")
                    response_id = str(event.get("id") or response_id)
                    if isinstance(event.get("usage"), Mapping):
                        usage = event["usage"]
                    for choice in event.get("choices") or []:
                        text = (choice.get("delta") or {}).get("content")
                        if text:
                            yield LlmTextDelta(str(text))
                        reason = choice.get("finish_reason")
                        if reason:
                            finish = _FINISH_REASONS.get(str(reason), "STOP")
        except TimeoutError:
            raise ProviderTimeoutError("Sarvam chat did not answer in time") from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(f"Sarvam chat request failed: {type(error).__name__}") from None
        if finish is None:
            raise ProviderUnavailableError("the Sarvam chat stream ended without a finish reason")
        details = usage.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, Mapping) else 0
        yield LlmStreamFinished(
            finish,
            LlmUsage(
                int(usage.get("prompt_tokens") or 0),
                int(cached or 0),
                int(usage.get("completion_tokens") or 0),
                0,
                int(usage.get("total_tokens") or 0),
            ),
            request.model,
            response_id,
        )

    async def create_cached_content(self, request: LlmCacheRequest) -> LlmCachedContent:
        raise ProviderRejectedError("Sarvam chat has no context cache")

    async def delete_cached_content(self, name: str) -> None:
        raise ProviderRejectedError("Sarvam chat has no context cache")

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None
