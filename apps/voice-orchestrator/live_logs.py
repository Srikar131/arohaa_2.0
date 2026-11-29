"""In-memory ring buffer capturing voice-worker logs for the Control Room Live Logs console."""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import threading
from collections import deque
from typing import Any

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_SECRET_RE = re.compile(r"((?:password|token|secret|api_key)=)([^\s&]+)", re.IGNORECASE)


def _redact(text: str) -> str:
    text = _BEARER_RE.sub(r"\1[redacted]", text)
    return _SECRET_RE.sub(r"\1[redacted]", text)


def _summarize_event(parsed: dict[str, Any]) -> str:
    event = str(parsed.get("event") or "event")
    parts: list[str] = [f"[{event}]"]
    if parsed.get("tenant"):
        parts.append(f"tenant={parsed['tenant']}")
    if parsed.get("room"):
        parts.append(f"room={parsed['room']}")
    if event == "cogs_summary":
        parts.append(f"total=₹{parsed.get('total_inr')} (₹{parsed.get('per_min_inr')}/min)")
    elif event == "turn":
        parts.append(f"turn={parsed.get('turn')} lang={parsed.get('language')}")
        if parsed.get("transcript"):
            parts.append(f"heard={str(parsed['transcript'])[:80]!r}")
    elif event == "heard":
        parts.append(f"text={str(parsed.get('text', ''))[:80]!r}")
    elif parsed.get("reason"):
        parts.append(f"reason={parsed['reason']}")
    elif parsed.get("error"):
        parts.append(f"error={parsed['error']}")
    return " ".join(parts)


class WorkerLogBuffer(logging.Handler):
    """Thread-safe log ring buffer that ignores probe/health chatter."""

    def __init__(self, max_entries: int = 500) -> None:
        super().__init__(level=logging.INFO)
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("aiohttp.access"):
            return
        try:
            raw = _redact(record.getMessage())
        except Exception:
            return
        if "/healthz" in raw or "/readyz" in raw or "/logs" in raw:
            return
        fields: dict[str, Any] | None = None
        message = raw
        if raw.startswith("{") and raw.endswith("}"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    fields = parsed
                    message = _summarize_event(parsed)
            except ValueError:
                fields = None
        with self._lock:
            self._seq += 1
            entry: dict[str, Any] = {
                "id": f"w-{self._seq}",
                "seq": self._seq,
                "ts": dt.datetime.fromtimestamp(record.created, tz=dt.UTC).isoformat(timespec="milliseconds"),
                "source": "voice-worker",
                "level": record.levelname,
                "logger": record.name,
                "message": message[:600],
            }
            if fields is not None:
                entry["fields"] = fields
            self._entries.append(entry)

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        with self._lock:
            items = list(self._entries)
        return items[-safe_limit:][::-1]


GLOBAL_WORKER_LOGS = WorkerLogBuffer()


def install_worker_log_handler() -> WorkerLogBuffer:
    root = logging.getLogger()
    if GLOBAL_WORKER_LOGS not in root.handlers:
        root.addHandler(GLOBAL_WORKER_LOGS)
    return GLOBAL_WORKER_LOGS
