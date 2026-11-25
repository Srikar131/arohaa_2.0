"""Out-of-the-box autonomous AI agent team presets for Arohha's 6 target verticals.

Each vertical ships a coordinated team of agents (Speed-to-Lead <30s Qualifier, 24x7 Inbound
Receptionist, and Smart Follow-Up / Appointment Reminder) tuned for natural everyday Telugu,
Hindi, and Indian English speech, structured slot capture, and safe live-call tool use.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final

VERTICALS: Final[tuple[str, ...]] = (
    "REAL_ESTATE",
    "CLINICS_HOSPITALS",
    "EDTECH_COACHING",
    "AUTOMOTIVE_DEALERSHIPS",
    "SALONS_LOCAL_SERVICES",
    "B2B_SAAS_AGENCIES",
)

_COMMON_LANGUAGES: Final = ("te-IN", "hi-IN", "en-IN")
_SPEED_TRIGGER: Final[dict[str, Any]] = {"sla_seconds": 30, "event": "LEAD_CREATED"}
_REMINDER_TRIGGER: Final[dict[str, Any]] = {"lead_minutes_before": 120, "event": "APPOINTMENT_UPCOMING"}


@dataclass(frozen=True, slots=True)
class AgentSpec:
    """Configuration for one autonomous AI team member."""

    name: str
    role: str
    vertical: str
    persona_name: str
    primary_language: str
    supported_languages: tuple[str, ...]
    llm_model: str
    system_instructions: str
    objective_schema: Mapping[str, Any]
    trigger_config: Mapping[str, Any]
    tools_enabled: tuple[str, ...]
    voice_config: Mapping[str, Any] = field(default_factory=dict)
    agent_id: uuid.UUID | None = None
    tenant_id: uuid.UUID | None = None


def _preset(
    *,
    vertical: str,
    name: str,
    role: str,
    persona: str,
    instructions: str,
    slots: tuple[str, ...],
    tools: tuple[str, ...],
    trigger: Mapping[str, Any] | None = None,
) -> AgentSpec:
    return AgentSpec(
        name=name,
        role=role,
        vertical=vertical,
        persona_name=persona,
        primary_language="te-IN",
        supported_languages=_COMMON_LANGUAGES,
        llm_model="gemini-3.5-flash",
        system_instructions=instructions,
        objective_schema={"required_slots": list(slots)},
        trigger_config=dict(trigger or {}),
        tools_enabled=tools,
        voice_config={"tts_engine": "sarvam"},
    )


VERTICAL_PRESETS: Final[Mapping[str, tuple[AgentSpec, ...]]] = {
    "REAL_ESTATE": (
        _preset(
            vertical="REAL_ESTATE",
            name="Site-Visit Speed Qualifier",
            role="SPEED_TO_LEAD",
            persona="Ananya",
            instructions=(
                "You are calling back a fresh property enquiry within seconds. Confirm if they are "
                "looking for 2BHK/3BHK/villa/plot, preferred area, approximate budget range, and "
                "buying timeline. Offer to book a site visit or send project location on WhatsApp. "
                "Quote only verified prices from templates."
            ),
            slots=("customer_name", "interest", "budget", "location", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "request_human_transfer",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="REAL_ESTATE",
            name="24x7 Property Desk",
            role="INBOUND_RECEPTIONIST",
            persona="Ananya",
            instructions=(
                "Answer incoming property enquiries warmly. Share verified project prices, address, "
                "and visiting hours via templates, capture caller interest, and book site visits."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "send_whatsapp_info",
                "request_human_transfer",
            ),
        ),
        _preset(
            vertical="REAL_ESTATE",
            name="Site-Visit Reminder",
            role="APPOINTMENT_REMINDER",
            persona="Ananya",
            instructions=(
                "Confirm upcoming property site visit timing, share location pin via WhatsApp if asked, "
                "or reschedule cleanly if the visitor needs another slot."
            ),
            slots=("customer_name", "timeline"),
            tools=("book_appointment", "schedule_callback", "send_whatsapp_info", "mark_do_not_call"),
            trigger=_REMINDER_TRIGGER,
        ),
    ),
    "CLINICS_HOSPITALS": (
        _preset(
            vertical="CLINICS_HOSPITALS",
            name="Patient Enquiry Qualifier",
            role="SPEED_TO_LEAD",
            persona="Kavya",
            instructions=(
                "Call back patients who just enquired online. Ask politely which treatment or "
                "specialist they need, preferred day/time, and book their consultation slot. Never "
                "give medical diagnosis; quote verified consultation fees only via templates."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "request_human_transfer",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="CLINICS_HOSPITALS",
            name="24x7 Clinic Receptionist",
            role="INBOUND_RECEPTIONIST",
            persona="Kavya",
            instructions=(
                "Answer incoming patient calls politely. Give verified consultation fees, clinic "
                "address, parking/insurance policies and timings from templates, and book appointments."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "send_whatsapp_info",
                "request_human_transfer",
            ),
        ),
        _preset(
            vertical="CLINICS_HOSPITALS",
            name="Appointment Reminder",
            role="APPOINTMENT_REMINDER",
            persona="Kavya",
            instructions=(
                "Remind the patient about their scheduled doctor visit and confirm or reschedule."
            ),
            slots=("customer_name", "timeline"),
            tools=("book_appointment", "schedule_callback", "mark_do_not_call"),
            trigger=_REMINDER_TRIGGER,
        ),
    ),
    "EDTECH_COACHING": (
        _preset(
            vertical="EDTECH_COACHING",
            name="Admissions Speed Counselor",
            role="SPEED_TO_LEAD",
            persona="Riya",
            instructions=(
                "Reach out immediately to students or parents who enquired. Understand target exam "
                "or course, online vs offline preference, and book a free demo or counseling call."
            ),
            slots=("customer_name", "interest", "timeline", "location"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "request_human_transfer",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="EDTECH_COACHING",
            name="Admissions Helpdesk",
            role="INBOUND_RECEPTIONIST",
            persona="Riya",
            instructions=(
                "Answer course, fee, batch timing and demo class enquiries using verified templates "
                "only, and register interested learners for a counseling slot."
            ),
            slots=("customer_name", "interest"),
            tools=("capture_lead_details", "book_appointment", "send_whatsapp_info"),
        ),
        _preset(
            vertical="EDTECH_COACHING",
            name="Demo Follow-Up Counselor",
            role="FOLLOW_UP",
            persona="Riya",
            instructions=(
                "Follow up warmly with students who attended or missed a demo, clarify non-price "
                "doubts, or escalate fee/scholarship questions via Needs You."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=("capture_lead_details", "book_appointment", "schedule_callback", "mark_do_not_call"),
        ),
    ),
    "AUTOMOTIVE_DEALERSHIPS": (
        _preset(
            vertical="AUTOMOTIVE_DEALERSHIPS",
            name="Test-Drive Speed Qualifier",
            role="SPEED_TO_LEAD",
            persona="Meera",
            instructions=(
                "Call fresh vehicle enquiries immediately. Ask which model/variant they are looking "
                "at, exchange or finance interest, and book a showroom visit or home test drive."
            ),
            slots=("customer_name", "interest", "budget", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "request_human_transfer",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="AUTOMOTIVE_DEALERSHIPS",
            name="Showroom & Service Desk",
            role="INBOUND_RECEPTIONIST",
            persona="Meera",
            instructions=(
                "Handle showroom and service centre calls. Quote only verified prices/packages via "
                "templates and book test drives or periodic service slots."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=("capture_lead_details", "book_appointment", "request_human_transfer"),
        ),
        _preset(
            vertical="AUTOMOTIVE_DEALERSHIPS",
            name="Service & Renewal Reminder",
            role="APPOINTMENT_REMINDER",
            persona="Meera",
            instructions=(
                "Remind car/bike owners about scheduled servicing or pick-up & drop slots."
            ),
            slots=("customer_name", "timeline"),
            tools=("book_appointment", "schedule_callback", "mark_do_not_call"),
            trigger=_REMINDER_TRIGGER,
        ),
    ),
    "SALONS_LOCAL_SERVICES": (
        _preset(
            vertical="SALONS_LOCAL_SERVICES",
            name="Instant Booking Assistant",
            role="SPEED_TO_LEAD",
            persona="Divya",
            instructions=(
                "Call back local service / salon enquiries fast. Confirm which service they want, "
                "preferred day/time, and book their slot cleanly."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="SALONS_LOCAL_SERVICES",
            name="Front-Desk Receptionist",
            role="INBOUND_RECEPTIONIST",
            persona="Divya",
            instructions=(
                "Answer service pricing, hours, location and home-visit policy questions using "
                "verified templates and book appointments."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=("capture_lead_details", "book_appointment", "send_whatsapp_info"),
        ),
        _preset(
            vertical="SALONS_LOCAL_SERVICES",
            name="Rebooking & Feedback Agent",
            role="FEEDBACK_RECOVERY",
            persona="Divya",
            instructions=(
                "Check how the customer liked their recent visit and offer a convenient follow-up slot."
            ),
            slots=("customer_name", "timeline"),
            tools=("book_appointment", "schedule_callback", "mark_do_not_call"),
        ),
    ),
    "B2B_SAAS_AGENCIES": (
        _preset(
            vertical="B2B_SAAS_AGENCIES",
            name="B2B Speed-to-Lead SDR",
            role="SPEED_TO_LEAD",
            persona="Sri",
            instructions=(
                "Call inbound B2B leads within seconds. Understand their company use case, monthly "
                "volume/team size, current workflow, and book a live product demo or warm-transfer "
                "hot buyers directly to an account executive."
            ),
            slots=("customer_name", "interest", "budget", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "schedule_callback",
                "send_whatsapp_info",
                "request_human_transfer",
                "mark_do_not_call",
            ),
            trigger=_SPEED_TRIGGER,
        ),
        _preset(
            vertical="B2B_SAAS_AGENCIES",
            name="Inbound Product Specialist",
            role="INBOUND_RECEPTIONIST",
            persona="Sri",
            instructions=(
                "Answer product capabilities, verified pricing/trial policies, and schedule demos."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=(
                "capture_lead_details",
                "book_appointment",
                "send_whatsapp_info",
                "request_human_transfer",
            ),
        ),
        _preset(
            vertical="B2B_SAAS_AGENCIES",
            name="Pipeline Follow-Up SDR",
            role="FOLLOW_UP",
            persona="Sri",
            instructions=(
                "Follow up with previously contacted B2B prospects using prior call memory and "
                "lock in a concrete demo or next step."
            ),
            slots=("customer_name", "interest", "timeline"),
            tools=("capture_lead_details", "book_appointment", "schedule_callback", "mark_do_not_call"),
        ),
    ),
}


def presets_for_vertical(vertical: str) -> tuple[AgentSpec, ...]:
    """Return the default AI agent team presets for ``vertical`` (defaults to B2B_SAAS_AGENCIES)."""
    return VERTICAL_PRESETS.get(vertical, VERTICAL_PRESETS["B2B_SAAS_AGENCIES"])


def default_agent_for(vertical: str, role: str) -> AgentSpec:
    """Return the matching preset for ``(vertical, role)``, or the vertical's first preset."""
    team = presets_for_vertical(vertical)
    for member in team:
        if member.role == role:
            return member
    return team[0]
