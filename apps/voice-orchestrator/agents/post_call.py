"""Post-call structured intelligence, ROI attribution, shared memory update, and outbox events.

Runs deterministically after a call closes so every call produces structured proof-of-ROI
fields (``call_sessions.structured_extraction``), updates shared caller memory, and emits
durable ``outbox_events`` for CRM writeback and WhatsApp cards without blocking the audio path.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

import asyncpg

from agents.memory import CallerMemory, CustomerMemoryStore
from agents.tools import ToolSessionState

logger = logging.getLogger("post-call")

CallOutcome = Literal[
    "QUALIFIED_HOT",
    "QUALIFIED_WARM",
    "APPOINTMENT_BOOKED",
    "CALLBACK_SCHEDULED",
    "RESOLVED_ENQUIRY",
    "NOT_INTERESTED",
    "DO_NOT_CALL",
    "VOICEMAIL_OR_NO_ANSWER",
    "NEEDS_HUMAN_FOLLOWUP",
]

_OBJECTION_PATTERNS: Final[Mapping[str, re.Pattern[str]]] = {
    "PRICE": re.compile(
        r"\b(expensive|costly|high|discount|budget|cheap|less|kam|zyada|mahanga|ekkuva|thakkuva)\b"
        r"|(?:ఎక్కువ|తక్కువ|డిస్కౌంట్|ధర ఎక్కువ|महंगा|सस्ता|कम करो|डिस्काउंट)",
        re.IGNORECASE,
    ),
    "TIMING": re.compile(
        r"\b(busy|later|call back|tomorrow|next week|baad mein|tarvata|repu)\b"
        r"|(?:తర్వాత|రేపు|బిజీ|बाद में|कल|व्यस्त)",
        re.IGNORECASE,
    ),
    "COMPETITOR": re.compile(
        r"\b(already using|another vendor|competitor|other company)\b"
        r"|(?:వేరే|दूसरी कंपनी|पहले से)",
        re.IGNORECASE,
    ),
    "NEED_APPROVAL": re.compile(
        r"\b(ask my|check with|partner|husband|wife|family|manager|boss|sir)\b"
        r"|(?:అడగాలి|ఇంట్లో|पूछ के|मैनेजर|घर पर)",
        re.IGNORECASE,
    ),
    "LOCATION": re.compile(
        r"\b(far|distance|location|branch|door|duram)\b"
        r"|(?:దూరం|दूर है)",
        re.IGNORECASE,
    ),
}

_NOT_INTERESTED_RE: Final = re.compile(
    r"\b(not interested|no need|don't want|dont want|stop calling|wrong number|nakko|vaddu|chahiye nahi)\b"
    r"|(?:వద్దు|అవసరం లేదు|ఇంట్రెస్ట్ లేదు|नहीं चाहिए|दिलचस्पी नहीं|कॉल मत)",
    re.IGNORECASE,
)

_FRUSTRATED_RE: Final = re.compile(
    r"\b(useless|stupid|annoying|irritating|waste of time|human|manager|not answering)\b"
    r"|(?:చిరాకు|సరిగా చెప్పట్లేదు|परेशान|बेकार)",
    re.IGNORECASE,
)

_INTEREST_RE: Final = re.compile(
    r"\b(interested|book|visit|demo|join|buy|confirm|send details|whatsapp|appointment)\b"
    r"|(?:బుక్|కావాలి|వస్తాను|बुक|चाहिए|बताइए|भेज दीजिए)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PostCallExtraction:
    outcome: CallOutcome
    qualification_score: int
    captured_slots: Mapping[str, str]
    bookings: tuple[Mapping[str, str], ...]
    objections: tuple[str, ...]
    sentiment: Literal["POSITIVE", "NEUTRAL", "FRUSTRATED"]
    summary_en: str
    next_action: str
    do_not_call: bool
    callback_at: str | None
    whatsapp_requests: tuple[str, ...] = field(default=())

    def as_json(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "qualification_score": self.qualification_score,
            "captured_slots": dict(self.captured_slots),
            "bookings": [dict(b) for b in self.bookings],
            "objections": list(self.objections),
            "sentiment": self.sentiment,
            "summary_en": self.summary_en,
            "next_action": self.next_action,
            "do_not_call": self.do_not_call,
            "callback_at": self.callback_at,
            "whatsapp_requests": list(self.whatsapp_requests),
        }


def extract_post_call_intelligence(
    transcript_entries: Sequence[Mapping[str, Any]],
    tool_state: ToolSessionState | None = None,
    *,
    call_status: str = "COMPLETED_RESOLVED",
    direction: str = "INBOUND",
    detected_languages: Sequence[str] = (),
    duration_seconds: int = 0,
) -> PostCallExtraction:
    """Produce deterministic, evidence-grounded post-call ROI & qualification intelligence."""
    state = tool_state or ToolSessionState()
    caller_lines = [
        str(entry.get("text", "")).strip()
        for entry in transcript_entries
        if entry.get("speaker") == "caller" and isinstance(entry.get("text"), str)
    ]
    caller_text = " ".join(caller_lines)

    objections = tuple(
        tag for tag, pattern in _OBJECTION_PATTERNS.items() if caller_text and pattern.search(caller_text)
    )
    frustrated = bool(caller_text and _FRUSTRATED_RE.search(caller_text))
    not_interested = bool(caller_text and _NOT_INTERESTED_RE.search(caller_text))
    expressed_interest = bool(caller_text and _INTEREST_RE.search(caller_text))
    has_escalations = any(
        entry.get("kind") == "TURN" and entry.get("escalated") for entry in transcript_entries
    )

    # Determine outcome in priority order
    if call_status in ("NO_ANSWER", "REJECTED_INSUFFICIENT_FUNDS", "FAILED") and not caller_lines:
        outcome: CallOutcome = "VOICEMAIL_OR_NO_ANSWER"
    elif state.do_not_call:
        outcome = "DO_NOT_CALL"
    elif state.bookings:
        outcome = "APPOINTMENT_BOOKED"
    elif state.transfer_requested or has_escalations or call_status == "ESCALATED_NEEDS_YOU":
        outcome = "NEEDS_HUMAN_FOLLOWUP"
    elif state.callback_at:
        outcome = "CALLBACK_SCHEDULED"
    elif not_interested:
        outcome = "NOT_INTERESTED"
    elif len(state.captured_slots) >= 2 or (expressed_interest and state.captured_slots):
        outcome = "QUALIFIED_HOT"
    elif expressed_interest or len(caller_lines) >= 2:
        outcome = "QUALIFIED_WARM" if direction == "OUTBOUND" else "RESOLVED_ENQUIRY"
    else:
        outcome = "RESOLVED_ENQUIRY"

    # Qualification score 0..100
    score = 20
    if outcome == "APPOINTMENT_BOOKED":
        score = 95
    elif outcome == "QUALIFIED_HOT":
        score = 85
    elif outcome == "NEEDS_HUMAN_FOLLOWUP":
        score = 70 if state.transfer_requested else 55
    elif outcome == "CALLBACK_SCHEDULED":
        score = 60
    elif outcome == "QUALIFIED_WARM":
        score = 55
    elif outcome == "RESOLVED_ENQUIRY":
        score = 50
    elif outcome in ("NOT_INTERESTED", "DO_NOT_CALL", "VOICEMAIL_OR_NO_ANSWER"):
        score = 5

    if len(state.captured_slots) >= 3 and score < 90 and outcome not in ("NOT_INTERESTED", "DO_NOT_CALL"):
        score = min(92, score + 10)
    if duration_seconds >= 45 and outcome not in ("NOT_INTERESTED", "DO_NOT_CALL", "VOICEMAIL_OR_NO_ANSWER"):
        score = min(98, score + 5)

    sentiment: Literal["POSITIVE", "NEUTRAL", "FRUSTRATED"] = (
        "FRUSTRATED"
        if frustrated
        else "POSITIVE"
        if outcome in ("APPOINTMENT_BOOKED", "QUALIFIED_HOT", "RESOLVED_ENQUIRY") and not not_interested
        else "NEUTRAL"
    )

    langs = ", ".join(detected_languages) if detected_languages else "primary language"
    summary_parts = [f"{direction.title()} call ({duration_seconds}s, {langs}) -> {outcome}."]
    if state.bookings:
        first_booking = state.bookings[0]
        summary_parts.append(
            f"Booking requested: {first_booking.get('service_or_item', 'visit')} "
            f"on {first_booking.get('preferred_date', '')} {first_booking.get('preferred_time', '')}."
        )
    if state.captured_slots:
        slots_preview = ", ".join(f"{k}: {v}" for k, v in list(state.captured_slots.items())[:4])
        summary_parts.append(f"Captured: {slots_preview}.")
    if objections:
        summary_parts.append(f"Objections: {', '.join(objections)}.")

    next_action_map: dict[CallOutcome, str] = {
        "APPOINTMENT_BOOKED": "Confirm slot and send calendar/WhatsApp reminder",
        "QUALIFIED_HOT": "Assign to closer / send WhatsApp quote",
        "NEEDS_HUMAN_FOLLOWUP": "Owner callback via Needs You queue",
        "CALLBACK_SCHEDULED": f"Auto-retry at {state.callback_at or 'requested time'}",
        "QUALIFIED_WARM": "Send follow-up WhatsApp brochure",
        "RESOLVED_ENQUIRY": "No action needed",
        "NOT_INTERESTED": "Close lead as not interested",
        "DO_NOT_CALL": "Suppress number from all future outbound calls",
        "VOICEMAIL_OR_NO_ANSWER": "Retry according to campaign backoff",
    }

    return PostCallExtraction(
        outcome=outcome,
        qualification_score=score,
        captured_slots=dict(state.captured_slots),
        bookings=tuple(dict(b) for b in state.bookings),
        objections=objections,
        sentiment=sentiment,
        summary_en=" ".join(summary_parts),
        next_action=next_action_map[outcome],
        do_not_call=state.do_not_call,
        callback_at=state.callback_at,
        whatsapp_requests=tuple(state.whatsapp_requests),
    )


def _parse_iso_dt(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=dt.UTC)
    except ValueError:
        return None


class PostCallProcessor:
    """Persists structured extraction, updates shared caller memory, and emits outbox events."""

    def __init__(self, database_url: str, memory_store: CustomerMemoryStore | None = None) -> None:
        self._url = database_url
        self._memory = memory_store or CustomerMemoryStore(database_url)

    async def process(
        self,
        *,
        tenant_id: uuid.UUID,
        call_id: uuid.UUID,
        agent_id: uuid.UUID | None,
        caller_e164: str | None,
        extraction: PostCallExtraction,
        language: str,
    ) -> None:
        payload = extraction.as_json()
        try:
            conn = await asyncpg.connect(self._url, timeout=8)
            try:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT set_config('app.current_tenant_id', $1, true)", str(tenant_id)
                    )
                    await conn.execute(
                        """
                        UPDATE call_sessions
                        SET structured_extraction = $2::jsonb
                        WHERE call_id = $1
                        """,
                        call_id,
                        json.dumps(payload, ensure_ascii=False),
                    )
                    outbox_payload = {
                        "call_id": str(call_id),
                        "agent_id": str(agent_id) if agent_id else None,
                        "language": language,
                        **payload,
                    }
                    await conn.execute(
                        """
                        INSERT INTO outbox_events (tenant_id, event_type, payload)
                        VALUES ($1, 'CALL_COMPLETED', $2::jsonb)
                        """,
                        tenant_id,
                        json.dumps(outbox_payload, ensure_ascii=False),
                    )
                    if extraction.outcome == "APPOINTMENT_BOOKED":
                        await conn.execute(
                            """
                            INSERT INTO outbox_events (tenant_id, event_type, payload)
                            VALUES ($1, 'APPOINTMENT_BOOKED', $2::jsonb)
                            """,
                            tenant_id,
                            json.dumps(outbox_payload, ensure_ascii=False),
                        )
                    elif extraction.outcome == "QUALIFIED_HOT":
                        await conn.execute(
                            """
                            INSERT INTO outbox_events (tenant_id, event_type, payload)
                            VALUES ($1, 'LEAD_QUALIFIED', $2::jsonb)
                            """,
                            tenant_id,
                            json.dumps(outbox_payload, ensure_ascii=False),
                        )
            finally:
                await conn.close()
        except (asyncpg.PostgresError, OSError, TimeoutError) as error:
            logger.warning("post-call extraction save failed for %s: %s", call_id, type(error).__name__)

        if caller_e164:
            await self._memory.upsert(
                tenant_id,
                CallerMemory(
                    phone_e164=caller_e164,
                    preferred_language=language,
                    customer_name=extraction.captured_slots.get("customer_name"),
                    profile_facts=extraction.captured_slots,
                    last_summary=extraction.summary_en,
                    last_call_id=call_id,
                    last_agent_id=agent_id,
                    next_callback_at=_parse_iso_dt(extraction.callback_at),
                    do_not_call=extraction.do_not_call,
                ),
            )
