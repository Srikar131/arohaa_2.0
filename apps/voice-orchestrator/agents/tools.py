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
import re
import socket
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final
from urllib.parse import urljoin, urlsplit

import aiohttp
from aiohttp import abc as aiohttp_abc

from arohha_contracts.providers import LlmFunctionCall, LlmToolDeclaration

_UNRESOLVED_PLACEHOLDER_RE = re.compile(r"\{[a-zA-Z0-9_]+\}")


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


class _PublicOnlyResolver(aiohttp_abc.AbstractResolver):
    """Reject DNS answers that resolve to non-public IP addresses before TCP connect."""

    def __init__(self) -> None:
        self._inner = aiohttp.DefaultResolver()

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: socket.AddressFamily = socket.AF_UNSPEC,
    ) -> list[aiohttp_abc.ResolveResult]:
        results = await self._inner.resolve(host, port=port, family=family)
        for entry in results:
            if not _is_public_ip(str(entry["host"])):
                raise OSError(f"blocked non-public DNS resolution for {host!r}")
        return results

    async def close(self) -> None:
        await self._inner.close()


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


@dataclass(frozen=True, slots=True)
class LiveToolParameter:
    name: str
    param_type: str = "string"
    description: str = ""
    required: bool = False


@dataclass(frozen=True, slots=True)
class LiveToolSpec:
    """Tenant-configured HTTPS REST tool callable during a live call."""

    name: str
    description: str
    endpoint_url: str
    method: str = "POST"
    auth_token: str | None = None
    hmac_secret: str | None = None
    parameters: tuple[LiveToolParameter, ...] = ()
    response_template_en: str | None = None
    response_template_te: str | None = None
    response_template_hi: str | None = None
    timeout_ms: int = 3500

    def declaration(self) -> LlmToolDeclaration:
        props: dict[str, dict[str, str]] = {}
        req: list[str] = []
        for param in self.parameters:
            props[param.name] = {
                "type": param.param_type,
                "description": param.description or param.name,
            }
            if param.required:
                req.append(param.name)
        schema: dict[str, Any] = {"type": "object", "properties": props}
        if req:
            schema["required"] = req
        return LlmToolDeclaration(
            name=self.name,
            description=self.description,
            parameters_json_schema=schema,
        )


def parse_live_tools(raw_trigger_config: Any) -> tuple[LiveToolSpec, ...]:
    """Parse ``trigger_config.live_tools`` safely, keeping only valid SSRF-safe HTTPS tools."""
    cfg = raw_trigger_config
    if isinstance(cfg, str):
        try:
            cfg = json.loads(cfg)
        except ValueError:
            return ()
    if not isinstance(cfg, Mapping):
        return ()
    raw_list = cfg.get("live_tools")
    if not isinstance(raw_list, Sequence) or isinstance(raw_list, (str, bytes)):
        return ()
    specs: list[LiveToolSpec] = []
    seen: set[str] = set()
    for item in raw_list:
        if not isinstance(item, Mapping):
            continue
        raw_name = re.sub(r"[^a-z0-9_]+", "_", str(item.get("name") or "").strip().lower()).strip("_")[:48]
        if (
            len(raw_name) < 2
            or not raw_name[0].isalpha()
            or raw_name in BUILTIN_TOOL_DECLARATIONS
            or raw_name in seen
        ):
            continue
        url = str(item.get("endpoint_url") or "").strip()
        if not validate_external_tool_url(url):
            continue
        method = str(item.get("method") or "POST").strip().upper()
        if method not in ("POST", "GET"):
            method = "POST"
        params_out: list[LiveToolParameter] = []
        raw_params = item.get("parameters")
        if isinstance(raw_params, Sequence) and not isinstance(raw_params, (str, bytes)):
            for p in raw_params[:8]:
                if isinstance(p, str) and p.strip():
                    pname = re.sub(r"[^a-z0-9_]+", "_", p.strip().lower()).strip("_")[:40]
                    if pname:
                        params_out.append(LiveToolParameter(name=pname))
                elif isinstance(p, Mapping) and str(p.get("name") or "").strip():
                    pname = re.sub(r"[^a-z0-9_]+", "_", str(p["name"]).strip().lower()).strip("_")[:40]
                    if pname:
                        params_out.append(
                            LiveToolParameter(
                                name=pname,
                                description=str(p.get("description") or "").strip()[:160],
                                required=bool(p.get("required", False)),
                            )
                        )
        auth_tok = str(item.get("auth_token") or "").strip() or None
        hmac_sec = str(item.get("hmac_secret") or "").strip() or None
        raw_timeout = item.get("timeout_ms", 3500)
        try:
            parsed_timeout = (
                int(raw_timeout) if raw_timeout is not None and not isinstance(raw_timeout, bool) else 3500
            )
        except (ValueError, TypeError):
            parsed_timeout = 3500
        if parsed_timeout <= 0:
            parsed_timeout = 3500
        specs.append(
            LiveToolSpec(
                name=raw_name,
                description=str(item.get("description") or f"Fetch live data via {raw_name}").strip()[:240],
                endpoint_url=url,
                method=method,
                auth_token=auth_tok,
                hmac_secret=hmac_sec,
                parameters=tuple(params_out),
                response_template_en=str(item.get("response_template_en") or "").strip() or None,
                response_template_te=str(item.get("response_template_te") or "").strip() or None,
                response_template_hi=str(item.get("response_template_hi") or "").strip() or None,
                timeout_ms=max(500, min(4000, parsed_timeout)),
            )
        )
        seen.add(raw_name)
    return tuple(specs)


def _ensure_terminal_punct(text: str, language: str) -> str:
    stripped = text.strip()
    if not stripped:
        return ""
    if stripped.endswith((".", "?", "!", "।")):
        return stripped
    return f"{stripped}{'।' if language == 'hi-IN' else '.'}"


def format_live_tool_speech(
    tool_name: str, data: Mapping[str, Any], spec: LiveToolSpec, language: str
) -> str:
    """Turn a live HTTP JSON payload into a clean spoken sentence in ``language``."""
    lang_key = {"te-IN": "spoken_te", "hi-IN": "spoken_hi", "en-IN": "spoken_en"}.get(language, "spoken_en")
    for candidate in (data.get(lang_key), data.get("spoken"), data.get("voice_reply"), data.get("message")):
        if isinstance(candidate, str) and candidate.strip():
            return _ensure_terminal_punct(" ".join(candidate.split())[:260], language)

    tmpl = (
        spec.response_template_te
        if language == "te-IN"
        else spec.response_template_hi
        if language == "hi-IN"
        else spec.response_template_en
    ) or spec.response_template_en
    if tmpl:
        rendered = tmpl
        for k, v in data.items():
            if isinstance(v, (str, int, float, bool)):
                rendered = rendered.replace("{" + str(k) + "}", str(v))
        if not _UNRESOLVED_PLACEHOLDER_RE.search(rendered):
            return _ensure_terminal_punct(" ".join(rendered.split())[:260], language)

    scalars = [
        (k.replace("_", " "), str(v).strip())
        for k, v in data.items()
        if not k.startswith("_") and isinstance(v, (str, int, float, bool)) and str(v).strip()
    ][:4]
    if not scalars:
        if language == "te-IN":
            return f"{tool_name.replace('_', ' ')} live details check చేశాను అండి."
        if language == "hi-IN":
            return f"{tool_name.replace('_', ' ')} की live जानकारी मिल गई है।"
        return f"I fetched the live {tool_name.replace('_', ' ')} details for you."
    summary = ", ".join(f"{k} is {v}" if language == "en-IN" else f"{k} {v}" for k, v in scalars)
    if language == "te-IN":
        return f"Live details ఇవి అండి: {summary}."
    if language == "hi-IN":
        return f"Live जानकारी यह है: {summary}।"
    return f"Here are the live details: {summary}."


class ToolExecutor:
    """Executes safe built-in and SSRF-validated external tools during a live call."""

    def __init__(
        self,
        *,
        on_transfer: Callable[[str], Awaitable[bool]] | None = None,
        live_tools: Sequence[LiveToolSpec] = (),
        caller_e164: str | None = None,
    ) -> None:
        self.state = ToolSessionState()
        self._on_transfer = on_transfer
        self._live_tools = {t.name: t for t in live_tools}
        self._caller_e164 = caller_e164

    def declarations_for(self, enabled_tools: Sequence[str]) -> tuple[LlmToolDeclaration, ...]:
        builtins = tuple(
            BUILTIN_TOOL_DECLARATIONS[name] for name in enabled_tools if name in BUILTIN_TOOL_DECLARATIONS
        )
        lives = tuple(spec.declaration() for spec in self._live_tools.values())
        return (*builtins, *lives)

    async def _run_live_tool(self, spec: LiveToolSpec, args: Mapping[str, object]) -> ToolExecutionResult:
        if not validate_external_tool_url(spec.endpoint_url):
            return ToolExecutionResult(spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"})
        payload: dict[str, Any] = {str(k): v for k, v in args.items() if v is not None}
        if self._caller_e164 and "caller_phone" not in payload:
            payload["caller_phone"] = self._caller_e164
        headers: dict[str, str] = {"Accept": "application/json"}
        if spec.auth_token:
            headers["Authorization"] = f"Bearer {spec.auth_token}"
        body_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        if spec.hmac_secret:
            ts = str(int(time.time()))
            sig = hmac.new(
                spec.hmac_secret.encode("utf-8"), ts.encode("utf-8") + b"." + body_bytes, hashlib.sha256
            ).hexdigest()
            headers["X-Arohha-Timestamp"] = ts
            headers["X-Arohha-Signature"] = sig
        timeout = aiohttp.ClientTimeout(total=min(spec.timeout_ms, 4000) / 1000.0)
        connector = aiohttp.TCPConnector(resolver=_PublicOnlyResolver())
        current_url = spec.endpoint_url
        initial_parts = urlsplit(current_url)
        initial_origin = (
            initial_parts.scheme.lower(),
            (initial_parts.hostname or "").lower(),
            initial_parts.port or 443,
        )
        has_creds = bool(spec.auth_token or spec.hmac_secret)
        try:
            async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                raw: Any = None
                for _ in range(3):
                    if not validate_external_tool_url(current_url):
                        return ToolExecutionResult(
                            spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"}
                        )
                    if spec.method == "GET":
                        q_params = (
                            {k: str(v) for k, v in payload.items()}
                            if current_url == spec.endpoint_url
                            else {}
                        )
                        req_ctx = session.get(
                            current_url, params=q_params, headers=headers, allow_redirects=False
                        )
                    else:
                        req_headers = {**headers, "Content-Type": "application/json"}
                        req_ctx = session.post(
                            current_url, data=body_bytes, headers=req_headers, allow_redirects=False
                        )
                    async with req_ctx as resp:
                        if resp.status in (301, 302, 303, 307, 308):
                            location = resp.headers.get("Location")
                            if not location:
                                return ToolExecutionResult(
                                    spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"}
                                )
                            next_url = urljoin(current_url, location)
                            next_parts = urlsplit(next_url)
                            is_safe_next = (
                                next_parts.scheme.lower() == "https" and validate_external_tool_url(next_url)
                            )
                            if not is_safe_next:
                                return ToolExecutionResult(
                                    spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"}
                                )
                            next_origin = (
                                next_parts.scheme.lower(),
                                (next_parts.hostname or "").lower(),
                                next_parts.port or 443,
                            )
                            if has_creds and next_origin != initial_origin:
                                return ToolExecutionResult(
                                    spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"}
                                )
                            current_url = next_url
                            continue
                        if resp.status >= 400:
                            return ToolExecutionResult(
                                spec.name, False, "HTTP_ERROR", {"status": resp.status}
                            )
                        raw = await resp.json()
                        break
                else:
                    return ToolExecutionResult(spec.name, False, "BLOCKED_URL", {"outcome": "BLOCKED_URL"})
        except TimeoutError:
            return ToolExecutionResult(spec.name, False, "TIMEOUT", {"outcome": "TIMEOUT"})
        except (aiohttp.ClientError, OSError, ValueError):
            return ToolExecutionResult(spec.name, False, "HTTP_ERROR", {"outcome": "HTTP_ERROR"})

        normalized: Mapping[str, Any]
        if isinstance(raw, Mapping):
            normalized = raw
        elif isinstance(raw, list):
            normalized = {"count": len(raw), "items": raw}
        else:
            normalized = {"result": str(raw)}
        spoken_by_lang = {
            lang: format_live_tool_speech(spec.name, normalized, spec, lang)
            for lang in ("en-IN", "te-IN", "hi-IN")
        }
        return ToolExecutionResult(
            spec.name,
            True,
            spoken_by_lang["en-IN"],
            {**dict(normalized), "_spoken_by_lang": spoken_by_lang},
        )

    async def execute(self, call: LlmFunctionCall) -> ToolExecutionResult:
        name = call.name
        args = call.args
        started = time.perf_counter()

        if name in self._live_tools:
            res = await self._run_live_tool(self._live_tools[name], args)
        elif name == "capture_lead_details":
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
