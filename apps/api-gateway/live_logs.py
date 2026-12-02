"""In-memory ring buffer capturing HTTP clicks and API gateway logs for Control Room Live Logs."""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
from collections import deque
from typing import Any

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_SECRET_RE = re.compile(r"((?:password|token|secret|api_key)=)([^\s&]+)", re.IGNORECASE)
_SKIP_PATHS = frozenset({"/healthz", "/readyz", "/admin/v1/logs"})


def _redact(text: str) -> str:
    text = _BEARER_RE.sub(r"\1[redacted]", text)
    return _SECRET_RE.sub(r"\1[redacted]", text)


class GatewayLogBuffer(logging.Handler):
    """Thread-safe log ring buffer recording HTTP requests and gateway logger messages."""

    def __init__(self, max_entries: int = 500) -> None:
        super().__init__(level=logging.INFO)
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self._seq = 0

    def _append(
        self,
        *,
        level: str,
        logger_name: str,
        message: str,
        fields: dict[str, Any] | None = None,
        ts: str | None = None,
    ) -> None:
        with self._lock:
            self._seq += 1
            entry: dict[str, Any] = {
                "id": f"g-{self._seq}",
                "seq": self._seq,
                "ts": ts or dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds"),
                "source": "api-gateway",
                "level": level,
                "logger": logger_name,
                "message": message[:600],
            }
            if fields:
                entry["fields"] = fields
            self._entries.append(entry)

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("uvicorn.access"):
            return
        try:
            raw = _redact(record.getMessage())
        except Exception:
            return
        if any(skip in raw for skip in _SKIP_PATHS):
            return
        ts = dt.datetime.fromtimestamp(record.created, tz=dt.UTC).isoformat(timespec="milliseconds")
        self._append(level=record.levelname, logger_name=record.name, message=raw, ts=ts)

    def record_http(
        self,
        method: str,
        path: str,
        status_code: int,
        duration_ms: int,
        query: str = "",
    ) -> None:
        if path in _SKIP_PATHS:
            return
        level = "ERROR" if status_code >= 500 else ("WARNING" if status_code >= 400 else "INFO")
        clean_query = _redact(query) if query else ""
        target = f"{path}?{clean_query}" if clean_query else path
        self._append(
            level=level,
            logger_name="http",
            message=f"{method} {target} -> {status_code} ({duration_ms} ms)",
            fields={
                "method": method,
                "path": path,
                "status": status_code,
                "duration_ms": duration_ms,
            },
        )

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        safe_limit = max(1, min(limit, 500))
        with self._lock:
            items = list(self._entries)
        return items[-safe_limit:][::-1]


GLOBAL_GATEWAY_LOGS = GatewayLogBuffer()


def install_gateway_log_handler() -> GatewayLogBuffer:
    root = logging.getLogger()
    if GLOBAL_GATEWAY_LOGS not in root.handlers:
        root.addHandler(GLOBAL_GATEWAY_LOGS)
    return GLOBAL_GATEWAY_LOGS
