"""A test employee for the Voice Lab, set up from the founder's own words.

The founder describes the employee freely, typed or spoken, in Telugu, Hindi, English or a mix: the
business, the job and why it calls, how it should speak, and the services and prices. The business
may be made up. The model writes the employee's manner, rules and opening line from that brief, and
later changes them one request at a time, with the last test call in view when there is one.

Facts are different. Prices, durations, hours, the address and offers come only from the founder's
words, because a call quotes them as verified: anything the brief leaves out is listed as missing,
never filled in. Everything the model returns is checked and cut to size here before the page sees
it.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from typing import Any, Final

from arohha_contracts.providers import (
    VERTEX_INDIA_LOCATION,
    LlmContent,
    LlmStreamingProvider,
    LlmStreamRequest,
    LlmTextDelta,
)

LANGUAGES: Final = ("te-IN", "hi-IN", "en-IN")
ROLES: Final = (
    "INBOUND_RECEPTIONIST",
    "OUTBOUND_SALES",
    "SPEED_TO_LEAD",
    "FOLLOW_UP",
    "APPOINTMENT_REMINDER",
    "FEEDBACK_RECOVERY",
)
DAYS: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
BRIEF_LIMIT: Final = 8000
CHANGE_LIMIT: Final = 2000
TEST_LIMIT: Final = 6000
# One try. A second runs only when the first answer is not JSON. The Vertex adapter is the one the
# calls use, tuned for them: it gives up after 4 s without a byte and 20 s in all. So the model does
# not think before it writes (a thinking model sends nothing while it thinks), and the answer is
# capped well within 20 s of writing.
FRAME_TIMEOUT_S: Final = 25.0
_THINKING: Final = "MINIMAL"
_MAX_OUTPUT_TOKENS: Final = 4096
_CLOCK_RE: Final = re.compile(r"^(\d{1,2}):(\d{2})$")
_JSON_FENCE_RE: Final = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_INSTRUCTION: Final = """\
You set up a test AI phone employee for an Indian business in the Arohha Voice Lab. The founder \
describes it in their own words, typed or spoken, in Telugu, Hindi, English or a mix. Spoken briefs \
come through speech-to-text, so read past small transcription slips. The business may be made up. \
Turn the brief into the JSON below.

Write these yourself, from what the brief wants:
- persona_description: who the employee is and how they come across: manner, warmth, pace, how \
they talk. 2 to 4 sentences, in English.
- system_instructions: how the employee speaks and what it does on the call, as 6 to 12 short \
rules in English, one per line, each starting with "- ". Cover the tone and formality, how long the \
sentences are, the mix of languages, words to use or avoid, the steps of the call, how to handle \
doubts and objections, when to offer a person from the team, and how to close. Keep every rule the \
brief states, in its own sense. Never write a price, duration, offer, date, opening hours or the \
address into a rule: the call reads those from the facts below, which the founder may edit, so a \
rule says "give the price from the price list", never the price. Never add a reason or condition the \
brief does not give: for a price the brief does not give, the employee offers to find it out, \
without saying why it is not known.
- call_purpose: for every role except INBOUND_RECEPTIONIST, why the employee calls and what a good \
outcome is, in 1 to 3 English sentences. "" for INBOUND_RECEPTIONIST.
- custom_greeting: the first words of the call in primary_language's script (Telugu script for \
te-IN, Devanagari for hi-IN), as people there really speak, with the English words they use kept in \
English letters. Say who is speaking and from where, writing {persona} and {brand} for the names. \
An inbound greeting answers the phone; an outbound one opens the call and says why in a few words. \
One or two short sentences, with no prices.
- about_lines: 1 to 4 short lines about the business in English, with no number the brief does \
not give.
- test_questions: 6 things a caller might really say to this employee, in primary_language's \
script as people speak it, short: at least one price question, one doubt or objection, one \
question the brief cannot answer, and one off-topic remark.

Facts come only from the brief, and from the current employee when you are changing one:
- Never invent a price, discount, duration, phone number, address, opening hours, date or offer.
- items: only the services or products whose price the brief gives. A price range goes in \
min_price_inr and max_price_inr, with price_inr null. A service named without a price goes in \
about_lines as a plain line, and its price goes in missing.
- offers: each offer or discount the brief states, as one short English line with its exact terms.
- policies: yes or no facts the brief states, as snake_case keys such as parking_available, \
home_visit, upi_accepted, emi_available.
- address only as the brief states it; otherwise "".
- hours: the opening hours the brief states, one entry per time range with the days it covers, in \
24-hour HH:MM. "Monday to Saturday 9 to 8, Sunday 10 to 2" is [{"days": ["mon", "tue", "wed", \
"thu", "fri", "sat"], "opens": "09:00", "closes": "20:00"}, {"days": ["sun"], "opens": "10:00", \
"closes": "14:00"}]. A lunch break makes two entries for the same days. A day the brief says is \
closed is in no entry. [] when the brief gives no hours.
- missing: at most 6 short English notes naming facts callers are likely to ask about that the \
brief does not give, such as "Price of teeth whitening" or "Opening hours".

Choose:
- agent_role: INBOUND_RECEPTIONIST when customers call the business; OUTBOUND_SALES for offers \
and campaigns; SPEED_TO_LEAD to call a new enquiry within minutes; FOLLOW_UP after an earlier talk, \
quote or visit; APPOINTMENT_REMINDER for reminders and confirmations, of a booked appointment or \
of a visit that is due, such as a check-up or a cleaning; FEEDBACK_RECOVERY for \
feedback after a visit or a complaint.
- primary_language: the language the employee speaks to customers: te-IN, hi-IN or en-IN. If the \
brief does not say, the language most customers of the place it names would speak, else en-IN.
- language_mode: STRICT keeps every reply in primary_language; AUTO follows the caller's language \
turn by turn. Use AUTO only when the brief asks for switching or for speaking the caller's language.
- gender: "female" or "male", for the voice, from the name or the brief; "female" when neither \
says.
- persona_name: the employee's name from the brief; when it gives none, a common first name that \
fits the place and the gender.
- brand_name and business_type: as the brief gives them; when it names no business, a short plain \
name that fits.
- items[].synonyms: 2 to 5 words callers use for that item, in English and in primary_language's \
script.

When CURRENT EMPLOYEE and CHANGE are given, return the whole employee with the change made and \
everything else as it was, and say in "changes" what you changed, in one short English sentence. \
An ORIGINAL BRIEF given with them is background only: where it and the current employee differ, \
the current employee is right. A LAST TEST, when given, is the test call or chat the founder just \
had ("Caller" is the founder, "Employee" is the AI): use it to understand what the change is about. \
Otherwise "changes" is "".

Return only JSON, with no markdown fences and no comments, in exactly this shape:
{
  "brand_name": "",
  "business_type": "",
  "persona_name": "",
  "gender": "female",
  "agent_role": "INBOUND_RECEPTIONIST",
  "primary_language": "te-IN",
  "language_mode": "STRICT",
  "persona_description": "",
  "call_purpose": "",
  "system_instructions": "",
  "custom_greeting": "",
  "about_lines": [],
  "items": [{"name": "", "price_inr": null, "min_price_inr": null, "max_price_inr": null, \
"duration_mins": null, "synonyms": []}],
  "offers": [],
  "policies": [{"key": "", "value": true}],
  "address": "",
  "hours": [{"days": [], "opens": "", "closes": ""}],
  "test_questions": ["", "", "", "", "", ""],
  "missing": [],
  "changes": ""
}
"""


def _text(value: Any, joiner: str) -> str:
    """A field as text. The model sometimes sends a list of strings where the shape asks for one."""
    if isinstance(value, list):
        return joiner.join(entry for entry in value if isinstance(entry, str))
    return str(value or "")


def _line(value: Any, limit: int) -> str:
    return " ".join(_text(value, " ").split())[:limit]


def _block(value: Any, limit: int) -> str:
    """Text that keeps its lines: each line tidied, blank ones dropped. A list is one line each."""
    lines = (" ".join(line.split()) for line in _text(value, "\n").splitlines())
    return "\n".join(line for line in lines if line)[:limit]


def _lines(value: Any, count: int, limit: int) -> list[str]:
    """A list field. A string where a list is asked for is read as one entry per line."""
    entries = value.splitlines() if isinstance(value, str) else value if isinstance(value, list) else []
    tidy = (_line(entry, limit) for entry in entries if isinstance(entry, str))
    return [entry for entry in tidy if entry][:count]


def _rupees(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return max(0, int(value))


def clock(value: Any) -> str:
    """A 24-hour "HH:MM", or "" when the value is not one."""
    match = _CLOCK_RE.fullmatch(str(value or "").strip())
    if match is None:
        return ""
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours > 23 or minutes > 59:
        return ""
    return f"{hours:02d}:{minutes:02d}"


def hours_rows(raw: Any) -> list[dict[str, Any]]:
    """Opening hours as time ranges with their days. A range with no known day, or one that does
    not open before it closes, is dropped."""
    rows: list[dict[str, Any]] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, Mapping):
            continue
        raw_days = entry.get("days")
        named = {str(day).strip().lower()[:3] for day in raw_days} if isinstance(raw_days, list) else set()
        days = [day for day in DAYS if day in named]
        opens, closes = clock(entry.get("opens")), clock(entry.get("closes"))
        if days and opens and closes and opens < closes:
            rows.append({"days": days, "opens": opens, "closes": closes})
            if len(rows) == 14:
                break
    return rows


def weekly_hours(rows: list[dict[str, Any]]) -> dict[str, list[list[str]]]:
    """Each day's opening windows from the rows, in order, with overlapping ones joined."""
    week: dict[str, list[list[str]]] = {}
    for day in DAYS:
        merged: list[list[str]] = []
        for opens, closes in sorted((row["opens"], row["closes"]) for row in rows if day in row["days"]):
            if merged and opens <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], closes)
            else:
                merged.append([opens, closes])
        week[day] = merged
    return week


def _items(raw: Any, unpriced: list[str]) -> list[dict[str, Any]]:
    """Priced items only. The names of the ones the model sent without a price go to ``unpriced``."""
    items: list[dict[str, Any]] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, Mapping):
            continue
        # The page writes items as "name | price | minutes | synonyms", so neither may hold a "|".
        name = _line(entry.get("name"), 120).replace("|", "/")
        if not name:
            continue
        price = _rupees(entry.get("price_inr"))
        low = _rupees(entry.get("min_price_inr"))
        high = _rupees(entry.get("max_price_inr"))
        if low is not None and high is not None and low < high:
            price = None
        else:
            low = high = None
            if price is None:
                unpriced.append(name)
                continue
        raw_minutes = entry.get("duration_mins")
        minutes = (
            max(5, min(1440, int(raw_minutes)))
            if isinstance(raw_minutes, (int, float)) and not isinstance(raw_minutes, bool)
            else None
        )
        synonyms = [word.replace("|", "/").replace(",", " ") for word in _lines(entry.get("synonyms"), 6, 60)]
        items.append(
            {
                "name": name,
                "price_inr": price,
                "min_price_inr": low,
                "max_price_inr": high,
                "duration_mins": minutes,
                "synonyms": synonyms,
            }
        )
        if len(items) == 40:
            break
    return items


def _policies(raw: Any) -> list[dict[str, Any]]:
    policies: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, Mapping):
            continue
        key = re.sub(r"[^a-z0-9]+", "_", str(entry.get("key") or "").lower()).strip("_")[:50]
        # max_discount_pct is the call's own discount rule, not a yes or no fact.
        if not key or key in seen or key == "max_discount_pct":
            continue
        value = entry.get("value")
        if isinstance(value, str):
            value = value.strip().lower() in {"yes", "true", "1"}
        elif not isinstance(value, bool):
            continue
        seen.add(key)
        policies.append({"key": key, "value": value})
    return policies[:25]


def sanitize_employee(data: Mapping[str, Any]) -> dict[str, Any]:
    """The employee as the page and the call may use it, whatever shape the model gave it."""
    language = str(data.get("primary_language") or "").strip()
    if language not in LANGUAGES:
        language = "en-IN"
    role = str(data.get("agent_role") or "").strip().upper()
    if role not in ROLES:
        role = "INBOUND_RECEPTIONIST"
    gender = "male" if str(data.get("gender") or "").strip().lower() == "male" else "female"
    unpriced: list[str] = []
    items = _items(data.get("items"), unpriced)
    missing = _lines(data.get("missing"), 6, 160)
    for name in unpriced:
        note = f"Price of {name}"
        if note not in missing and len(missing) < 8:
            missing.append(note)
    return {
        "brand_name": _line(data.get("brand_name"), 120) or "Test business",
        "business_type": _line(data.get("business_type"), 80),
        "persona_name": _line(data.get("persona_name"), 40) or ("Ravi" if gender == "male" else "Kavya"),
        "gender": gender,
        "agent_role": role,
        "primary_language": language,
        "language_mode": "AUTO" if str(data.get("language_mode") or "").upper() == "AUTO" else "STRICT",
        "persona_description": _block(data.get("persona_description"), 800),
        "call_purpose": "" if role == "INBOUND_RECEPTIONIST" else _block(data.get("call_purpose"), 800),
        "system_instructions": _block(data.get("system_instructions"), 3000),
        "custom_greeting": _line(data.get("custom_greeting"), 400),
        "about_lines": _lines(data.get("about_lines"), 4, 260),
        "items": items,
        "offers": _lines(data.get("offers"), 8, 240),
        "policies": _policies(data.get("policies")),
        "address": _line(data.get("address"), 240),
        "hours": hours_rows(data.get("hours")),
        "test_questions": _lines(data.get("test_questions"), 8, 200),
        "missing": missing,
        "changes": _line(data.get("changes"), 300),
    }


def _strip_json_fences(raw: str) -> str:
    cleaned = _JSON_FENCE_RE.sub("", raw.strip()).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    return cleaned[start : end + 1] if start != -1 and end > start else cleaned


async def _complete(llm: LlmStreamingProvider, request: LlmStreamRequest) -> str:
    chunks: list[str] = []
    async with asyncio.timeout(FRAME_TIMEOUT_S):
        async for event in llm.stream_generate_content(request):
            if isinstance(event, LlmTextDelta):
                chunks.append(event.text)
    return "".join(chunks)


async def frame_employee(
    *,
    llm: LlmStreamingProvider,
    model: str,
    brief: str = "",
    current: Mapping[str, Any] | None = None,
    change: str = "",
    last_test: str = "",
) -> dict[str, Any]:
    """Set up an employee from a brief, or change the current one as asked.

    Raises ``ValueError`` when there is nothing to work from or the model's answer is not an
    employee, and ``TimeoutError`` when the model does not finish in time.
    """
    brief, change, last_test = brief.strip(), change.strip(), last_test.strip()
    changing = current is not None and bool(change)
    parts: list[str] = []
    if brief:
        label = "ORIGINAL BRIEF" if changing else "BRIEF"
        parts.append(f"{label}:\n{brief[:BRIEF_LIMIT]}")
    if changing:
        assert current is not None
        employee = sanitize_employee(current)
        for scratch in ("test_questions", "missing", "changes"):
            employee.pop(scratch, None)
        parts.append("CURRENT EMPLOYEE:\n" + json.dumps(employee, ensure_ascii=False))
        if last_test:
            parts.append("LAST TEST:\n" + last_test[-TEST_LIMIT:])
        parts.append("CHANGE:\n" + change[:CHANGE_LIMIT])
    if not parts:
        raise ValueError("there is no brief to set the employee up from")
    request = LlmStreamRequest(
        model=model,
        contents=[LlmContent("user", "\n\n".join(parts))],
        thinking_level=_THINKING,
        max_output_tokens=_MAX_OUTPUT_TOKENS,
        location=VERTEX_INDIA_LOCATION,
        system_instruction=_INSTRUCTION,
    )
    problem = "the model's answer was not JSON"
    for _ in range(2):
        try:
            parsed = json.loads(_strip_json_fences(await _complete(llm, request)))
        except ValueError:
            continue
        if isinstance(parsed, Mapping):
            return sanitize_employee(parsed)
        problem = "the model's answer was not a JSON object"
    raise ValueError(problem)
