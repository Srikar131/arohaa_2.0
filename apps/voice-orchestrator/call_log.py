"""Writes one call's row in ``call_sessions``: what was said, how long each turn took, and where
the recording is. The Control Room reads these rows.

The row is written as the application role inside the tenant's row-level-security scope. Nothing
here is on the audio path: a turn is saved after it has been spoken, and a failed write is logged
and never ends the call.

The transcript column holds a list of entries in the order they happened:

* ``{"speaker": "system", "kind": "ENGINE", "engine": {...}}`` the models and voices of the call
* ``{"speaker": "caller" | "agent", "text": ..., "language": ..., "at_ms": ..., "turn": n}``
* ``{"speaker": "system", "kind": "TURN", "turn": n, "ms": {...}, "reasons": [...], ...}``

``at_ms`` is the position in the recording. Long digit runs in the caller's words are masked
before they are stored, since a caller may read out a phone or card number.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

import asyncpg

logger = logging.getLogger("call-log")

VOICE_MODEL_ID: Final = "sarvam-bulbul-v4-flash"
_DIGIT_RUN: Final = re.compile(r"\d(?:[\s-]?\d){7,}")


def mask_numbers(text: str) -> str:
    """Replace any run of eight or more digits, the length of a phone or card number."""
    return _DIGIT_RUN.sub("[number]", text)


def percentile(values: list[int], fraction: float) -> int | None:
    """The nearest-rank percentile, or None when there is nothing to measure."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * fraction // 1))
    return ordered[int(rank) - 1]


async def ensure_voice_model(platform_database_url: str) -> None:
    """The registry row every call row points at. Only the platform role may write it."""
    connection = await asyncpg.connect(platform_database_url, timeout=10)
    try:
        await connection.execute(
            """
            INSERT INTO voice_model_registry
                (model_id, display_name, base_provider, supported_languages, sample_utterance)
            VALUES ($1, 'Sarvam Bulbul v4 Flash', 'SARVAM_BULBUL_API',
                    ARRAY['te-IN', 'hi-IN', 'en-IN'], 'నమస్కారం, మీకు ఏ సహాయం కావాలి?')
            ON CONFLICT (model_id) DO NOTHING
            """,
            VOICE_MODEL_ID,
        )
    finally:
        await connection.close()


class CallLog:
    """One call's row. Every method swallows database errors after logging them."""

    def __init__(
        self,
        database_url: str,
        tenant_id: uuid.UUID,
        fact_graph_id: uuid.UUID,
        recordings_dir: Path | None,
        caller_e164: str | None = None,
        agent_id: uuid.UUID | None = None,
    ) -> None:
        self.call_id = uuid.uuid4()
        self._database_url = database_url
        self._tenant_id = tenant_id
        self._fact_graph_id = fact_graph_id
        self._recordings_dir = recordings_dir
        self._caller_e164 = caller_e164
        self._agent_id = agent_id
        self._connection: asyncpg.Connection | None = None
        self._lock = asyncio.Lock()
        self._entries: list[dict[str, Any]] = []
        self._languages: list[str] = []
        self._first_audio_ms: list[int] = []
        self._intercepts = 0
        self._barge_ins = 0
        self._escalated = False
        self._open = False

    @property
    def tenant_id(self) -> uuid.UUID:
        return self._tenant_id

    @property
    def caller_e164(self) -> str | None:
        return self._caller_e164

    @property
    def is_open(self) -> bool:
        """The call row exists, so rows that point at it can be written."""
        return self._open

    @property
    def entries(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._entries)

    @property
    def languages(self) -> tuple[str, ...]:
        return tuple(self._languages)

    @property
    def recording_path(self) -> Path | None:
        if self._recordings_dir is None:
            return None
        return self._recordings_dir / str(self._tenant_id) / f"{self.call_id}.wav"

    async def _run(self, query: str, *arguments: Any) -> bool:
        async with self._lock:
            try:
                if self._connection is None or self._connection.is_closed():
                    self._connection = await asyncpg.connect(self._database_url, timeout=10)
                async with self._connection.transaction():
                    await self._connection.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", str(self._tenant_id)
                    )
                    await self._connection.execute(query, *arguments)
                return True
            except (asyncpg.PostgresError, OSError, TimeoutError):
                logger.exception("the call row %s could not be written", self.call_id)
                return False

    async def open(
        self,
        direction: str,
        route: str,
        line: str,
        engine: Mapping[str, Any],
        a2p_declaration_ref: str | None = None,
    ) -> None:
        self._entries.append({"speaker": "system", "kind": "ENGINE", "at_ms": 0, "engine": dict(engine)})
        self._open = await self._run(
            """
            INSERT INTO call_sessions (call_id, tenant_id, fact_graph_id, voice_model_id, direction,
                                       did_or_trunk_e164, trai_series_route, call_status,
                                       transcript_redacted, caller_e164, a2p_declaration_ref, agent_id)
            VALUES ($1, $2, $3, $4, $5, $6, $7, 'IN_PROGRESS', $8::jsonb, $9, $10, $11)
            """,
            self.call_id,
            self._tenant_id,
            self._fact_graph_id,
            VOICE_MODEL_ID,
            direction,
            line,
            route,
            json.dumps(self._entries, ensure_ascii=False),
            self._caller_e164,
            a2p_declaration_ref,
            self._agent_id,
        )

    def said(self, speaker: str, text: str, at_ms: int, **fields: Any) -> None:
        """Add a spoken line. It reaches the database with the next ``save``."""
        if speaker == "caller":
            text = mask_numbers(text)
        self._entries.append({"speaker": speaker, "text": text, "at_ms": at_ms, **fields})
        language = fields.get("language")
        if speaker == "caller" and isinstance(language, str) and language not in self._languages:
            self._languages.append(language)

    def turn(self, number: int, at_ms: int, first_audio_ms: int | None, **fields: Any) -> None:
        """Add the summary of a finished turn: its timings and what the verifier stopped."""
        self._entries.append({"speaker": "system", "kind": "TURN", "turn": number, "at_ms": at_ms, **fields})
        if first_audio_ms is not None:
            self._first_audio_ms.append(first_audio_ms)
        if fields.get("escalated"):
            self._escalated = True
            self._intercepts += 1

    async def needs_you(self, question: str, language: str, reasons: list[str]) -> None:
        """A question the agent could not answer: one row for the owner to follow up (FR-03).

        The caller heard the safe script and was promised a call back, so the question must
        not be lost. No summary is invented: the question itself is kept, with long digit runs
        masked. The caller's number is kept when the call came from a phone.
        """
        if not self._open:
            return
        asked = mask_numbers(question)
        model_failed = any(reason in ("LLM_FAILED", "EMPTY_ANSWER") for reason in reasons)
        await self._run(
            """
            INSERT INTO needs_you_escalations (tenant_id, call_id, caller_language,
                                               unverified_question_transcript,
                                               unverified_question_summary, intent_category,
                                               caller_phone)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            """,
            self._tenant_id,
            self.call_id,
            language,
            asked,
            asked if len(asked) <= 200 else asked[:197] + "...",
            "MODEL_DID_NOT_ANSWER" if model_failed else "UNVERIFIED_QUESTION",
            self._caller_e164,
        )

    async def alert(self, category: str, text: str, language: str) -> None:
        """Tell the owner something about this call that needs them, in the Needs you list."""
        if not self._open:
            return
        await self._run(
            """
            INSERT INTO needs_you_escalations (tenant_id, call_id, caller_language,
                                               unverified_question_transcript,
                                               unverified_question_summary, intent_category,
                                               caller_phone)
            VALUES ($1, $2, $3, $4, $4, $5, $6)
            """,
            self._tenant_id,
            self.call_id,
            language,
            text,
            category,
            self._caller_e164,
        )

    def note(self, kind: str, at_ms: int, **fields: Any) -> None:
        """Add a system line to the transcript. It reaches the database with the next save."""
        self._entries.append({"speaker": "system", "kind": kind, "at_ms": at_ms, **fields})

    def interrupted(self, number: int, at_ms: int) -> None:
        """The caller spoke over the agent in this turn and the agent stopped."""
        self._entries.append({"speaker": "system", "kind": "INTERRUPTED", "turn": number, "at_ms": at_ms})
        self._barge_ins += 1

    async def save(self, seconds: float) -> None:
        if not self._open:
            return
        await self._run(
            """
            UPDATE call_sessions
            SET transcript_redacted = $2::jsonb, detected_languages = $3, zero_guess_intercepts = $4,
                p50_turn_latency_ms = $5, p95_turn_latency_ms = $6, duration_seconds = $7,
                barge_in_count = $8
            WHERE call_id = $1
            """,
            self.call_id,
            json.dumps(self._entries, ensure_ascii=False),
            self._languages,
            self._intercepts,
            percentile(self._first_audio_ms, 0.5),
            percentile(self._first_audio_ms, 0.95),
            round(seconds),
            self._barge_ins,
        )

    async def close(
        self,
        seconds: float,
        failed: bool,
        reason: str,
        recorded: bool,
        status: str | None = None,
        keep_status: bool = False,
    ) -> None:
        """Finish the row. ``status`` names the outcome when the call's own turns do not decide it.

        ``keep_status`` leaves the status column alone: a call refused for want of balance gets
        its status from the billing side, the only role allowed to record a call as never taken.
        """
        if self._open:
            if keep_status:
                status = None
            elif status is None:
                status = (
                    "FAILED" if failed else "ESCALATED_NEEDS_YOU" if self._escalated else "COMPLETED_RESOLVED"
                )
            self._entries.append(
                {"speaker": "system", "kind": "ENDED", "at_ms": round(seconds * 1000), "reason": reason}
            )
            path = self.recording_path
            await self._run(
                """
                UPDATE call_sessions
                SET transcript_redacted = $2::jsonb, detected_languages = $3, zero_guess_intercepts = $4,
                    p50_turn_latency_ms = $5, p95_turn_latency_ms = $6, duration_seconds = $7,
                    call_status = COALESCE($8, call_status), recording_s3_uri = $9, barge_in_count = $10,
                    ended_at = NOW()
                WHERE call_id = $1
                """,
                self.call_id,
                json.dumps(self._entries, ensure_ascii=False),
                self._languages,
                self._intercepts,
                percentile(self._first_audio_ms, 0.5),
                percentile(self._first_audio_ms, 0.95),
                round(seconds),
                status,
                path.as_uri() if recorded and path is not None else None,
                self._barge_ins,
            )
        async with self._lock:
            if self._connection is not None and not self._connection.is_closed():
                await self._connection.close()
            self._connection = None
