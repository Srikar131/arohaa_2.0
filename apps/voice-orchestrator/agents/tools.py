"""Live-call safe tool declarations, deterministic session-state tools, and SSRF-guarded HTTP runner.

Tools never bypass the Zero-Guess Verifier for prices, hours or policies: built-in tools
record structured caller intent (lead details, booking requests, callbacks, opt-outs, human
transfer, WhatsApp requests), and external tenant MCP/HTTP tools validate HTTPS endpoints
against private/metadata ranges (SC-090) and return only schema-mapped fields.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urlsplit

import aiohttp

from arohha_contracts.providers import LlmFunctionCall, LlmToolDeclaration

_BLOCKED_HOSTNAMES: Final = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
        "169.254.169.254",
    }
)
_MAX_TOOL_TIMEOUT_MS: Final = 1500
_DEFAULT_FILLER_MS: Final = 450


def validate_external_tool_url(url: str) -> bool:
    """Enforce HTTPS and refuse private/loopback/link-local/metadata endpoints (SC-090)."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname:
        return False
    host = parts.hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." in host
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)


@dataclass
class ToolSessionState:
    """Mutable per-call structured side effects captured by live tools."""

    captured_slots: dict[str, str] = field(default_factory=dict)
    bookings: list[dict[str, str]] = field(default_factory=list)
    callback_at: str | None = None
    callback_reason: str | None = None
    transfer_requested: bool = False
    transfer_reason: str | None = None
    transfer_succeeded: bool | None = None
    do_not_call: bool = False
    dnc_reason: str | None = None
    whatsapp_requests: list[str] = field(default_factory=list)
    invocations: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ToolExecutionResult:
    tool_name: str
    ok: bool
    summary: str
    data: Mapping[str, Any] = field(default_factory=dict)


BUILTIN_TOOL_DECLARATIONS: Final[Mapping[str, LlmToolDeclaration]] = {
    "capture_lead_details": LlmToolDeclaration(
        name="capture_lead_details",
        description="Save the caller's name, interest, budget, location or timeline as they stated it.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "customer_name": {"type": "string"},
                "interest": {"type": "string"},
                "budget": {"type": "string"},
                "timeline": {"type": "string"},
                "location": {"type": "string"},
                "notes": {"type": "string"},
            },
        },
    ),
    "book_appointment": LlmToolDeclaration(
        name="book_appointment",
        description="Record an appointment, site visit, demo, or test-drive booking request.",
        parameters_json_schema={
            "type": "object",
            "required": ["service_or_item", "preferred_date", "preferred_time"],
            "properties": {
                "service_or_item": {"type": "string"},
                "preferred_date": {"type": "string"},
                "preferred_time": {"type": "string"},
                "customer_name": {"type": "string"},
                "notes": {"type": "string"},
            },
        },
    ),
    "schedule_callback": LlmToolDeclaration(
        name="schedule_callback",
        description="Schedule a callback when the caller asks to be called back at another time.",
        parameters_json_schema={
            "type": "object",
            "required": ["callback_iso"],
            "properties": {
                "callback_iso": {"type": "string"},
                "reason": {"type": "string"},
            },
        },
    ),
    "request_human_transfer": LlmToolDeclaration(
        name="request_human_transfer",
        description="Transfer a hot lead or an angry/complex caller to a live human specialist.",
        parameters_json_schema={
            "type": "object",
            "required": ["reason"],
            "properties": {"reason": {"type": "string"}},
        },
    ),
    "mark_do_not_call": LlmToolDeclaration(
        name="mark_do_not_call",
        description="Immediately opt the caller out when they ask not to be called again.",
        parameters_json_schema={
            "type": "object",
            "properties": {"reason": {"type": "string"}},
        },
    ),
    "send_whatsapp_info": LlmToolDeclaration(
        name="send_whatsapp_info",
        description="Queue a verified business summary, location pin, or brochure link via WhatsApp.",
        parameters_json_schema={
            "type": "object",
            "required": ["topic"],
            "properties": {"topic": {"type": "string"}},
        },
    ),
}


def _str_arg(args: Mapping[str, object], key: str) -> str:
    val = args.get(key)
    return " ".join(str(val).split())[:300] if val is not None else ""


class ToolExecutor:
    """Executes safe built-in and SSRF-validated external tools during a live call."""

    def __init__(
        self,
        *,
        on_transfer: Callable[[str], Awaitable[bool]] | None = None,
    ) -> None:
        self.state = ToolSessionState()
        self._on_transfer = on_transfer

    def declarations_for(self, enabled_tools: Sequence[str]) -> tuple[LlmToolDeclaration, ...]:
        return tuple(
            BUILTIN_TOOL_DECLARATIONS[name]
            for name in enabled_tools
            if name in BUILTIN_TOOL_DECLARATIONS
        )

    async def execute(self, call: LlmFunctionCall) -> ToolExecutionResult:
        name = call.name
        args = call.args
        started = time.perf_counter()

        if name == "capture_lead_details":
            updated: dict[str, str] = {}
            for key in ("customer_name", "interest", "budget", "timeline", "location", "notes"):
                val = _str_arg(args, key)
                if val:
                    self.state.captured_slots[key] = val
                    updated[key] = val
            res = ToolExecutionResult(name, True, "lead details saved", updated)
        elif name == "book_appointment":
            booking = {
                "service_or_item": _str_arg(args, "service_or_item"),
                "preferred_date": _str_arg(args, "preferred_date"),
                "preferred_time": _str_arg(args, "preferred_time"),
                "customer_name": _str_arg(args, "customer_name"),
                "notes": _str_arg(args, "notes"),
            }
            if booking["customer_name"]:
                self.state.captured_slots["customer_name"] = booking["customer_name"]
            self.state.bookings.append(booking)
            res = ToolExecutionResult(name, True, "booking request recorded", booking)
        elif name == "schedule_callback":
            when = _str_arg(args, "callback_iso")
            reason = _str_arg(args, "reason")
            self.state.callback_at = when or self.state.callback_at
            self.state.callback_reason = reason or self.state.callback_reason
            res = ToolExecutionResult(name, True, "callback scheduled", {"callback_at": when})
        elif name == "request_human_transfer":
            reason = _str_arg(args, "reason") or "caller requested human"
            self.state.transfer_requested = True
            self.state.transfer_reason = reason
            succeeded: bool | None = None
            if self._on_transfer is not None:
                succeeded = await self._on_transfer(reason)
            self.state.transfer_succeeded = succeeded
            res = ToolExecutionResult(
                name,
                succeeded is not False,
                "transfer initiated" if succeeded else "transfer requested",
                {"reason": reason, "bridged": succeeded},
            )
        elif name == "mark_do_not_call":
            reason = _str_arg(args, "reason") or "caller requested opt-out"
            self.state.do_not_call = True
            self.state.dnc_reason = reason
            res = ToolExecutionResult(name, True, "do-not-call recorded", {"do_not_call": True})
        elif name == "send_whatsapp_info":
            topic = _str_arg(args, "topic") or "business details"
            self.state.whatsapp_requests.append(topic)
            res = ToolExecutionResult(name, True, "WhatsApp info queued", {"topic": topic})
        else:
            res = ToolExecutionResult(name, False, f"unknown tool {name}", {})

        self.state.invocations.append(
            {
                "tool": name,
                "ok": res.ok,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "data": dict(res.data),
            }
        )
        return res


def _extract_json_path(payload: Any, path: str) -> Any:
    """Minimal safe dot-path extractor (e.g. ``$.data.slot`` or ``data.slot``)."""
    clean = path.strip()
    if clean.startswith("$."):
        clean = clean[2:]
    elif clean.startswith("$"):
        clean = clean[1:].lstrip(".")
    cur = payload
    for part in clean.split("."):
        if not part:
            continue
        if isinstance(cur, Mapping) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


async def execute_external_tool(
    *,
    tool_name: str,
    endpoint_url: str,
    hmac_secret: bytes,
    arguments: Mapping[str, Any],
    response_mapping: Mapping[str, Mapping[str, str]],
    timeout_ms: int = _MAX_TOOL_TIMEOUT_MS,
    filler_threshold_ms: int = _DEFAULT_FILLER_MS,
    on_slow_filler: Callable[[], Awaitable[None]] | None = None,
) -> ToolExecutionResult:
    """Invoke a tenant-registered HTTPS tool with SSRF check, HMAC signature, and acoustic filler."""
    if not validate_external_tool_url(endpoint_url):
        return ToolExecutionResult(tool_name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"})

    bounded_timeout = max(0.1, min(timeout_ms, _MAX_TOOL_TIMEOUT_MS) / 1000.0)
    body = json.dumps(dict(arguments), separators=(",", ":"), sort_keys=True).encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(hmac_secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-Arohha-Timestamp": ts,
        "X-Arohha-Signature": sig,
    }

    filler_task: asyncio.Task[None] | None = None
    if on_slow_filler is not None and filler_threshold_ms >= 0:

        async def _fire_filler() -> None:
            await asyncio.sleep(filler_threshold_ms / 1000.0)
            await on_slow_filler()

        filler_task = asyncio.create_task(_fire_filler())

    try:
        timeout = aiohttp.ClientTimeout(total=bounded_timeout)
        async with (
            aiohttp.ClientSession(timeout=timeout) as session,
            session.post(endpoint_url, data=body, headers=headers) as resp,
        ):
            if resp.status >= 400:
                return ToolExecutionResult(
                    tool_name, False, "HTTP_ERROR", {"outcome": "HTTP_ERROR", "http_status": resp.status}
                )
            raw = await resp.json()
    except TimeoutError:
        return ToolExecutionResult(tool_name, False, "TIMEOUT", {"outcome": "TIMEOUT"})
    except (aiohttp.ClientError, ValueError):
        return ToolExecutionResult(tool_name, False, "HTTP_ERROR", {"outcome": "HTTP_ERROR"})
    finally:
        if filler_task is not None:
            filler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await filler_task

    if not isinstance(raw, Mapping):
        return ToolExecutionResult(tool_name, False, "SCHEMA_INVALID", {"outcome": "SCHEMA_INVALID"})

    mapped: dict[str, Any] = {}
    for field_name, spec in response_mapping.items():
        path = spec.get("path", "")
        val = _extract_json_path(raw, path)
        if val is not None:
            mapped[field_name] = val
    return ToolExecutionResult(tool_name, True, "OK", mapped)
