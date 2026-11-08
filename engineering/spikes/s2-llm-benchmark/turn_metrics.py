"""Turns a captured stream into the latency stages the brief asks for (SC-001).

    T_llm_ttft      request sent to first text chunk
    T_header        request sent to first newline received
    T_first_clause  request sent to first clause boundary after the header

Every stage is the arrival time of the chunk that made it knowable, the same moment an orchestrator could
act on it. A boundary that needs the next character is therefore only counted when that character arrives.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from clause_boundary import find_first_clause_boundary
from header_check import HeaderCheck, HeaderValidator
from vertex_client import StreamCapture, TextChunk

_MS: Final = 1000.0


@dataclass(frozen=True)
class TurnMetrics:
    """Measured stages and header result for one turn. Times are milliseconds, or None if never reached."""

    ttft_ms: float | None
    header_ms: float | None
    first_clause_ms: float | None
    first_clause_kind: str | None
    header_line: str | None
    first_clause_text: str | None
    header: HeaderCheck | None


def analyze_chunks(
    chunks: list[TextChunk], request_sent_at: float, validator: HeaderValidator
) -> TurnMetrics:
    """Compute the stages from the ordered text chunks."""
    ttft_ms: float | None = None
    header_ms: float | None = None
    first_clause_ms: float | None = None
    first_clause_kind: str | None = None
    first_clause_text: str | None = None
    text = ""
    last_arrival: float | None = None

    for chunk in chunks:
        if not chunk.text:
            continue
        last_arrival = chunk.arrival
        elapsed = (chunk.arrival - request_sent_at) * _MS
        if ttft_ms is None:
            ttft_ms = elapsed
        text += chunk.text
        if header_ms is None and "\n" in text:
            header_ms = elapsed
        if header_ms is not None and first_clause_ms is None:
            speech = text.partition("\n")[2]
            boundary = find_first_clause_boundary(speech)
            if boundary is not None:
                first_clause_ms = elapsed
                first_clause_kind = boundary.kind
                first_clause_text = speech[: boundary.end].strip()

    header_line: str | None = None
    if header_ms is not None:
        header_line = text.partition("\n")[0].removesuffix("\r")
        if first_clause_ms is None and last_arrival is not None:
            speech = text.partition("\n")[2]
            boundary = find_first_clause_boundary(speech, final=True)
            if boundary is not None:
                first_clause_ms = (last_arrival - request_sent_at) * _MS
                first_clause_kind = boundary.kind
                first_clause_text = speech[: boundary.end].strip()

    return TurnMetrics(
        ttft_ms=_rounded(ttft_ms),
        header_ms=_rounded(header_ms),
        first_clause_ms=_rounded(first_clause_ms),
        first_clause_kind=first_clause_kind,
        header_line=header_line,
        first_clause_text=first_clause_text,
        header=validator.check(header_line) if header_line is not None else None,
    )


def analyze_capture(capture: StreamCapture, validator: HeaderValidator) -> TurnMetrics:
    """Compute the stages for one captured request."""
    return analyze_chunks(capture.chunks, capture.request_sent_at, validator)


def _rounded(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None
