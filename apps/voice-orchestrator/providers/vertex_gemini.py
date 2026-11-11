"""Gemini on Vertex AI, only through the ``asia-south1`` regional host (FR-02, SC-133).

The request and stream shapes are the ones the Phase 0 benchmark measured
(engineering/spikes/s2-llm-benchmark/vertex_client.py). Requests are never retried here.

The OAuth token call goes to Google's token endpoint and carries no prompt or caller content.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Mapping
from typing import Any, Final, Self
from urllib.parse import urlsplit

import aiohttp

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    VERTEX_INDIA_MODELS,
    DataResidency,
    LlmCachedContent,
    LlmCacheRequest,
    LlmFunctionCall,
    LlmStreamEvent,
    LlmStreamFinished,
    LlmStreamRequest,
    LlmTextDelta,
    LlmUsage,
    ProviderDataResidencyError,
    ProviderError,
    ProviderRateLimitedError,
    ProviderRejectedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

INFERENCE_HOST: Final = f"{VERTEX_INDIA_LOCATION}-aiplatform.googleapis.com"
CREDENTIALS_VARIABLE: Final = "GOOGLE_APPLICATION_CREDENTIALS"
PROJECT_VARIABLE: Final = "GOOGLE_VERTEX_PROJECT_ID"
_SCOPES: Final = ("https://www.googleapis.com/auth/cloud-platform",)
# A caller is waiting in silence: if the model sends nothing for 4 s the turn fails, and the caller
# hears the safe script instead of dead air.
_TIMEOUT: Final = aiohttp.ClientTimeout(total=20, connect=3, sock_read=4)


def _assert_india(url: str) -> None:
    host = urlsplit(url).hostname
    if host != INFERENCE_HOST:
        raise ProviderDataResidencyError(f"refusing to call {host!r}: only {INFERENCE_HOST} is allowed")


def _status_error(status: int, body: str) -> ProviderError:
    try:
        message = str(json.loads(body)["error"]["message"])[:300]
    except (ValueError, KeyError, TypeError):
        message = body[:300]
    text = f"Vertex AI answered {status}: {message}"
    if status == 429:
        return ProviderRateLimitedError(text, vendor_code=status)
    if status >= 500:
        return ProviderUnavailableError(text, vendor_code=status)
    return ProviderRejectedError(text, vendor_code=status)


class _TokenResponse:
    def __init__(self, status: int, headers: Mapping[str, str], data: bytes) -> None:
        self.status = status
        self.headers = headers
        self.data = data


def _token_request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float | None = None,
    **_: Any,
) -> _TokenResponse:
    """The HTTP call google-auth makes to fetch an access token, over the standard library.

    google-auth ships transports for ``requests`` and ``urllib3`` only, and the worker has neither.
    """
    if urlsplit(url).scheme != "https":
        raise ValueError("the token endpoint must be https")
    request = urllib.request.Request(url, data=body, headers=dict(headers or {}), method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout or 10) as response:  # noqa: S310
            return _TokenResponse(response.status, dict(response.headers), response.read())
    except urllib.error.HTTPError as error:
        return _TokenResponse(error.code, dict(error.headers), error.read())


class VertexGeminiLlm:
    """Streaming Gemini for live turns, with the explicit-cache calls the port defines."""

    def __init__(self, credentials_path: str, project_id: str) -> None:
        from google.oauth2 import service_account

        self._credentials: Any = service_account.Credentials.from_service_account_file(  # type: ignore[no-untyped-call]
            credentials_path, scopes=_SCOPES
        )
        self._project_id = project_id
        self._http: aiohttp.ClientSession | None = None
        self._token_lock = asyncio.Lock()

    @property
    def adapter_name(self) -> str:
        return "vertex"

    @property
    def residency(self) -> DataResidency:
        return DataResidency.INDIA

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        path = environ.get(CREDENTIALS_VARIABLE, "").strip()
        project = environ.get(PROJECT_VARIABLE, "").strip()
        if not path:
            raise ValueError(f"{CREDENTIALS_VARIABLE} is not set")
        if not project:
            raise ValueError(f"{PROJECT_VARIABLE} is not set")
        return cls(path, project)

    def _base(self) -> str:
        return f"https://{INFERENCE_HOST}/v1/projects/{self._project_id}/locations/{VERTEX_INDIA_LOCATION}"

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            # One warm connection pool: a new TLS setup on every turn would cost the caller time.
            connector = aiohttp.TCPConnector(limit=8, keepalive_timeout=120)
            self._http = aiohttp.ClientSession(connector=connector, timeout=_TIMEOUT)
        return self._http

    def _refresh(self) -> None:
        self._credentials.refresh(_token_request)

    async def _headers(self) -> dict[str, str]:
        async with self._token_lock:
            expiry = self._credentials.expiry
            fresh = (
                self._credentials.token is not None
                and expiry is not None
                and expiry - dt.datetime.now(dt.UTC).replace(tzinfo=None) > dt.timedelta(minutes=5)
            )
            if not fresh:
                try:
                    await asyncio.to_thread(self._refresh)
                except Exception as error:
                    raise ProviderUnavailableError(
                        f"could not get a Google access token: {type(error).__name__}"
                    ) from None
        return {"Authorization": f"Bearer {self._credentials.token}", "Content-Type": "application/json"}

    async def warm_up(self) -> None:
        """Fetch the access token before a call needs it."""
        await self._headers()

    async def stream_generate_content(self, request: LlmStreamRequest) -> AsyncIterator[LlmStreamEvent]:
        if request.model not in VERTEX_INDIA_MODELS:
            raise ProviderRejectedError(f"{request.model!r} is not served from {VERTEX_INDIA_LOCATION}")
        url = f"{self._base()}/publishers/google/models/{request.model}:streamGenerateContent?alt=sse"
        _assert_india(url)
        contents = []
        for turn in request.contents:
            part: dict[str, Any] = {"text": turn.text}
            if turn.thought_signature:
                part["thoughtSignature"] = turn.thought_signature
            contents.append({"role": turn.role, "parts": [part]})
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "maxOutputTokens": request.max_output_tokens,
                "thinkingConfig": {"thinkingLevel": request.thinking_level},
            },
        }
        if request.cached_content is not None:
            body["cachedContent"] = request.cached_content
        else:
            body["systemInstruction"] = {"parts": [{"text": request.system_instruction}]}
        if request.tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": tool.name,
                            "description": tool.description,
                            "parameters": dict(tool.parameters_json_schema),
                        }
                        for tool in request.tools
                    ]
                }
            ]
        headers = await self._headers()
        finished = False
        try:
            async with self._session().post(url, headers=headers, json=body) as response:
                if response.status != 200:
                    raise _status_error(response.status, await response.text())
                async for raw in response.content:
                    line = raw.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[len("data:") :])
                    except ValueError:
                        raise ProviderUnavailableError(
                            "Vertex AI sent a stream event that is not JSON"
                        ) from None
                    if "error" in event:
                        error = event["error"]
                        raise _status_error(int(error.get("code") or 500), json.dumps({"error": error}))
                    candidates = event.get("candidates") or [{}]
                    candidate = candidates[0]
                    for part in (candidate.get("content") or {}).get("parts") or []:
                        signature = part.get("thoughtSignature")
                        if "functionCall" in part:
                            call = part["functionCall"]
                            yield LlmFunctionCall(
                                str(call.get("name", "")), call.get("args") or {}, signature
                            )
                        elif not part.get("thought") and (part.get("text") or signature):
                            yield LlmTextDelta(str(part.get("text") or ""), signature)
                    if candidate.get("finishReason"):
                        usage = event.get("usageMetadata") or {}
                        finished = True
                        yield LlmStreamFinished(
                            candidate["finishReason"],
                            LlmUsage(
                                int(usage.get("promptTokenCount") or 0),
                                int(usage.get("cachedContentTokenCount") or 0),
                                int(usage.get("candidatesTokenCount") or 0),
                                int(usage.get("thoughtsTokenCount") or 0),
                                int(usage.get("totalTokenCount") or 0),
                            ),
                            str(event.get("modelVersion", "")),
                            str(event.get("responseId", "")),
                        )
        except TimeoutError:
            raise ProviderTimeoutError("Vertex AI did not answer in time") from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(f"Vertex AI request failed: {type(error).__name__}") from None
        if not finished:
            raise ProviderUnavailableError("the Vertex AI stream ended without a finish reason")

    async def create_cached_content(self, request: LlmCacheRequest) -> LlmCachedContent:
        url = f"{self._base()}/cachedContents"
        _assert_india(url)
        body = {
            "model": f"projects/{self._project_id}/locations/{VERTEX_INDIA_LOCATION}"
            f"/publishers/google/models/{request.model}",
            "displayName": request.display_name,
            "systemInstruction": {"parts": [{"text": request.system_instruction}]},
            "ttl": f"{request.ttl_seconds}s",
        }
        try:
            async with self._session().post(url, headers=await self._headers(), json=body) as response:
                text = await response.text()
                if response.status != 200:
                    raise _status_error(response.status, text)
        except TimeoutError:
            raise ProviderTimeoutError("Vertex AI did not answer in time") from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(f"Vertex AI request failed: {type(error).__name__}") from None
        created = json.loads(text)
        return LlmCachedContent(
            name=str(created["name"]),
            model=request.model,
            display_name=str(created.get("displayName", request.display_name)),
            total_token_count=int((created.get("usageMetadata") or {}).get("totalTokenCount") or 0),
            expire_time=dt.datetime.fromisoformat(str(created["expireTime"]).replace("Z", "+00:00")),
        )

    async def delete_cached_content(self, name: str) -> None:
        url = f"https://{INFERENCE_HOST}/v1/{name}"
        _assert_india(url)
        try:
            async with self._session().delete(url, headers=await self._headers()) as response:
                if response.status not in (200, 404):
                    raise _status_error(response.status, await response.text())
        except TimeoutError:
            raise ProviderTimeoutError("Vertex AI did not answer in time") from None
        except aiohttp.ClientError as error:
            raise ProviderUnavailableError(f"Vertex AI request failed: {type(error).__name__}") from None

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None
