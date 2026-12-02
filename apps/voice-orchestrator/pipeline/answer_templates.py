"""Fixed answer templates (FR-41, ADR-012).

A price, a policy, opening hours, the address, the phone number and the callback promise are
spoken only through the templates in this module. The model names a template and the item or
policy it rests on (answer-selection.v1.json). The sentence is fixed text per language, and
every number in it is read from the tenant's compiled maps at speaking time.

The model's own words go through `check_free_text`, which blocks any number and any policy
or opening-hours word, whatever it says about them.

Every template and its slots:

| Template         | Reference  | Slots, and where they come from                                  |
| :--------------- | :--------- | :--------------------------------------------------------------- |
| PRICE            | item_id    | item name (lexicon), exact or min and max price (price map)      |
| PRICE (add-on)   | item_id    | add-on name (lexicon), add-on price (parent's price map entry)   |
| DURATION         | item_id    | item name (lexicon), duration_mins (price map)                   |
| POLICY           | policy_key | the owner's sentence for the policy's current value (fact map),  |
|                  |            | with `{name}` slots filled from whole-number facts               |
| HOURS_DAY        | day        | day name, each open and close time (hours map)                   |
| OPEN_NOW         | none       | today's closing time, or the next opening (hours map, the clock) |
| ADDRESS          | none       | FACT.address                                                     |
| PHONE            | none       | FACT.business_phone                                              |
| DISCOUNT_REFUSAL | none       | the owner's refusal line for the language (fact map)             |
| ESCALATION       | none       | FACT.callback_sla_minutes                                        |

A template is rendered only for an answer the data supports. Anything else (an unknown item,
a policy marked UNSPECIFIED_ESCALATE, a sentence missing in the caller's language) becomes
the escalation script. Nothing here falls back to the model's text.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from pipeline.number_normalizer import TOKEN_NUMBER, find_numbers, tokenize
from pipeline.restricted_lexicon import (
    find_hours_statements,
    find_restricted_mentions,
    segment_ids,
    time_of_day_span,
)
from pipeline.zero_guess_verifier import (
    IST,
    BlockReason,
    CompiledMaps,
    SessionFacts,
    VerifyContext,
    VerifyResult,
    verify,
)

LANGUAGES = ("te-IN", "hi-IN", "en-IN")
TEMPLATES = (
    "PRICE",
    "DURATION",
    "POLICY",
    "HOURS_DAY",
    "OPEN_NOW",
    "ADDRESS",
    "PHONE",
    "DISCOUNT_REFUSAL",
    "ESCALATION",
)
UNSPECIFIED = "UNSPECIFIED_ESCALATE"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

# Owner-written sentences live in the fact map as TEXT facts under these names.
_LANGUAGE_SUFFIX = {"te-IN": "te", "hi-IN": "hi", "en-IN": "en"}
_SLOT_RE = re.compile(r"\{([a-z][a-z0-9_]{0,63})\}")
_DAY_RE = re.compile(r"^(mon|tue|wed|thu|fri|sat|sun|today|tomorrow|[0-9]{4}-[0-9]{2}-[0-9]{2})$")
_SENTENCE_END = (".", "?", "!", "।")
_BARE_HEADER = '{"status":"VERIFIED"}\n'
# Words in a policy key that name no topic. The verifier uses the same idea for its own triggers.
_GENERIC_KEY_WORDS = frozenset(
    [
        "available",
        "accepted",
        "allowed",
        "accessible",
        "treated",
        "provided",
        "offered",
        "enabled",
        "supported",
        "required",
        "details",
        "policy",
        "service",
        "services",
        "facility",
        "facilities",
        "option",
        "options",
        "open",
        "free",
        "visit",
        "business",
        "businesses",
        "company",
        "customer",
        "customers",
        "client",
        "clients",
        "caller",
        "callers",
        "call",
        "calls",
        "calling",
        "phone",
        "number",
        "numbers",
        "only",
        "hours",
        "hour",
        "time",
        "times",
        "timing",
        "timings",
        "information",
        "info",
        "confirmation",
        "confirm",
        "verification",
        "verify",
        "consent",
        "support",
        "help",
        "team",
        "agent",
        "agents",
        "user",
        "users",
        "person",
        "people",
        "account",
        "question",
        "questions",
        "request",
        "check",
        "status",
        "angry",
        "wrong",
    ]
)
_SHORT_TOPIC_WORDS = frozenset({"cod", "gst", "kyc", "otp", "pin", "upi", "vip", "pet", "cab", "gym", "spa"})
_RESTRICTED_KEY_SUBSTRINGS = (
    "parking",
    "park",
    "insurance",
    "cashless",
    "mediclaim",
    "bima",
    "arogyasri",
    "ayushman",
    "cghs",
    "discount",
    "concession",
    "rebate",
    "offer",
    "home_visit",
    "free",
    "credit",
    "udhaar",
    "udhar",
    "emi",
    "installment",
)


def policy_answer_fact(policy_key: str, language: str) -> str:
    """The fact-map key that holds the owner's sentence for a policy in one language."""
    return f"FACT.say_{policy_key}_{_LANGUAGE_SUFFIX[language]}"


def refusal_fact(language: str) -> str:
    """The fact-map key that holds the owner's discount refusal line in one language."""
    return f"FACT.say_discount_refusal_{_LANGUAGE_SUFFIX[language]}"


# ---------------------------------------------------------------------------
# Fixed text
# ---------------------------------------------------------------------------

_TEXT: dict[str, dict[str, str]] = {
    "price_fixed": {
        "en-IN": "{name} is {price} rupees.",
        "te-IN": "{name} {price} రూపాయలు అండి.",
        "hi-IN": "{name} {price} रुपये है।",
    },
    "price_zero": {
        "en-IN": "There is no charge for {name}.",
        "te-IN": "{name}కి ఛార్జ్ ఏమీ లేదు అండి.",
        "hi-IN": "{name} का कोई चार्ज नहीं है।",
    },
    "price_range": {
        "en-IN": "{name} is between {min} and {max} rupees, depending on what is needed.",
        "te-IN": "{name} {min} నుంచి {max} రూపాయల మధ్య ఉంటుంది అండి, అవసరాన్ని బట్టి.",
        "hi-IN": "{name} {min} से {max} रुपये के बीच है, ज़रूरत के हिसाब से।",
    },
    "price_addon": {
        "en-IN": "{name} is {price} rupees extra.",
        "te-IN": "{name} extra గా {price} రూపాయలు అవుతుంది అండి.",
        "hi-IN": "{name} के {price} रुपये अलग से लगेंगे।",
    },
    "duration": {
        "en-IN": "{name} takes {duration}.",
        "te-IN": "{name} కి {duration} టైమ్ పడుతుంది అండి.",
        "hi-IN": "{name} में {duration} लगते हैं।",
    },
    "hours_closed": {
        "en-IN": "{day} we are closed.",
        "te-IN": "{day} మేము మూసి ఉంటాము అండి.",
        "hi-IN": "{day} हम बंद रहते हैं।",
    },
    "hours_open": {
        "en-IN": "{day} we are open {windows}.",
        "te-IN": "{day} {windows} తెరిచి ఉంటాము అండి.",
        "hi-IN": "{day} हम {windows} खुले रहते हैं।",
    },
    "window": {
        "en-IN": "from {open} to {close}",
        "te-IN": "{open} నుంచి {close} వరకు",
        "hi-IN": "{open} से {close} तक",
    },
    "window_join": {"en-IN": ", and ", "te-IN": ", మళ్ళీ ", "hi-IN": ", और "},
    "open_now": {
        "en-IN": "Yes, we are open now, until {close}.",
        "te-IN": "అవును అండి, ఇప్పుడు తెరిచే ఉన్నాము, {close} వరకు.",
        "hi-IN": "जी हाँ, अभी हम खुले हैं, {close} तक।",
    },
    "closed_now": {
        "en-IN": "We are closed right now.",
        "te-IN": "ఇప్పుడు మేము మూసి ఉన్నాము అండి.",
        "hi-IN": "अभी हम बंद हैं।",
    },
    "address": {
        "en-IN": "Our address is {address}.",
        "te-IN": "మా address {address} అండి.",
        "hi-IN": "हमारा address {address} है।",
    },
    "phone": {
        "en-IN": "You can reach us on {phone}.",
        "te-IN": "మీరు {phone} నంబర్ కి call చేయవచ్చు అండి.",
        "hi-IN": "आप {phone} पर call कर सकते हैं।",
    },
    "escalation_sla": {
        "en-IN": (
            "I do not have a confirmed answer for that. I will note your question, "
            "and our team will call you back {within}."
        ),
        "te-IN": (
            "దీని గురించి నా దగ్గర exact details లేవు అండి. మీ question note చేసుకున్నాను, "
            "మా team {within} మీకు call చేస్తారు."
        ),
        "hi-IN": (
            "इसकी confirm details मेरे पास नहीं हैं। मैंने आपका question note कर लिया है, "
            "हमारी team {within} आपको call करेगी।"
        ),
    },
    # The safe script of last resort. It holds no number and no slot.
    "escalation": {
        "en-IN": (
            "I do not have a confirmed answer for that. I will note your question, "
            "and our team will call you back."
        ),
        "te-IN": ("దీని గురించి నా దగ్గర exact details లేవు అండి. మీ question note చేసుకున్నాను, మా team మీకు call చేస్తారు."),
        "hi-IN": (
            "इसकी confirm details मेरे पास नहीं हैं। मैंने आपका question note कर लिया है, हमारी team आपको call करेगी।"
        ),
    },
    "escalation_followup_1": {
        "en-IN": ("I have added this point for a callback as well so our team can share the exact details."),
        "te-IN": ("ఈ విషయం కూడా మా team కి note చేసుకున్నాను అండి, వాళ్ళు మళ్ళీ కాల్ చేసి పూర్తి వివరాలు చెప్తారు."),
        "hi-IN": ("मैंने यह बात भी note कर ली है, हमारी team आपको कॉल बैक करके पूरी details बता देगी।"),
    },
    "escalation_followup_2": {
        "en-IN": (
            "Our team will call you back to confirm that detail too. Meanwhile, would you like "
            "to hear about our main services?"
        ),
        "te-IN": (
            "ఆ detail కూడా మా team కాల్ చేస్తారు అప్పుడు confirm చేస్తారు అండి. ఇంతలో మా ప్రధాన services గురించి చెప్పమంటారా?"
        ),
        "hi-IN": (
            "वह detail भी हमारी team वापस कॉल पर confirm कर देगी। "
            "तब तक क्या आप हमारी मुख्य services के बारे में जानना चाहेंगे?"
        ),
    },
    "minutes": {"en-IN": "{n} minutes", "te-IN": "{n} నిమిషాలు", "hi-IN": "{n} मिनट"},
    "one_hour": {"en-IN": "1 hour", "te-IN": "1 గంట", "hi-IN": "1 घंटा"},
    "hours": {"en-IN": "{n} hours", "te-IN": "{n} గంటలు", "hi-IN": "{n} घंटे"},
    "within_minutes": {"en-IN": "within {n} minutes", "te-IN": "{n} నిమిషాల్లో", "hi-IN": "{n} मिनट के अंदर"},
    "within_one_hour": {"en-IN": "within 1 hour", "te-IN": "1 గంటలో", "hi-IN": "1 घंटे के अंदर"},
    "within_hours": {"en-IN": "within {n} hours", "te-IN": "{n} గంటల్లో", "hi-IN": "{n} घंटे के अंदर"},
    "today": {"en-IN": "Today", "te-IN": "ఈరోజు", "hi-IN": "आज"},
    "tomorrow": {"en-IN": "Tomorrow", "te-IN": "రేపు", "hi-IN": "कल"},
    "on_weekday": {"en-IN": "On {day}", "te-IN": "{day}", "hi-IN": "{day} को"},
    "on_date": {"en-IN": "On {d} {month}", "te-IN": "{month} {d}న", "hi-IN": "{d} {month} को"},
}

_WEEKDAY_NAMES: dict[str, tuple[str, ...]] = {
    "en-IN": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
    "te-IN": ("సోమవారం", "మంగళవారం", "బుధవారం", "గురువారం", "శుక్రవారం", "శనివారం", "ఆదివారం"),
    "hi-IN": ("सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"),
}
_MONTH_NAMES: dict[str, tuple[str, ...]] = {
    "en-IN": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
    "te-IN": (
        "జనవరి",
        "ఫిబ్రవరి",
        "మార్చి",
        "ఏప్రిల్",
        "మే",
        "జూన్",
        "జూలై",
        "ఆగస్టు",
        "సెప్టెంబర్",
        "అక్టోబర్",
        "నవంబర్",
        "డిసెంబర్",
    ),
    "hi-IN": (
        "जनवरी",
        "फ़रवरी",
        "मार्च",
        "अप्रैल",
        "मई",
        "जून",
        "जुलाई",
        "अगस्त",
        "सितंबर",
        "अक्टूबर",
        "नवंबर",
        "दिसंबर",
    ),
}
# Day parts by the hour they start at: night until 5, morning until 12, afternoon until 16,
# evening until 19, then night.
_DAY_PARTS: dict[str, tuple[str, str, str, str]] = {
    "te-IN": ("ఉదయం", "మధ్యాహ్నం", "సాయంత్రం", "రాత్రి"),
    "hi-IN": ("सुबह", "दोपहर", "शाम", "रात"),
}
_SCRIPT_RANGE = {"te-IN": ("ఀ", "౿"), "hi-IN": ("ऀ", "ॿ")}


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------


class TemplateDataError(ValueError):
    """The stored maps cannot be used to render templates."""


@dataclass(frozen=True)
class TemplateData:
    """One active fact-list version: the maps document as stored, and the verifier's view of it."""

    document: Mapping[str, Any]
    maps: CompiledMaps

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> TemplateData:
        """Build from a compiled-maps.v2 document. Raises CompiledMapsError if it is not one."""
        return cls(document, CompiledMaps.from_dict(document))

    def fact(self, key: str, fact_type: str) -> Any:
        entry = self.document["fact_map"].get(key)
        if not isinstance(entry, Mapping) or entry.get("fact_type") != fact_type:
            return None
        return entry.get("value")

    def spoken_name(self, item_id: str, language: str) -> str | None:
        """The item's name in the caller's script if the owner wrote one, else its plain name."""
        phrases = self.document["item_lexicon"].get(item_id)
        if not phrases:
            return None
        bounds = _SCRIPT_RANGE.get(language)
        if bounds is not None:
            for phrase in phrases:
                if any(bounds[0] <= character <= bounds[1] for character in phrase):
                    return str(phrase)
        return str(phrases[0])


@dataclass(frozen=True)
class Rendered:
    """One sentence a template produced, with the control header that declares its claims."""

    template: str
    text: str
    header: Mapping[str, Any]

    @property
    def header_line(self) -> str:
        return json.dumps(self.header, separators=(",", ":"), ensure_ascii=False) + "\n"


class _CannotAnswer(Exception):
    """The data does not support this answer. The turn escalates."""


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def render(selection: Mapping[str, Any], data: TemplateData, context: VerifyContext) -> list[Rendered]:
    """Render the model's selection, or raise _CannotAnswer. Use `speak_answer` from the call path."""
    language = context.language
    if language not in LANGUAGES:
        raise _CannotAnswer(f"no templates for language {language!r}")
    if not isinstance(selection, Mapping):
        raise _CannotAnswer("the selection is not an object")
    template = selection.get("template")
    allowed = {"template", *_REFERENCE.get(str(template), ())}
    if template not in TEMPLATES or set(selection) - allowed:
        raise _CannotAnswer("unknown template or field")
    for name in _REFERENCE.get(str(template), ()):
        if not isinstance(selection.get(name), str):
            raise _CannotAnswer(f"{template} needs {name}")

    if template == "PRICE":
        return [_price(selection["item_id"], data, language)]
    if template == "DURATION":
        return [_duration(selection["item_id"], data, language)]
    if template == "POLICY":
        return [_policy(selection["policy_key"], data, language)]
    if template == "HOURS_DAY":
        return [_hours_day(selection["day"], data, context)]
    if template == "OPEN_NOW":
        return _open_now(data, context)
    if template == "ADDRESS":
        address = data.fact("FACT.address", "ADDRESS")
        if not isinstance(address, str):
            raise _CannotAnswer("no address")
        text = _TEXT["address"][language].format(address=address.rstrip("."))
        return [Rendered("ADDRESS", text, {"status": "VERIFIED", "fact_claims": ["FACT.address"]})]
    if template == "PHONE":
        phone = data.fact("FACT.business_phone", "PHONE")
        if not isinstance(phone, str):
            raise _CannotAnswer("no phone number")
        text = _TEXT["phone"][language].format(phone=_spoken_phone(phone))
        return [Rendered("PHONE", text, {"status": "VERIFIED", "fact_claims": ["FACT.business_phone"]})]
    if template == "DISCOUNT_REFUSAL":
        line = data.fact(refusal_fact(language), "TEXT")
        if not isinstance(line, str):
            raise _CannotAnswer("no refusal line in this language")
        if data.maps.discount_offered:
            # A refusal is true only while the business offers no discount at all.
            raise _CannotAnswer("the business offers a discount")
        header = {
            "status": "VERIFIED",
            "policy_claims": {"max_discount_pct": False},
            "fact_claims": [refusal_fact(language)],
        }
        return [Rendered("DISCOUNT_REFUSAL", line, header)]
    return [escalation(data, language)]


_REFERENCE: dict[str, tuple[str, ...]] = {
    "PRICE": ("item_id",),
    "DURATION": ("item_id",),
    "POLICY": ("policy_key",),
    "HOURS_DAY": ("day",),
}


def escalation(data: TemplateData, language: str) -> Rendered:
    """The safe script with the owner's callback promise, if the fact list holds one."""
    spoken_language = language if language in LANGUAGES else "en-IN"
    minutes = data.fact("FACT.callback_sla_minutes", "DURATION_MINUTES")
    if isinstance(minutes, int) and not isinstance(minutes, bool) and minutes >= 1:
        text = _TEXT["escalation_sla"][spoken_language].format(
            within=_duration_words(minutes, spoken_language, "within_")
        )
        header = {"status": "ESCALATE", "escalation": True, "fact_claims": ["FACT.callback_sla_minutes"]}
        return Rendered("ESCALATION", text, header)
    return last_resort(spoken_language)


def last_resort(language: str) -> Rendered:
    """The safe script with no number in it. It needs no data and is always speakable."""
    spoken_language = language if language in LANGUAGES else "en-IN"
    header = {"status": "ESCALATE", "escalation": True}
    return Rendered("ESCALATION", _TEXT["escalation"][spoken_language], header)


def _price(item_id: str, data: TemplateData, language: str) -> Rendered:
    name = data.spoken_name(item_id, language)
    if name is None:
        raise _CannotAnswer(f"no item {item_id}")
    prices = data.document["entity_price_map"]
    entry = prices.get(item_id)
    if entry is None:
        # An add-on: its price lives on its parent, and the claim cites the add-on itself.
        for parent in prices.values():
            extra = parent.get("extra", {})
            if item_id in extra:
                text = _TEXT["price_addon"][language].format(name=name, price=extra[item_id])
                return Rendered("PRICE", text, _price_header(item_id, [extra[item_id]]))
        raise _CannotAnswer(f"no price for {item_id}")
    if entry["price_type"] == "FIXED":
        price = entry["exact"]
        key = "price_zero" if price == 0 else "price_fixed"
        text = _TEXT[key][language].format(name=name, price=price)
        return Rendered("PRICE", text, _price_header(item_id, [price]))
    text = _TEXT["price_range"][language].format(name=name, min=entry["min"], max=entry["max"])
    return Rendered("PRICE", text, _price_header(item_id, [entry["min"], entry["max"]]))


def _price_header(item_id: str, quoted: list[int]) -> dict[str, Any]:
    return {"status": "VERIFIED", "item_price_claims": [{"item_id": item_id, "quoted_inr": quoted}]}


def _duration(item_id: str, data: TemplateData, language: str) -> Rendered:
    name = data.spoken_name(item_id, language)
    entry = data.document["entity_price_map"].get(item_id)
    if name is None or entry is None or "duration_mins" not in entry:
        raise _CannotAnswer(f"no duration for {item_id}")
    minutes = entry["duration_mins"]
    text = _TEXT["duration"][language].format(name=name, duration=_duration_words(minutes, language))
    header = {"status": "VERIFIED", "duration_claims": [{"item_id": item_id, "quoted_mins": minutes}]}
    return Rendered("DURATION", text, header)


def _policy(policy_key: str, data: TemplateData, language: str) -> Rendered:
    value = data.document["policy_claim_map"].get(policy_key)
    if not isinstance(value, bool):
        # Unknown, a details string, the discount limit or UNSPECIFIED_ESCALATE (SC-280).
        raise _CannotAnswer(f"policy {policy_key} has no yes or no")
    fact_key = policy_answer_fact(policy_key, language)
    sentence = data.fact(fact_key, "TEXT")
    if not isinstance(sentence, str):
        raise _CannotAnswer(f"no sentence for {policy_key} in {language}")
    fact_claims = [fact_key]

    def fill(match: re.Match[str]) -> str:
        slot_key = f"FACT.{match.group(1)}"
        entry = data.document["fact_map"].get(slot_key)
        number = entry.get("value") if isinstance(entry, Mapping) else None
        if isinstance(number, bool) or not isinstance(number, int):
            raise _CannotAnswer(f"slot {slot_key} is not a whole-number fact")
        fact_claims.append(slot_key)
        return str(number)

    text = _SLOT_RE.sub(fill, sentence)
    header = {"status": "VERIFIED", "policy_claims": {policy_key: value}, "fact_claims": fact_claims}
    return Rendered("POLICY", text, header)


def _hours_day(day: str, data: TemplateData, context: VerifyContext) -> Rendered:
    if not _DAY_RE.fullmatch(day):
        raise _CannotAnswer("bad day")
    today = context.now_ist.astimezone(IST).date()
    if day == "today":
        when = today
    elif day == "tomorrow":
        when = today + timedelta(days=1)
    elif day in WEEKDAYS:
        when = None
    else:
        try:
            when = date.fromisoformat(day)
        except ValueError:
            raise _CannotAnswer("bad date") from None
    return _hours_sentence(day, when, data, context.language)


def _hours_sentence(day: str, when: date | None, data: TemplateData, language: str) -> Rendered:
    """`day` is what the header declares. `when` is the calendar date, or None for a plain weekday."""
    windows = data.maps.windows_for(when) if when is not None else data.maps.weekly_hours[day]
    if day in ("today", "tomorrow"):
        day_text = _TEXT[day][language]
    elif when is None:
        day_text = _TEXT["on_weekday"][language].format(day=_WEEKDAY_NAMES[language][WEEKDAYS.index(day)])
    else:
        month = _MONTH_NAMES[language][when.month - 1]
        day_text = _TEXT["on_date"][language].format(d=when.day, month=month)
    if not windows:
        text = _TEXT["hours_closed"][language].format(day=day_text)
        header = {"status": "VERIFIED", "hours_claims": [{"day": day, "state": "CLOSED"}]}
        return Rendered("HOURS_DAY", text, header)
    spoken = _TEXT["window_join"][language].join(
        _TEXT["window"][language].format(
            open=_clock_words(start, language), close=_clock_words(end, language)
        )
        for start, end in windows
    )
    text = _TEXT["hours_open"][language].format(day=day_text, windows=spoken)
    claims = [{"day": day, "open": start, "close": end} for start, end in windows]
    return Rendered("HOURS_DAY", text, {"status": "VERIFIED", "hours_claims": claims})


def _open_now(data: TemplateData, context: VerifyContext) -> list[Rendered]:
    language = context.language
    now = context.now_ist.astimezone(IST)
    clock = now.strftime("%H:%M")
    today_windows = data.maps.windows_for(now.date())
    for start, end in today_windows:
        if start <= clock < end:
            text = _TEXT["open_now"][language].format(close=_clock_words(end, language))
            header = {"status": "VERIFIED", "hours_claims": [{"day": "today", "close": end, "state": "OPEN"}]}
            return [Rendered("OPEN_NOW", text, header)]
    closed = Rendered(
        "OPEN_NOW",
        _TEXT["closed_now"][language],
        {"status": "VERIFIED", "hours_claims": [{"day": "today", "state": "CLOSED"}]},
    )
    # Say when we next open: later today, tomorrow, or the first open day in the coming week.
    if any(start > clock for start, _ in today_windows):
        return [closed, _hours_sentence("today", now.date(), data, language)]
    for ahead in range(1, 8):
        when = now.date() + timedelta(days=ahead)
        if data.maps.windows_for(when):
            day = "tomorrow" if ahead == 1 else when.isoformat()
            return [closed, _hours_sentence(day, when, data, language)]
    return [closed]


def _clock_words(clock: str, language: str) -> str:
    hour, minute = int(clock[:2]), int(clock[3:])
    hour12 = hour % 12 or 12
    spoken = f"{hour12}:{minute:02d}" if minute else str(hour12)
    if language == "en-IN":
        return f"{spoken} {'AM' if hour < 12 else 'PM'}"
    parts = _DAY_PARTS[language]
    part = (
        parts[3] if hour < 5 or hour >= 19 else parts[0] if hour < 12 else parts[1] if hour < 16 else parts[2]
    )
    if language == "hi-IN":
        return f"{part} {spoken} बजे"
    if minute:
        return f"{part} {spoken}"
    return f"{part} {spoken} గంట" if hour12 == 1 else f"{part} {spoken} గంటల"


def _duration_words(minutes: int, language: str, form: str = "") -> str:
    """A duration in minutes or whole hours. `form` is "" or "within_"."""
    if minutes == 60:
        return _TEXT[f"{form}one_hour"][language]
    if minutes > 60 and minutes % 60 == 0:
        return _TEXT[f"{form}hours"][language].format(n=minutes // 60)
    return _TEXT[f"{form}minutes"][language].format(n=minutes)


def _spoken_phone(phone: str) -> str:
    """Digits one at a time, so the voice reads a phone number and not a quantity."""
    digits = [character for character in phone if character.isdigit()]
    if phone.startswith("+91") and len(digits) == 12:
        digits = digits[2:]
    return " ".join(digits)


# ---------------------------------------------------------------------------
# Speaking: templates and free text, each checked before it is spoken
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Spoken:
    """What reaches the caller for one segment of a turn.

    `escalated` is true when the safe script was spoken instead of what was asked for.
    `reason` then says why, for the call log and the lead sent to the owner.
    """

    clauses: tuple[str, ...]
    kind: str  # "TEMPLATE", "FREE_TEXT" or "ESCALATION"
    escalated: bool = False
    reason: str | None = None
    template: str | None = None


def _escalate(
    data: TemplateData,
    session: SessionFacts,
    context: VerifyContext,
    reason: str,
    *,
    escalation_index: int = 0,
) -> Spoken:
    if escalation_index >= 1:
        spoken_language = context.language if context.language in LANGUAGES else "en-IN"
        key = "escalation_followup_1" if escalation_index % 2 == 1 else "escalation_followup_2"
        script = Rendered(
            "ESCALATION",
            _TEXT[key][spoken_language],
            {"status": "ESCALATE", "escalation": True},
        )
    else:
        script = escalation(data, context.language)
    # The promise is checked like any other number. If it fails, the caller hears the plain script.
    if not verify(script.header_line, script.text, data.maps, session, context).passed:
        script = last_resort(context.language)
    return Spoken((script.text,), "ESCALATION", True, reason, "ESCALATION")


def speak_answer(
    selection: Mapping[str, Any],
    data: TemplateData,
    session: SessionFacts,
    context: VerifyContext,
    *,
    escalation_index: int = 0,
) -> Spoken:
    """Render the model's template choice and verify it against what the caller asked."""
    try:
        rendered = render(selection, data, context)
    except _CannotAnswer as error:
        return _escalate(data, session, context, f"NO_TEMPLATE: {error}", escalation_index=escalation_index)
    if rendered[0].header.get("status") == "ESCALATE":
        return _escalate(data, session, context, "MODEL_CHOSE_ESCALATION", escalation_index=escalation_index)
    asked_other = _asked_about_another_item(selection, data, context)
    if asked_other is not None:
        return _escalate(
            data,
            session,
            context,
            f"TEMPLATE_ANSWERS_ANOTHER_ITEM: asked {asked_other}",
            escalation_index=escalation_index,
        )
    for part in rendered:
        result = verify(part.header_line, part.text, data.maps, session, context)
        if not result.passed:
            return _escalate(
                data,
                session,
                context,
                f"TEMPLATE_{result.outcome}: {result.detail}",
                escalation_index=escalation_index,
            )
    return Spoken(tuple(part.text for part in rendered), "TEMPLATE", template=rendered[0].template)


def _asked_about_another_item(
    selection: Mapping[str, Any], data: TemplateData, context: VerifyContext
) -> str | None:
    """Attack 1: the caller named an item and the model answered with a different one.

    The template names its own item, so its sentence is true either way. It still has to be
    the answer to the question. An add-on and its parent count as the same subject, and so
    does an item from the last few turns (SC-256). A caller who names no item is not checked.
    """
    chosen = selection.get("item_id")
    if not isinstance(chosen, str):
        return None
    asked = {mention.item_id for mention in data.maps.match_items(tokenize(context.caller_last_turn))}
    if not asked or chosen in asked or chosen in (context.recent_item_ids or ()):
        return None
    parents = data.maps.addon_parents
    related = {parents.get(chosen), *(addon for addon, parent in parents.items() if parent == chosen)}
    if asked & related:
        return None
    return ", ".join(sorted(asked))


def check_free_text(
    clause: str, data: TemplateData, session: SessionFacts, context: VerifyContext
) -> VerifyResult:
    """Fail-closed presence check on the model's own words (FR-41).

    Any number, in digits or in words in any launch language, and any policy or opening-hours
    word blocks the clause, whatever the clause says about it. A clause that passes is then
    verified as before, with a header that declares no claims.
    """
    tokens = tokenize(clause)
    for token in tokens:
        if token.kind == TOKEN_NUMBER or any(character.isdigit() for character in token.text):
            return _blocked(BlockReason.BLOCKED_ORPHAN_NUMBER, (token.start, token.end), "FREE_TEXT_NUMBER")
    numbers = find_numbers(clause, tokens=tokens, language=context.language, price_context=True)
    if numbers:
        first = numbers[0]
        return _blocked(BlockReason.BLOCKED_ORPHAN_NUMBER, (first.start, first.end), "FREE_TEXT_NUMBER")
    mentions = find_restricted_mentions(tokens, clause)
    if mentions:
        return _blocked(
            BlockReason.BLOCKED_POLICY, (mentions[0].start, mentions[0].end), "FREE_TEXT_POLICY_WORD"
        )
    token_norms = {token.norm for token in tokens}
    for group in _policy_topic_groups(data):
        if all(word in token_norms for word in group):
            first_tok = next(token for token in tokens if token.norm in group)
            return _blocked(
                BlockReason.BLOCKED_POLICY,
                (first_tok.start, first_tok.end),
                "FREE_TEXT_POLICY_WORD",
            )
    if find_hours_statements(tokens, clause, segment_ids(tokens), numbers):
        return _blocked(BlockReason.BLOCKED_HOURS, (0, len(clause)), "FREE_TEXT_HOURS")
    day_part = time_of_day_span(tokens)
    if day_part is not None:
        return _blocked(BlockReason.BLOCKED_HOURS, day_part, "FREE_TEXT_HOURS")
    return verify(_BARE_HEADER, clause, data.maps, session, context)


def _digit_runs(text: str) -> list[tuple[str, int, int]]:
    """Each run of digits in ``text`` as ASCII digits with its span, whatever script wrote them."""
    runs: list[tuple[str, int, int]] = []
    digits: list[str] = []
    start = 0
    for index, character in enumerate(text):
        if character.isdecimal():
            if not digits:
                start = index
            digits.append(str(unicodedata.decimal(character)))
        elif digits:
            runs.append(("".join(digits), start, index))
            digits = []
    if digits:
        runs.append(("".join(digits), start, len(text)))
    return runs


def check_tool_speech(
    clause: str, tool_values: Sequence[str], data: TemplateData, context: VerifyContext
) -> VerifyResult:
    """Whether a sentence built from a business's live tool may be spoken.

    A tool reports live data from the business's own system (an order's status, a booking slot),
    so its numbers cannot be looked up in the fact list. They are held to the tool's reply
    instead: every number in the sentence must appear in ``tool_values``, the values the tool
    sent back, so neither a response template nor the formatter can add one. A policy word, a
    policy topic or an opening-hours statement blocks the sentence as it does in the model's own
    words: those are spoken only from the fact list's templates, whatever a tool says.
    """
    sent_back = {run for value in tool_values for run, _, _ in _digit_runs(value)}
    for run, start, end in _digit_runs(clause):
        if run not in sent_back:
            return _blocked(BlockReason.BLOCKED_ORPHAN_NUMBER, (start, end), "TOOL_NUMBER_NOT_IN_REPLY")
    tokens = tokenize(clause)
    mentions = find_restricted_mentions(tokens, clause)
    if mentions:
        return _blocked(BlockReason.BLOCKED_POLICY, (mentions[0].start, mentions[0].end), "TOOL_POLICY_WORD")
    token_norms = {token.norm for token in tokens}
    for group in _policy_topic_groups(data):
        if all(word in token_norms for word in group):
            first_tok = next(token for token in tokens if token.norm in group)
            return _blocked(BlockReason.BLOCKED_POLICY, (first_tok.start, first_tok.end), "TOOL_POLICY_WORD")
    numbers = find_numbers(clause, tokens=tokens, language=context.language, price_context=True)
    if find_hours_statements(tokens, clause, segment_ids(tokens), numbers):
        return _blocked(BlockReason.BLOCKED_HOURS, (0, len(clause)), "TOOL_HOURS_STATEMENT")
    return VerifyResult(True)


def ends_sentence(text: str) -> bool:
    """Whether the model's words end their sentence, as they must before a template."""
    return text.strip().endswith(_SENTENCE_END)


def speak_safe_script(
    data: TemplateData,
    session: SessionFacts,
    context: VerifyContext,
    reason: str,
    *,
    escalation_index: int = 0,
) -> Spoken:
    """The safe script alone, for a turn that has no model output to check (a vendor failure)."""
    return _escalate(data, session, context, reason, escalation_index=escalation_index)


def _blocked(reason: BlockReason, span: tuple[int, int], detail: str) -> VerifyResult:
    return VerifyResult(False, reason, span, detail, None, True)


def _policy_topic_groups(data: TemplateData) -> tuple[tuple[str, ...], ...]:
    groups: list[tuple[str, ...]] = []
    for key, value in data.document["policy_claim_map"].items():
        if key == "max_discount_pct" or key.endswith("_details"):
            continue
        parts = key.split("_")
        if ("home" in parts and "visit" in parts) or any(sub in key for sub in _RESTRICTED_KEY_SUBSTRINGS):
            continue
        if isinstance(value, bool) or value == UNSPECIFIED:
            words = tuple(
                dict.fromkeys(
                    word
                    for word in parts
                    if (len(word) >= 4 or word in _SHORT_TOPIC_WORDS) and word not in _GENERIC_KEY_WORDS
                )
            )
            if words:
                groups.append(words)
    return tuple(groups)


@dataclass(frozen=True)
class Turn:
    """The checked result of one model turn, in speaking order."""

    spoken: tuple[Spoken, ...]
    escalated: bool
    reasons: tuple[str, ...] = field(default=())

    @property
    def text(self) -> str:
        return " ".join(clause for part in self.spoken for clause in part.clauses)


def speak_turn(
    segments: Sequence[Mapping[str, Any]],
    data: TemplateData,
    session: SessionFacts,
    context: VerifyContext,
    *,
    escalation_index: int = 0,
) -> Turn:
    """Check a turn segment by segment, in order, so it can be spoken as it is produced.

    A segment is `{"say": "..."}` for the model's own words, or an answer selection. The first
    segment that cannot be spoken is replaced by the safe script and the turn ends there:
    what was already spoken stays, and nothing after it is spoken.

    The model's words before a template must end their sentence. A template is a whole sentence,
    so nothing the model says can attach itself to one, as "not" or "also" would.
    """
    spoken: list[Spoken] = []
    for index, segment in enumerate(segments):
        if isinstance(segment, Mapping) and set(segment) == {"say"} and isinstance(segment["say"], str):
            clause = segment["say"].strip()
            following = segments[index + 1] if index + 1 < len(segments) else None
            before_template = isinstance(following, Mapping) and "say" not in following
            if not clause:
                continue
            if before_template and not clause.endswith(_SENTENCE_END):
                part = _escalate(
                    data,
                    session,
                    context,
                    "FREE_TEXT_RUNS_INTO_TEMPLATE",
                    escalation_index=escalation_index,
                )
            else:
                result = check_free_text(clause, data, session, context)
                if result.passed:
                    part = Spoken((clause,), "FREE_TEXT")
                else:
                    part = _escalate(
                        data,
                        session,
                        context,
                        f"{result.outcome}: {result.detail}",
                        escalation_index=escalation_index,
                    )
        elif isinstance(segment, Mapping) and "say" not in segment:
            part = speak_answer(segment, data, session, context, escalation_index=escalation_index)
        else:
            part = _escalate(data, session, context, "BAD_SEGMENT", escalation_index=escalation_index)
        spoken.append(part)
        if part.escalated:
            break
    reasons = tuple(part.reason for part in spoken if part.reason is not None)
    return Turn(tuple(spoken), any(part.escalated for part in spoken), reasons)


def language_gaps(data: TemplateData, languages: Sequence[str]) -> list[str]:
    """Owner-written sentences that are missing for a language. The loader reports these."""
    gaps: list[str] = []
    for language in languages:
        if data.fact(refusal_fact(language), "TEXT") is None:
            gaps.append(f"discount refusal line in {language}")
        for key, value in data.document["policy_claim_map"].items():
            if isinstance(value, bool) and data.fact(policy_answer_fact(key, language), "TEXT") is None:
                gaps.append(f"policy answer for {key} in {language}")
    return gaps


def now_ist() -> datetime:
    """The current time in India, for callers that build a VerifyContext."""
    return datetime.now(IST)
