"""A thin, no-retry client for Gemini on Vertex AI, restricted to the asia-south1 hostname.

Design points the brief and spec corrections require:
    * Only `asia-south1-aiplatform.googleapis.com` is reachable from here. Any other host raises
      `RegionViolation` before a byte is sent (FR-02, SC-133).
    * No retries at any layer. A refusal is recorded and reported, never routed around.
    * `streamGenerateContent` with `alt=sse`, `responseSchema` not used, thinking set explicitly
      (SC-135). `includeThoughts` is never set (SC-133).
    * Latency stages are measured from the moment the request has been written to the socket, using
      the HTTP library's trace hook, so connection setup is excluded and measured separately (FR-11).

Secrets: nothing in this module prints or stores credentials. Results pass through `Redactor` before
they are written, which also removes the project ID and the service-account email.

Official references, all checked 2026-11-08 (host docs.cloud.google.com, under
/gemini-enterprise-agent-platform/):
    reference/rest/v1/GenerateContentResponse (usageMetadata, trafficType)
    reference/rest/v1/projects.locations.publishers.models/streamGenerateContent
    reference/rest/v1/projects.locations.cachedContents
    reference/rest/v1/projects.locations.tuningJobs (GenerationConfig, ThinkingConfig)
    models/context-cache/context-cache-create, context-cache-use, context-cache-delete
    models/thinking
`?alt=sse` is not on those pages. It is the path Google's own client uses
(github.com/googleapis/python-genai, google/genai/models.py, checked 2026-11-08).
"""

from __future__ import annotations

import codecs
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

import httpx
from s2_config import (
    CACHE_CREATE_READ_TIMEOUT_S,
    CONNECT_TIMEOUT_S,
    INFERENCE_HOST,
    LOCATION,
    POOL_TIMEOUT_S,
    READ_TIMEOUT_S,
    WRITE_TIMEOUT_S,
)

_ENV_LINE: Final = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_BEARER: Final = re.compile(r"Bearer\s+[A-Za-z0-9._\-]+")
_PROJECT_NUMBER: Final = re.compile(r"projects/\d+")
#: Response headers that must never be stored.
_DROPPED_RESPONSE_HEADERS: Final = frozenset({"set-cookie", "authorization"})


class RegionViolation(RuntimeError):
    """A URL outside the asia-south1 hostname was about to be called."""


class ConfigError(RuntimeError):
    """A required setting is missing or wrong. The message never contains the value."""


def assert_india_host(url: str) -> None:
    """Refuse any URL whose host is not the asia-south1 regional endpoint."""
    host = urlsplit(url).hostname
    if host != INFERENCE_HOST:
        raise RegionViolation(f"refusing to call host {host!r}: only {INFERENCE_HOST} is allowed")


def model_url(project_id: str, model: str) -> str:
    """The streamGenerateContent URL for one model. Holds the project ID, so it is never persisted as is."""
    return (
        f"https://{INFERENCE_HOST}/v1/projects/{project_id}/locations/{LOCATION}"
        f"/publishers/google/models/{model}:streamGenerateContent?alt=sse"
    )


def generation_config_for(model: str, max_output_tokens: int) -> dict[str, Any]:
    """Generation settings for a live turn: plain text, minimum thinking, no sampling overrides.

    Gemini 3 models take `thinkingLevel`. Gemini 2.5 rejects that field ("Your requests will return an
    error if this parameter is present", thinking page), so the control model uses `thinkingBudget: 0`,
    its documented way to turn thinking off. `temperature` and friends are not set: 3.5 Flash-Lite
    ignores them and the 3.5 guides advise against them.
    """
    if model.startswith("gemini-2."):
        thinking: dict[str, Any] = {"thinkingBudget": 0}
    else:
        thinking = {"thinkingLevel": "MINIMAL"}
    return {"maxOutputTokens": max_output_tokens, "thinkingConfig": thinking}


def build_request_body(
    contents: list[dict[str, Any]],
    generation_config: Mapping[str, Any],
    *,
    system_text: str | None = None,
    cached_content: str | None = None,
) -> dict[str, Any]:
    """Build one request. An explicit cache already holds the system instruction, so it is not repeated."""
    if (system_text is None) == (cached_content is None):
        raise ValueError("exactly one of system_text or cached_content is required")
    body: dict[str, Any] = {"contents": contents, "generationConfig": dict(generation_config)}
    if cached_content is not None:
        body["cachedContent"] = cached_content
    else:
        body["systemInstruction"] = {"parts": [{"text": system_text}]}
    return body


# ------------------------------------------------------------------------------------------------
# Configuration and credentials
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class VertexConfig:
    """The settings needed to call Vertex. Treated as sensitive: never printed or written out."""

    project_id: str
    location: str
    credentials_path: Path


def parse_env_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines. Nothing here prints or raises with a value in it."""
    raw = path.read_bytes()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig")
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ENV_LINE.match(stripped)
        if match is None:
            continue
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def find_env_file(start: Path) -> Path:
    """The nearest `.env.local` above `start`, which also finds the main checkout from a nested worktree."""
    for folder in start.parents:
        candidate = folder / ".env.local"
        if candidate.is_file():
            return candidate
    raise ConfigError(f".env.local was not found above {start}. Pass --env-file.")


def load_vertex_config(env_file: Path) -> VertexConfig:
    """Load Vertex settings from `.env.local`, resolving a relative credentials path against its folder."""
    if not env_file.is_file():
        raise ConfigError(f"env file not found: {env_file}")
    values = parse_env_file(env_file)
    for key in (
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_VERTEX_PROJECT_ID",
        "GOOGLE_VERTEX_PRIMARY_LOCATION",
    ):
        if not values.get(key):
            raise ConfigError(f"{key} is missing from the env file")
    location = values["GOOGLE_VERTEX_PRIMARY_LOCATION"]
    if location != LOCATION:
        raise ConfigError(f"GOOGLE_VERTEX_PRIMARY_LOCATION must be {LOCATION}")
    credentials_path = Path(values["GOOGLE_APPLICATION_CREDENTIALS"])
    if not credentials_path.is_absolute():
        credentials_path = (env_file.parent / credentials_path).resolve()
    if not credentials_path.is_file():
        raise ConfigError("the file named by GOOGLE_APPLICATION_CREDENTIALS does not exist")
    return VertexConfig(
        project_id=values["GOOGLE_VERTEX_PROJECT_ID"], location=location, credentials_path=credentials_path
    )


class TokenSource(Protocol):
    """Anything that can supply a current OAuth access token."""

    def token(self) -> str: ...


class ServiceAccountTokens:
    """OAuth tokens for the founder's service account. Tokens stay in memory and are never logged.

    The token call goes to Google's global OAuth endpoint and carries no prompt or caller content.
    """

    SCOPES: Final = ("https://www.googleapis.com/auth/cloud-platform",)

    def __init__(self, credentials_path: Path) -> None:
        from google.oauth2 import service_account

        self._credentials: Any = service_account.Credentials.from_service_account_file(
            str(credentials_path), scopes=self.SCOPES
        )
        self.client_email: str = self._credentials.service_account_email

    def token(self) -> str:
        """A valid access token, refreshed when needed. Done before the latency clock starts."""
        if not self._credentials.valid:
            import google.auth.transport.requests

            self._credentials.refresh(google.auth.transport.requests.Request())
        return str(self._credentials.token)


class Redactor:
    """Removes the project ID, service-account email and bearer tokens from anything persisted."""

    def __init__(self, project_id: str, service_account_email: str | None = None) -> None:
        replacements = [(project_id, "<project-id>")]
        if service_account_email:
            replacements.append((service_account_email, "<service-account-email>"))
        # Longest first: the service-account email usually contains the project ID.
        self._replacements = sorted(replacements, key=lambda item: len(item[0]), reverse=True)

    def text(self, value: str) -> str:
        for secret, placeholder in self._replacements:
            value = value.replace(secret, placeholder)
        value = _BEARER.sub("Bearer <redacted>", value)
        return _PROJECT_NUMBER.sub("projects/<project-number>", value)

    def deep(self, value: Any) -> Any:
        """Recursively redact every string in a JSON-like structure."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.deep(item) for item in value]
        if isinstance(value, dict):
            return {self.text(str(key)): self.deep(item) for key, item in value.items()}
        return value


# ------------------------------------------------------------------------------------------------
# Streaming
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class TextChunk:
    """One piece of model text and when it arrived (seconds on the perf_counter clock)."""

    arrival: float
    text: str


@dataclass
class StreamCapture:
    """Everything observed for one streamed request."""

    status_code: int | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    error_text: str | None = None
    exception: str | None = None
    #: perf_counter times. `request_sent_at` is the zero point of every latency stage.
    started_at: float = 0.0
    request_sent_at: float = 0.0
    headers_received_at: float | None = None
    finished_at: float = 0.0
    chunks: list[TextChunk] = field(default_factory=list)
    raw_events: list[dict[str, Any]] = field(default_factory=list)
    usage_metadata: dict[str, Any] | None = None
    finish_reason: str | None = None
    model_version: str | None = None
    response_id: str | None = None
    prompt_feedback: dict[str, Any] | None = None
    trace_events: dict[str, float] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "".join(chunk.text for chunk in self.chunks)

    @property
    def new_connection_ms(self) -> float | None:
        """TCP plus TLS setup time if this request opened a connection, else None."""
        started = self.trace_events.get("connection.connect_tcp.started")
        finished = self.trace_events.get("connection.start_tls.complete")
        if started is None or finished is None:
            return None
        return round((finished - started) * 1000, 1)


def event_text(event: Mapping[str, Any]) -> str:
    """The speech text in one stream event. Thought parts, if any ever appear, are excluded."""
    candidates = event.get("candidates") or []
    if not candidates:
        return ""
    content = candidates[0].get("content") or {}
    pieces: list[str] = []
    for part in content.get("parts") or []:
        if isinstance(part, dict) and isinstance(part.get("text"), str) and not part.get("thought"):
            pieces.append(part["text"])
    return "".join(pieces)


def new_http_client() -> httpx.Client:
    """One keep-alive HTTP/1.1 connection, so concurrency is 1 and turns reuse the connection."""
    return httpx.Client(
        http2=False,
        timeout=httpx.Timeout(
            connect=CONNECT_TIMEOUT_S, read=READ_TIMEOUT_S, write=WRITE_TIMEOUT_S, pool=POOL_TIMEOUT_S
        ),
        limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
    )


def _auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}


def _request_sent_time(capture: StreamCapture) -> float:
    for key in ("http11.send_request_body.complete", "http2.send_request_body.complete"):
        if key in capture.trace_events:
            return capture.trace_events[key]
    return capture.started_at


def _apply_event(capture: StreamCapture, event: Mapping[str, Any], arrival: float) -> bool:
    """Record one parsed stream event. Returns False when the stream reported an error."""
    if "error" in event:
        capture.error_text = json.dumps(event["error"], ensure_ascii=False)
        return False
    piece = event_text(event)
    if piece:
        capture.chunks.append(TextChunk(arrival=arrival, text=piece))
    candidates = event.get("candidates") or []
    if candidates and candidates[0].get("finishReason"):
        capture.finish_reason = candidates[0]["finishReason"]
    if event.get("usageMetadata"):
        capture.usage_metadata = dict(event["usageMetadata"])
    if event.get("promptFeedback"):
        capture.prompt_feedback = dict(event["promptFeedback"])
    capture.model_version = event.get("modelVersion", capture.model_version)
    capture.response_id = event.get("responseId", capture.response_id)
    return True


def stream_generate(
    client: httpx.Client,
    url: str,
    access_token: str,
    body: Mapping[str, Any],
    *,
    keep_raw_events: bool = False,
) -> StreamCapture:
    """Send one streaming request and capture what happens. Never retries, never raises for HTTP errors.

    An SSE event may span several `data:` lines. It is dispatched as soon as the accumulated data parses,
    so the arrival time is when the event became complete. Data that still does not parse at the blank
    line ending the event is recorded as an exception.
    """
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
                    if keep_raw_events:
                        capture.raw_events.append(event)
                    if not _apply_event(capture, event, arrival):
                        return capture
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


# ------------------------------------------------------------------------------------------------
# Explicit context cache
# ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CacheCreated:
    """Result of a cache-create call."""

    status_code: int
    name: str | None
    token_count: int | None
    error_text: str | None
    elapsed_s: float


def _cached_contents_url(project_id: str) -> str:
    url = f"https://{INFERENCE_HOST}/v1/projects/{project_id}/locations/{LOCATION}/cachedContents"
    assert_india_host(url)
    return url


def create_cached_content(
    client: httpx.Client,
    access_token: str,
    project_id: str,
    model: str,
    system_text: str,
    ttl_seconds: int,
    display_name: str,
) -> CacheCreated:
    """Create an explicit cache in asia-south1 holding the system instruction.

    Raises httpx.TimeoutException after `CACHE_CREATE_READ_TIMEOUT_S`. A timeout does not prove the cache
    was not created, so `display_name` lets a leftover be found and removed.
    """
    body = {
        "model": f"projects/{project_id}/locations/{LOCATION}/publishers/google/models/{model}",
        "displayName": display_name,
        "systemInstruction": {"parts": [{"text": system_text}]},
        "ttl": f"{ttl_seconds}s",
    }
    timeout = httpx.Timeout(
        connect=CONNECT_TIMEOUT_S,
        read=CACHE_CREATE_READ_TIMEOUT_S,
        write=WRITE_TIMEOUT_S,
        pool=POOL_TIMEOUT_S,
    )
    started = perf_counter()
    response = client.post(
        _cached_contents_url(project_id), headers=_auth_headers(access_token), json=body, timeout=timeout
    )
    elapsed = round(perf_counter() - started, 2)
    if response.status_code != 200:
        return CacheCreated(response.status_code, None, None, response.text, elapsed)
    payload = response.json()
    usage = payload.get("usageMetadata") or {}
    return CacheCreated(
        response.status_code, payload.get("name"), usage.get("totalTokenCount"), None, elapsed
    )


def list_cached_contents(client: httpx.Client, access_token: str, project_id: str) -> list[dict[str, Any]]:
    """Every explicit cache in asia-south1. Only metadata comes back, never the cached text."""
    items: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        params: dict[str, str] = {"pageSize": "100"}
        if page_token:
            params["pageToken"] = page_token
        response = client.get(
            _cached_contents_url(project_id), headers=_auth_headers(access_token), params=params
        )
        response.raise_for_status()
        payload = response.json()
        items.extend(payload.get("cachedContents", []))
        page_token = payload.get("nextPageToken")
        if not page_token:
            return items


def delete_cached_content(client: httpx.Client, access_token: str, cache_name: str) -> int:
    """Delete an explicit cache by its full resource name. Returns the HTTP status code."""
    url = f"https://{INFERENCE_HOST}/v1/{cache_name}"
    assert_india_host(url)
    return client.delete(url, headers=_auth_headers(access_token)).status_code
