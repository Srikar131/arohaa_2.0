"""Zero-Guess verifier: the deterministic check between the LLM and the speaker.

``verify`` takes the LLM's 1-line JSON control header and one spoken clause and
decides whether the clause may be sent to TTS (Doc 03 section 4, SC-029 to SC-038,
SC-143). It uses only in-memory maps loaded at call start (SC-035): no network or
disk access once ``CompiledMaps`` and ``SessionFacts`` exist. It has no
third-party dependencies at run time.

The contract is fail-closed. Anything the verifier cannot positively bind to the
header, the compiled maps and typed session facts is blocked with a
machine-readable reason and the offending span.
"""

from __future__ import annotations

import itertools
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from fractions import Fraction
from functools import lru_cache
from typing import Any, TypeGuard

from .number_normalizer import (
    TOKEN_NUMBER,
    TOKEN_SYMBOL,
    NumberExpression,
    NumberKind,
    Token,
    find_numbers,
    has_duration_cue,
    has_price_cue,
    is_number_word,
    is_time_of_day_word,
    is_time_unit,
    normalize_word,
    tokenize,
)
from .restricted_lexicon import (
    AnswerForm,
    AnswerStance,
    HoursStatement,
    ItemNameIndex,
    LocationClaim,
    Polarity,
    RestrictedCategory,
    RestrictedMention,
    answer_form,
    answer_stance,
    asserts_availability,
    find_full_day_claim,
    find_hours_statements,
    find_location_claims,
    find_restricted_mentions,
    has_callback_cue,
    immediate_timing_span,
    item_has_additive_word,
    place_skeleton,
    polarity_of,
    qualifier_attached,
    segment_ids,
    time_of_day_span,
)

__all__ = [
    "BlockReason",
    "CompiledMaps",
    "CompiledMapsError",
    "SessionFacts",
    "VerifyContext",
    "VerifyResult",
    "verify",
]

MAX_HEADER_BYTES = 512
MAX_CLAUSE_CHARS = 4096
# A promise to call back "right away" holds only when the SLA is this short (SC-250).
IMMEDIATE_CALLBACK_MAX_MINUTES = 5
IST = timezone(timedelta(hours=5, minutes=30))


class BlockReason(StrEnum):
    """Machine-readable reasons a clause is blocked."""

    BLOCKED_PRICE = "BLOCKED_PRICE"
    BLOCKED_ORPHAN_NUMBER = "BLOCKED_ORPHAN_NUMBER"
    BLOCKED_POLICY = "BLOCKED_POLICY"
    BLOCKED_HOURS = "BLOCKED_HOURS"
    BLOCKED_HEADER_INVALID = "BLOCKED_HEADER_INVALID"


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """The verdict for one clause.

    ``span`` is a ``(start, end)`` character range in the clause, or ``None``
    when the fault is in the header. ``escalate`` is true when the turn must go
    to the safe escalation path: on every block (Doc 03:139) and when a passed
    turn carries status ``ESCALATE`` or ``escalation: true``.
    """

    passed: bool
    reason: BlockReason | None = None
    span: tuple[int, int] | None = None
    detail: str | None = None
    text: str | None = None
    escalate: bool = False

    @property
    def outcome(self) -> str:
        """The value for ``TurnCompleted.verifier_outcome`` in call-events.v1."""
        if self.reason is not None:
            return self.reason.value
        return "ESCALATED" if self.escalate else "PASSED"


_PASS = VerifyResult(True)
_PASS_ESCALATE = VerifyResult(True, escalate=True)


def _block(
    reason: BlockReason, span: tuple[int, int] | None, detail: str, text: str | None = None
) -> VerifyResult:
    return VerifyResult(False, reason, span, detail, text, True)


# ---------------------------------------------------------------------------
# Contract patterns (control-header.v2, compiled-maps.v2, common.v1)
# ---------------------------------------------------------------------------

_ITEM_ID_RE = re.compile(r"[A-Z][A-Z0-9_]{2,39}")
_POLICY_KEY_RE = re.compile(r"[a-z][a-z0-9_]{2,63}")
_FACT_KEY_RE = re.compile(
    r"SESSION\.[a-z][a-z0-9_]{0,63}|TOOL\.[a-z][a-z0-9_]{0,63}\.[a-z][a-z0-9_]{0,63}|FACT\.[a-z][a-z0-9_]{0,63}"
)
_CLOCK_RE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_DAY_RE = re.compile(r"mon|tue|wed|thu|fri|sat|sun|today|tomorrow|[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

_POLICY_UNSPECIFIED = "UNSPECIFIED_ESCALATE"
# A policy_claim_map value: true, false, UNSPECIFIED_ESCALATE, a limit or free text.
_PolicyValue = bool | int | str
_HEADER_KEYS = frozenset(
    (
        "status",
        "item_price_claims",
        "duration_claims",
        "policy_claims",
        "hours_claims",
        "fact_claims",
        "discount_claims",
        "escalation",
    )
)
_BARGAINING_POLICIES = frozenset(("ZERO_DISCOUNT", "ALLOW_UP_TO_X_PCT"))
# Reserved fact_map keys and the fact type each must have (SC-223).
_RESERVED_FACT_TYPES = {
    "FACT.address": "ADDRESS",
    "FACT.callback_sla_minutes": "DURATION_MINUTES",
    "FACT.business_phone": "PHONE",
}
_FACT_TYPES = frozenset(
    (
        "CURRENCY_INR",
        "DURATION_MINUTES",
        "CLOCK_TIME",
        "DATE",
        "ADDRESS",
        "PHONE",
        "IDENTIFIER",
        "COUNT",
        "TEXT",
    )
)
_WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


# ---------------------------------------------------------------------------
# Header parsing
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _ItemPriceClaim:
    item_id: str
    quoted_inr: tuple[int, ...]
    qualifier: str | None


@dataclass(frozen=True, slots=True)
class _HoursClaim:
    day: str
    open: str | None
    close: str | None
    state: str | None


@dataclass(frozen=True, slots=True)
class _ControlHeader:
    status: str
    item_price_claims: tuple[_ItemPriceClaim, ...]
    duration_claims: tuple[tuple[str, int], ...]
    policy_claims: tuple[tuple[str, Any], ...]
    hours_claims: tuple[_HoursClaim, ...]
    fact_claims: tuple[str, ...]
    discount_claims: tuple[tuple[str | None, int], ...]
    escalation: bool


class _HeaderError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _duplicate_key_guard(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise _HeaderError("DUPLICATE_KEY")
        seen[key] = value
    return seen


def _reject_constant(name: str) -> Any:
    raise _HeaderError("NON_FINITE_NUMBER")


def _is_plain_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_header_object(obj: Any) -> None:
    """Strict hand-written validator mirroring control-header.v2.json.

    Kept in step with the contract by a differential test against the real
    schema (tests/test_header_contract.py).
    """
    if not isinstance(obj, dict):
        raise _HeaderError("HEADER_NOT_OBJECT")
    unknown = obj.keys() - _HEADER_KEYS
    if unknown:
        raise _HeaderError("UNKNOWN_FIELD")
    status = obj.get("status")
    if status not in ("VERIFIED", "ESCALATE"):
        raise _HeaderError("BAD_STATUS")

    if "item_price_claims" in obj:
        claims = obj["item_price_claims"]
        if not isinstance(claims, list) or not claims:
            raise _HeaderError("BAD_ITEM_PRICE_CLAIMS")
        for claim in claims:
            if not isinstance(claim, dict) or claim.keys() - {"item_id", "quoted_inr", "qualifier"}:
                raise _HeaderError("BAD_ITEM_PRICE_CLAIMS")
            item_id = claim.get("item_id")
            quoted = claim.get("quoted_inr")
            if not isinstance(item_id, str) or not (
                _ITEM_ID_RE.fullmatch(item_id) or _FACT_KEY_RE.fullmatch(item_id)
            ):
                raise _HeaderError("BAD_ITEM_ID")
            if not isinstance(quoted, list) or not 1 <= len(quoted) <= 4:
                raise _HeaderError("BAD_QUOTED_INR")
            for amount in quoted:
                if not _is_plain_int(amount) or amount < 0:
                    raise _HeaderError("BAD_QUOTED_INR")
            if "qualifier" in claim and claim["qualifier"] not in ("FROM", "UP_TO"):
                raise _HeaderError("BAD_QUALIFIER")

    if "duration_claims" in obj:
        claims = obj["duration_claims"]
        if not isinstance(claims, list) or not claims:
            raise _HeaderError("BAD_DURATION_CLAIMS")
        for claim in claims:
            if not isinstance(claim, dict) or claim.keys() - {"item_id", "quoted_mins"}:
                raise _HeaderError("BAD_DURATION_CLAIMS")
            item_id = claim.get("item_id")
            minutes = claim.get("quoted_mins")
            if not isinstance(item_id, str) or not _ITEM_ID_RE.fullmatch(item_id):
                raise _HeaderError("BAD_ITEM_ID")
            if not _is_plain_int(minutes) or minutes < 1:
                raise _HeaderError("BAD_QUOTED_MINS")

    if "policy_claims" in obj:
        claims = obj["policy_claims"]
        if not isinstance(claims, dict) or not claims:
            raise _HeaderError("BAD_POLICY_CLAIMS")
        for key, value in claims.items():
            if not _POLICY_KEY_RE.fullmatch(key):
                raise _HeaderError("BAD_POLICY_KEY")
            if not isinstance(value, bool) and value != _POLICY_UNSPECIFIED:
                raise _HeaderError("BAD_POLICY_VALUE")

    if "hours_claims" in obj:
        claims = obj["hours_claims"]
        if not isinstance(claims, list) or not claims:
            raise _HeaderError("BAD_HOURS_CLAIMS")
        for claim in claims:
            if not isinstance(claim, dict) or claim.keys() - {"day", "open", "close", "state"}:
                raise _HeaderError("BAD_HOURS_CLAIMS")
            day = claim.get("day")
            if not isinstance(day, str) or not _DAY_RE.fullmatch(day):
                raise _HeaderError("BAD_HOURS_DAY")
            for field_name in ("open", "close"):
                if field_name in claim:
                    value = claim[field_name]
                    if not isinstance(value, str) or not _CLOCK_RE.fullmatch(value):
                        raise _HeaderError("BAD_HOURS_TIME")
            if "state" in claim and claim["state"] not in ("OPEN", "CLOSED"):
                raise _HeaderError("BAD_HOURS_STATE")

    if "fact_claims" in obj:
        claims = obj["fact_claims"]
        if not isinstance(claims, list) or not claims:
            raise _HeaderError("BAD_FACT_CLAIMS")
        for key in claims:
            if not isinstance(key, str) or not _FACT_KEY_RE.fullmatch(key):
                raise _HeaderError("BAD_FACT_KEY")
        if len(set(claims)) != len(claims):
            raise _HeaderError("DUPLICATE_FACT_CLAIM")

    if "discount_claims" in obj:
        claims = obj["discount_claims"]
        if not isinstance(claims, list) or not claims:
            raise _HeaderError("BAD_DISCOUNT_CLAIMS")
        for claim in claims:
            if not isinstance(claim, dict) or claim.keys() - {"item_id", "quoted_pct"}:
                raise _HeaderError("BAD_DISCOUNT_CLAIMS")
            percent = claim.get("quoted_pct")
            if not _is_plain_int(percent) or not 1 <= percent <= 100:
                raise _HeaderError("BAD_QUOTED_PCT")
            if "item_id" in claim:
                item_id = claim["item_id"]
                if not isinstance(item_id, str) or not _ITEM_ID_RE.fullmatch(item_id):
                    raise _HeaderError("BAD_ITEM_ID")

    if "escalation" in obj and not isinstance(obj["escalation"], bool):
        raise _HeaderError("BAD_ESCALATION")


def _header_from_object(obj: dict[str, Any]) -> _ControlHeader:
    price_claims = tuple(
        _ItemPriceClaim(claim["item_id"], tuple(claim["quoted_inr"]), claim.get("qualifier"))
        for claim in obj.get("item_price_claims", ())
    )
    duration_claims = tuple(
        (claim["item_id"], claim["quoted_mins"]) for claim in obj.get("duration_claims", ())
    )
    policy_claims = tuple(obj.get("policy_claims", {}).items())
    hours_claims = tuple(
        _HoursClaim(claim["day"], claim.get("open"), claim.get("close"), claim.get("state"))
        for claim in obj.get("hours_claims", ())
    )
    discount_claims = tuple(
        (claim.get("item_id"), claim["quoted_pct"]) for claim in obj.get("discount_claims", ())
    )
    return _ControlHeader(
        obj["status"],
        price_claims,
        duration_claims,
        policy_claims,
        hours_claims,
        tuple(obj.get("fact_claims", ())),
        discount_claims,
        bool(obj.get("escalation", False)),
    )


@lru_cache(maxsize=2048)
def _parse_header(header_line: str) -> _ControlHeader | str:
    """Parse and validate a header line. Returns the header or an error code."""
    body = header_line
    if body.endswith("\n"):
        body = body[:-1]
        if body.endswith("\r"):
            body = body[:-1]
    if not body.strip():
        return "EMPTY_HEADER"
    try:
        size = len(body.encode("utf-8")) + 1
    except UnicodeEncodeError:
        return "INVALID_UNICODE"
    if size > MAX_HEADER_BYTES:
        return "HEADER_TOO_LONG"
    if "\n" in body or "\r" in body:
        return "HEADER_NOT_ONE_LINE"
    try:
        obj = json.loads(body, object_pairs_hook=_duplicate_key_guard, parse_constant=_reject_constant)
    except _HeaderError as error:
        return error.code
    except (ValueError, RecursionError):
        return "INVALID_JSON"
    try:
        _validate_header_object(obj)
    except _HeaderError as error:
        return error.code
    return _header_from_object(obj)


# ---------------------------------------------------------------------------
# Compiled maps
# ---------------------------------------------------------------------------


class CompiledMapsError(ValueError):
    """Raised when a compiled-map snapshot violates the contract."""


@dataclass(frozen=True, slots=True)
class _EntityPrice:
    price_type: str
    exact: int | None
    minimum: int | None
    maximum: int | None
    extra: Mapping[str, int]
    duration_mins: int | None
    negotiable: bool

    @property
    def prices(self) -> frozenset[int]:
        """Every value a header claim may cite for this item: its own and its add-ons'."""
        values = set(self.extra.values())
        values.update(self.own_prices)
        return frozenset(values)

    @property
    def own_prices(self) -> frozenset[int]:
        """The item's own price or range bounds, without its add-ons (SC-247, SC-064)."""
        values: set[int] = set()
        if self.exact is not None:
            values.add(self.exact)
        if self.minimum is not None:
            values.add(self.minimum)
        if self.maximum is not None:
            values.add(self.maximum)
        return frozenset(values)


@dataclass(frozen=True, slots=True)
class _AddressUnit:
    """One number in an address, in order: "8-2-293/82/a" labelled as a door number."""

    text: str
    digits: str
    label: str | None


@dataclass(frozen=True, slots=True)
class _IndexedFact:
    fact_type: str
    ints: frozenset[int]
    strings: tuple[str, ...]
    digit_runs: frozenset[str]
    clock_times: frozenset[str]
    iso_dates: frozenset[str]
    phones: frozenset[str]
    address_units: tuple[_AddressUnit, ...] = ()
    address_words: frozenset[str] = frozenset()


_DIGITS_RE = re.compile(r"\d+")


def _ascii_digits(text: str) -> str:
    return "".join(str(int(ch)) if ch.isdecimal() else ch for ch in text)


def _national_phone(digits: str) -> str:
    """Reduce a phone digit string to its national form."""
    digits = "".join(ch for ch in digits if ch.isdigit())
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


# Words that label an address number. The label is the type of the number: a number
# after one of these is an address number, and only an address can vouch for it.
_ADDRESS_LABEL_WORDS: dict[str, str] = {}
for _label, _label_words in {
    "premises": (
        "door",
        "dno",
        "plot",
        "flat",
        "house",
        "hno",
        "h",
        "d",
        "shop",
        "site",
        "survey",
        "ప్లాట్",
        "ఫ్లాట్",
        "డోర్",
        "ఇల్లు",
        "ఇంటి",
        "प्लॉट",
        "प्लाट",
        "फ्लैट",
        "मकान",
        "घर",
        "दुकान",
        "डोर",
    ),
    "road": ("road", "rd", "street", "st", "lane", "cross", "main", "రోడ్", "వీధి", "रोड", "गली", "सड़क"),
    "pin": ("pin", "pincode", "zip", "zipcode", "పిన్", "పిన్కోడ్", "పిన్‌కోడ్", "पिन", "पिनकोड"),
    "area": ("block", "phase", "sector", "floor", "wing", "tower", "colony", "unit"),
}.items():
    for _word in _label_words:
        _ADDRESS_LABEL_WORDS[normalize_word(_word)] = _label
_ADDRESS_NUMBER_WORDS = frozenset(
    normalize_word(word) for word in ("no", "number", "num", "नंबर", "नं", "నంబర్", "నెంబర్", "code", "కోడ్", "कोड")
)
_ADDRESS_LABEL_SKIP = frozenset((".", ":", "#", "-"))
# Words that introduce an address phrase in a clause that also names an item (SC-282).
_LOCATION_CUE_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "at",
        "in",
        "near",
        "opposite",
        "behind",
        "beside",
        "located",
        "situated",
        "address",
        "पता",
        "एड्रेस",
        "అడ్రస్",
        "చిరునామా",
    )
)
_LOCATION_POSTPOSITION_WORDS = frozenset(
    normalize_word(word)
    for word in ("par", "pe", "mein", "paas", "पर", "में", "पास", "lo", "daggara", "vadda", "లో", "దగ్గర", "వద్ద")
)
_IDENTIFIER_CUE_WORDS = frozenset(
    normalize_word(word)
    for word in (
        "number",
        "no",
        "num",
        "id",
        "order",
        "token",
        "ticket",
        "booking",
        "reference",
        "ref",
        "code",
        "invoice",
        "receipt",
        "appointment",
        "नंबर",
        "ऑर्डर",
        "टोकन",
        "नं",
        "నంబర్",
        "నెంబర్",
        "ఆర్డర్",
        "టోకెన్",
    )
)


def _address_label_before(tokens: Sequence[Token], index: int) -> str | None:
    """The address label on a number, or None: "premises", "road", "pin", "area" or "generic"."""
    generic = False
    steps = 0
    j = index - 1
    while j >= 0 and steps < 4:
        token = tokens[j]
        if token.kind == TOKEN_SYMBOL:
            if token.text not in _ADDRESS_LABEL_SKIP:
                break
            j -= 1
            continue
        steps += 1
        if token.norm in _ADDRESS_NUMBER_WORDS:
            generic = True
            j -= 1
            continue
        label = _ADDRESS_LABEL_WORDS.get(token.norm)
        if label is not None:
            return label
        break
    return "generic" if generic else None


def _address_units_of(value: str) -> tuple[tuple[_AddressUnit, ...], frozenset[str]]:
    """Parse an address into its numbers, in order, and the words that name the place."""
    tokens = tokenize(value)
    units: list[_AddressUnit] = []
    words: set[str] = set()
    for index, token in enumerate(tokens):
        if token.kind == TOKEN_NUMBER:
            digits = "".join(ch for ch in token.norm if ch.isdigit())
            label = _address_label_before(tokens, index)
            if label is None and len(token.norm) == 6 and token.norm.isdigit():
                label = "pin"
            units.append(_AddressUnit(token.norm, digits, label))
        elif (
            token.kind == 0
            and len(token.norm) >= 2
            and token.norm not in _ADDRESS_LABEL_WORDS
            and token.norm not in _ADDRESS_NUMBER_WORDS
        ):
            # Labels are not places, and a one-consonant skeleton would match too much.
            skeleton = place_skeleton(token.norm)
            if len(skeleton) >= 2:
                words.add(skeleton)
    return tuple(units), frozenset(words)


def _index_fact(key: str, fact_type: Any, value: Any) -> _IndexedFact:
    if fact_type not in _FACT_TYPES:
        raise CompiledMapsError(f"{key}: unknown fact_type")
    raw_values: list[Any] = value if isinstance(value, list) else [value]
    if not raw_values:
        raise CompiledMapsError(f"{key}: empty value")
    ints: set[int] = set()
    strings: list[str] = []
    digit_runs: set[str] = set()
    clock_times: set[str] = set()
    iso_dates: set[str] = set()
    phones: set[str] = set()
    address_units: tuple[_AddressUnit, ...] = ()
    address_words: frozenset[str] = frozenset()
    for item in raw_values:
        if isinstance(item, bool) or not isinstance(item, (int, str)):
            raise CompiledMapsError(f"{key}: value must be an integer or string")
        if isinstance(item, str) and len(item) > 300:
            raise CompiledMapsError(f"{key}: value longer than 300 characters")
        if fact_type in ("CURRENCY_INR", "DURATION_MINUTES", "COUNT"):
            if not isinstance(item, int):
                if fact_type == "COUNT" and item.isdecimal():
                    item = int(item)
                else:
                    raise CompiledMapsError(f"{key}: value must be an integer")
            ints.add(item)
        else:
            text = str(item)
            strings.append(text)
            for run in _DIGITS_RE.findall(_ascii_digits(text)):
                digit_runs.add(run.lstrip("0") or "0")
            if fact_type == "ADDRESS":
                units, words = _address_units_of(text)
                address_units += units
                address_words |= words
            if fact_type == "CLOCK_TIME":
                if not _CLOCK_RE.fullmatch(text):
                    raise CompiledMapsError(f"{key}: bad clock time")
                clock_times.add(text)
            elif fact_type == "DATE":
                if not _ISO_DATE_RE.fullmatch(text):
                    raise CompiledMapsError(f"{key}: bad date")
                try:
                    date.fromisoformat(text)
                except ValueError as error:
                    raise CompiledMapsError(f"{key}: bad date") from error
                iso_dates.add(text)
            elif fact_type == "PHONE":
                phones.add(_national_phone(_ascii_digits(text)))
    return _IndexedFact(
        fact_type,
        frozenset(ints),
        tuple(strings),
        frozenset(digit_runs),
        frozenset(clock_times),
        frozenset(iso_dates),
        frozenset(phones),
        address_units,
        address_words,
    )


def _parse_windows(raw: Any, where: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, list):
        raise CompiledMapsError(f"{where}: windows must be a list")
    windows: list[tuple[str, str]] = []
    for pair in raw:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(v, str) and _CLOCK_RE.fullmatch(v) for v in pair)
        ):
            raise CompiledMapsError(f"{where}: bad window")
        if pair[0] >= pair[1]:
            raise CompiledMapsError(f"{where}: window must open before it closes")
        windows.append((pair[0], pair[1]))
    return tuple(windows)


@dataclass(frozen=True, slots=True)
class _ItemMention:
    item_id: str
    token_start: int
    token_end: int


_CATEGORY_KEY_MATCH: dict[RestrictedCategory, tuple[str, ...]] = {
    RestrictedCategory.PARKING: ("parking",),
    RestrictedCategory.INSURANCE: ("insurance", "cashless"),
    RestrictedCategory.DISCOUNT: ("discount",),
    RestrictedCategory.HOME_VISIT: ("home_visit",),
    RestrictedCategory.FREE: ("free",),
    RestrictedCategory.CREDIT_UDHAAR: ("credit", "udhaar"),
}


# Key words too general to name a policy topic in a caller's question (FR-31).
_POLICY_KEY_GENERIC_WORDS = frozenset(
    (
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
    )
)
_SHORT_BOOLEAN_TOPIC_WORDS = frozenset(
    {"cod", "gst", "kyc", "otp", "pin", "upi", "vip", "pet", "cab", "gym", "spa"}
)


def _boolean_key_topics(
    policy_map: Mapping[str, _PolicyValue],
    keys_by_category: Mapping[RestrictedCategory, tuple[str, ...]],
) -> dict[str, tuple[str, ...]]:
    """Topic words for each boolean key outside the six restricted categories (FR-31)."""
    restricted_keys = {key for keys in keys_by_category.values() for key in keys}
    topics: dict[str, tuple[str, ...]] = {}
    for key, value in policy_map.items():
        if key in restricted_keys or key == "max_discount_pct" or key.endswith("_details"):
            continue
        if not isinstance(value, bool) and value != _POLICY_UNSPECIFIED:
            continue
        words = tuple(
            dict.fromkeys(
                word
                for word in key.split("_")
                if (len(word) >= 4 or word in _SHORT_BOOLEAN_TOPIC_WORDS)
                and word not in _POLICY_KEY_GENERIC_WORDS
            )
        )
        if words:
            topics[key] = words
    return topics


def _key_matches_category(key: str, category: RestrictedCategory) -> bool:
    """Does a policy key concern this restricted topic?"""
    parts = key.split("_")
    if category is RestrictedCategory.FREE:
        return "free" in parts
    if category is RestrictedCategory.HOME_VISIT:
        return "home_visit" in key or ("home" in parts and "visit" in parts)
    if category is RestrictedCategory.CREDIT_UDHAAR and "emi" in parts:
        return True
    return any(token in key for token in _CATEGORY_KEY_MATCH[category])


class CompiledMaps:
    """In-memory snapshot of a tenant's compiled maps (compiled-maps.v2.json)."""

    __slots__ = (
        "_boolean_cache",
        "_boolean_topics",
        "_item_words",
        "_lexicon",
        "_named_cache",
        "_restricted_cache",
        "addon_parents",
        "addon_prices",
        "bargaining_policy",
        "discount_offered",
        "entity_prices",
        "fact_graph_id",
        "facts",
        "hours_overrides",
        "max_discount_pct",
        "policy_keys_by_category",
        "policy_map",
        "version_number",
        "weekly_hours",
    )

    fact_graph_id: str
    version_number: int
    bargaining_policy: str
    entity_prices: dict[str, _EntityPrice]
    addon_parents: dict[str, str]
    addon_prices: dict[str, int]
    max_discount_pct: int
    discount_offered: bool
    policy_map: dict[str, _PolicyValue]
    policy_keys_by_category: dict[RestrictedCategory, tuple[str, ...]]
    weekly_hours: dict[str, tuple[tuple[str, str], ...]]
    hours_overrides: dict[str, tuple[tuple[str, str], ...]]
    facts: dict[str, _IndexedFact]
    _lexicon: ItemNameIndex
    _item_words: dict[str, frozenset[str]]
    _named_cache: dict[str, frozenset[str]]
    _restricted_cache: dict[str, frozenset[RestrictedCategory]]
    _boolean_topics: dict[str, tuple[str, ...]]
    _boolean_cache: dict[str, tuple[str, ...]]

    def __init__(self) -> None:
        raise TypeError("use CompiledMaps.from_dict")

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> CompiledMaps:
        """Validate a compiled-maps.v2 document and build the verification indexes."""
        if not isinstance(raw, Mapping):
            raise CompiledMapsError("maps must be an object")
        required = (
            "fact_graph_id",
            "version_number",
            "bargaining_policy",
            "entity_price_map",
            "policy_claim_map",
            "hours_map",
            "fact_map",
            "item_lexicon",
        )
        for key in required:
            if key not in raw:
                raise CompiledMapsError(f"missing {key}")
        unknown = raw.keys() - set(required)
        if unknown:
            raise CompiledMapsError(f"unknown fields: {sorted(unknown)}")
        fact_graph_id = raw["fact_graph_id"]
        if not isinstance(fact_graph_id, str) or not _UUID_RE.fullmatch(fact_graph_id):
            raise CompiledMapsError("fact_graph_id must be a UUID")
        version = raw["version_number"]
        if not _is_plain_int(version) or version < 1:
            raise CompiledMapsError("version_number must be a positive integer")
        bargaining_policy = raw["bargaining_policy"]
        if bargaining_policy not in _BARGAINING_POLICIES:
            raise CompiledMapsError("bargaining_policy must be ZERO_DISCOUNT or ALLOW_UP_TO_X_PCT")

        self = object.__new__(cls)
        self.fact_graph_id = fact_graph_id
        self.version_number = version
        self.bargaining_policy = bargaining_policy

        entity_prices: dict[str, _EntityPrice] = {}
        addon_parents: dict[str, str] = {}
        addon_prices: dict[str, int] = {}
        for item_id, entry in _require_mapping(raw["entity_price_map"], "entity_price_map").items():
            if not _ITEM_ID_RE.fullmatch(item_id):
                raise CompiledMapsError(f"bad item id {item_id!r}")
            entity_prices[item_id] = _parse_entity(item_id, entry, addon_parents, addon_prices)
        self.entity_prices = entity_prices
        self.addon_parents = addon_parents
        self.addon_prices = addon_prices

        policy_map = dict(_require_mapping(raw["policy_claim_map"], "policy_claim_map"))
        for key in policy_map:
            if not _POLICY_KEY_RE.fullmatch(key):
                raise CompiledMapsError(f"bad policy key {key!r}")
        discount = policy_map.get("max_discount_pct", 0)
        if not _is_plain_int(discount) or not 0 <= discount <= 100:
            raise CompiledMapsError("max_discount_pct must be an integer from 0 to 100")
        policy_map["max_discount_pct"] = discount
        self.max_discount_pct = discount
        # The bargaining policy decides whether a discount can exist at all
        # (SC-220); max_discount_pct only bounds it. ZERO_DISCOUNT wins over any
        # stray non-zero limit.
        self.discount_offered = bargaining_policy == "ALLOW_UP_TO_X_PCT" and discount > 0
        for key, value in policy_map.items():
            if key == "max_discount_pct" or key.endswith("_details"):
                continue
            if not isinstance(value, bool) and value != _POLICY_UNSPECIFIED:
                raise CompiledMapsError(f"{key}: bad policy value")
        self.policy_map = policy_map
        self.policy_keys_by_category = {
            category: tuple(
                sorted(
                    key
                    for key in policy_map
                    if not key.endswith("_details") and _key_matches_category(key, category)
                )
            )
            for category in RestrictedCategory
        }

        hours = _require_mapping(raw["hours_map"], "hours_map")
        if hours.get("timezone") != "Asia/Kolkata":
            raise CompiledMapsError("hours_map.timezone must be Asia/Kolkata")
        weekly = _require_mapping(hours.get("weekly"), "hours_map.weekly")
        if set(weekly) != set(_WEEKDAY_NAMES):
            raise CompiledMapsError("hours_map.weekly must have all 7 days")
        self.weekly_hours = {day: _parse_windows(weekly[day], f"weekly.{day}") for day in _WEEKDAY_NAMES}
        overrides = _require_mapping(hours.get("overrides"), "hours_map.overrides")
        parsed_overrides: dict[str, tuple[tuple[str, str], ...]] = {}
        for day_key, windows in overrides.items():
            if not isinstance(day_key, str) or not _ISO_DATE_RE.fullmatch(day_key):
                raise CompiledMapsError(f"bad override date {day_key!r}")
            parsed_overrides[day_key] = _parse_windows(windows, f"overrides.{day_key}")
        self.hours_overrides = parsed_overrides

        facts: dict[str, _IndexedFact] = {}
        for key, fact in _require_mapping(raw["fact_map"], "fact_map").items():
            if not _FACT_KEY_RE.fullmatch(key):
                raise CompiledMapsError(f"bad fact key {key!r}")
            fact = _require_mapping(fact, key)
            if set(fact) != {"fact_type", "value"}:
                raise CompiledMapsError(f"{key}: fact must have fact_type and value")
            required_type = _RESERVED_FACT_TYPES.get(key)
            if required_type is not None and fact["fact_type"] != required_type:
                raise CompiledMapsError(f"{key} is reserved and must be {required_type}")
            facts[key] = _index_fact(key, fact["fact_type"], fact["value"])
        self.facts = facts

        lexicon = ItemNameIndex()
        item_words: dict[str, set[str]] = {}
        known_ids = set(entity_prices) | set(addon_prices)
        for item_id, phrases in _require_mapping(raw["item_lexicon"], "item_lexicon").items():
            if item_id not in known_ids:
                raise CompiledMapsError(f"item_lexicon names unknown item {item_id!r}")
            if not isinstance(phrases, list) or not phrases:
                raise CompiledMapsError(f"item_lexicon.{item_id} must be a non-empty list")
            for phrase in phrases:
                if not isinstance(phrase, str) or not 1 <= len(phrase) <= 80:
                    raise CompiledMapsError(f"item_lexicon.{item_id}: bad phrase")
                lexicon.add(phrase, item_id)
                item_words.setdefault(item_id, set()).update(
                    token.norm for token in tokenize(phrase) if token.kind == 0 and token.norm.isascii()
                )
        lexicon.finish()
        self._lexicon = lexicon
        self._item_words = {item_id: frozenset(words) for item_id, words in item_words.items()}
        self._named_cache = {}
        self._restricted_cache = {}
        self._boolean_cache = {}
        self._boolean_topics = _boolean_key_topics(policy_map, self.policy_keys_by_category)
        return self

    def match_items(self, tokens: Sequence[Token]) -> list[_ItemMention]:
        """Find catalog items named in the token stream, longest match first."""
        mentions: list[_ItemMention] = []
        i = 0
        n = len(tokens)
        while i < n:
            if tokens[i].kind == TOKEN_SYMBOL:
                i += 1
                continue
            hit = self._lexicon.match_at(tokens, i)
            if hit is None:
                i += 1
                continue
            end, payload = hit
            mentions.append(_ItemMention(str(payload), i, end))
            i = end
        return mentions

    def items_named_in(self, text: str) -> frozenset[str]:
        """Item ids named in a piece of text (the caller's last turn)."""
        if not text:
            return frozenset()
        cached = self._named_cache.get(text)
        if cached is not None:
            return cached
        named = frozenset(mention.item_id for mention in self.match_items(tokenize(text)))
        if len(self._named_cache) >= 256:
            self._named_cache.clear()
        self._named_cache[text] = named
        return named

    def restricted_terms_named_in(self, text: str) -> frozenset[RestrictedCategory]:
        """The restricted topics the caller's last turn names (SC-244)."""
        if not text:
            return frozenset()
        cached = self._restricted_cache.get(text)
        if cached is not None:
            return cached
        categories = frozenset(mention.category for mention in find_restricted_mentions(tokenize(text), text))
        if len(self._restricted_cache) >= 256:
            self._restricted_cache.clear()
        self._restricted_cache[text] = categories
        return categories

    def boolean_keys_named_in(self, text: str) -> tuple[str, ...]:
        """Boolean policy keys outside the six restricted topics named in the caller's words."""
        if not text or not self._boolean_topics:
            return ()
        cached = self._boolean_cache.get(text)
        if cached is not None:
            return cached
        words = {token.norm for token in tokenize(text) if token.kind == 0}
        named = tuple(
            key for key, topics in self._boolean_topics.items() if all(topic in words for topic in topics)
        )
        if len(self._boolean_cache) >= 256:
            self._boolean_cache.clear()
        self._boolean_cache[text] = named
        return named

    def item_name_words(self, item_id: str) -> frozenset[str]:
        """The Latin-script words of an item's names, for matching a policy key's subject."""
        return self._item_words.get(item_id, frozenset())

    def topic_words_of(self, key: str) -> frozenset[str]:
        """The words of a boolean policy key, as a caller or a denial would say them."""
        return frozenset(key.split("_"))

    def entity_of(self, item_id: str) -> _EntityPrice | None:
        """The catalog entry for an item, or for an add-on's parent item."""
        return self.entity_prices.get(self.addon_parents.get(item_id, item_id))

    def same_item_family(self, first: str, second: str) -> bool:
        """True if two ids are the same item, or an item and one of its add-ons."""
        return self.addon_parents.get(first, first) == self.addon_parents.get(second, second)

    def prices_of(self, item_id: str) -> frozenset[int] | None:
        """Every price an item or add-on holds, or None if the id is unknown."""
        entry = self.entity_prices.get(item_id)
        if entry is not None:
            return entry.prices
        addon_price = self.addon_prices.get(item_id)
        if addon_price is not None:
            return frozenset((addon_price,))
        return None

    def own_prices_of(self, item_id: str) -> frozenset[int] | None:
        """The price an item holds itself, without add-ons (SC-247), or None if unknown."""
        entry = self.entity_prices.get(item_id)
        if entry is not None:
            return entry.own_prices
        addon_price = self.addon_prices.get(item_id)
        if addon_price is not None:
            return frozenset((addon_price,))
        return None

    def windows_for(self, day: date) -> tuple[tuple[str, str], ...]:
        """Opening windows on a calendar date, honouring overrides."""
        override = self.hours_overrides.get(day.isoformat())
        if override is not None:
            return override
        return self.weekly_hours[_WEEKDAY_NAMES[day.weekday()]]


def _require_mapping(value: Any, where: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CompiledMapsError(f"{where} must be an object")
    return value


def _optional_whole_rupees(entry: Mapping[str, Any], field_name: str, item_id: str) -> int | None:
    if field_name not in entry:
        return None
    value = entry[field_name]
    if not _is_plain_int(value) or value < 0:
        raise CompiledMapsError(f"{item_id}.{field_name} must be whole rupees")
    return value


def _parse_entity(
    item_id: str, entry: Any, addon_parents: dict[str, str], addon_prices: dict[str, int]
) -> _EntityPrice:
    entry = _require_mapping(entry, item_id)
    allowed = {"price_type", "exact", "min", "max", "extra", "duration_mins", "negotiable"}
    if entry.keys() - allowed:
        raise CompiledMapsError(f"{item_id}: unknown fields")
    price_type = entry.get("price_type")
    if price_type not in ("FIXED", "RANGE_REQUIRES_INSPECTION"):
        raise CompiledMapsError(f"{item_id}: bad price_type")
    if not isinstance(entry.get("negotiable"), bool):
        raise CompiledMapsError(f"{item_id}: negotiable must be boolean")
    exact = _optional_whole_rupees(entry, "exact", item_id)
    minimum = _optional_whole_rupees(entry, "min", item_id)
    maximum = _optional_whole_rupees(entry, "max", item_id)
    if price_type == "FIXED" and (exact is None or minimum is not None or maximum is not None):
        raise CompiledMapsError(f"{item_id}: FIXED needs exact only")
    if price_type == "RANGE_REQUIRES_INSPECTION" and (
        exact is not None or minimum is None or maximum is None or minimum >= maximum
    ):
        raise CompiledMapsError(f"{item_id}: RANGE needs min below max and no exact")
    extra_raw = entry.get("extra", {})
    extra = dict(_require_mapping(extra_raw, f"{item_id}.extra"))
    for addon_id, price in extra.items():
        if not _ITEM_ID_RE.fullmatch(addon_id):
            raise CompiledMapsError(f"{item_id}: bad addon id {addon_id!r}")
        if not _is_plain_int(price) or price < 0:
            raise CompiledMapsError(f"{item_id}.extra.{addon_id} must be whole rupees")
        addon_parents[addon_id] = item_id
        addon_prices[addon_id] = price
    duration = entry.get("duration_mins")
    if duration is not None and (not _is_plain_int(duration) or duration < 1):
        raise CompiledMapsError(f"{item_id}.duration_mins must be a positive integer")
    return _EntityPrice(price_type, exact, minimum, maximum, extra, duration, entry["negotiable"])


# ---------------------------------------------------------------------------
# Session facts and context
# ---------------------------------------------------------------------------


class SessionFacts:
    """Per-call typed facts: ``SESSION.<name>`` and ``TOOL.<tool>.<field>`` (SC-003)."""

    __slots__ = ("caller_national", "facts")

    def __init__(
        self,
        facts: Mapping[str, Mapping[str, Any]] | None = None,
        caller_e164: str | None = None,
    ) -> None:
        self.facts: dict[str, _IndexedFact] = {}
        self.caller_national = _national_phone(caller_e164) if caller_e164 else None
        if facts:
            for key, fact in facts.items():
                self.add(key, fact)

    def add(self, key: str, fact: Mapping[str, Any]) -> None:
        """Add one typed fact, for example a tool result mid-call."""
        if not _FACT_KEY_RE.fullmatch(key) or key.startswith("FACT."):
            raise CompiledMapsError(f"bad session fact key {key!r}")
        fact = _require_mapping(fact, key)
        if set(fact) != {"fact_type", "value"}:
            raise CompiledMapsError(f"{key}: fact must have fact_type and value")
        self.facts[key] = _index_fact(key, fact["fact_type"], fact["value"])

    def get(self, key: str) -> _IndexedFact | None:
        return self.facts.get(key)


@dataclass(frozen=True, slots=True)
class VerifyContext:
    """What the verifier needs to know about the moment of speech.

    ``recent_item_ids`` are the items named in the last 3 caller and agent turns,
    supplied by the turn loop (SC-256). A bare price can bind to one of them. A
    missing value means no recent items, so a bare price fails closed.
    """

    caller_last_turn: str
    now_ist: datetime
    language: str  # "te-IN", "hi-IN" or "en-IN"
    recent_item_ids: Collection[str] | None = None


def _as_ist(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


# ---------------------------------------------------------------------------
# The verifier
# ---------------------------------------------------------------------------


def verify(
    header_line: str,
    clause: str,
    maps: CompiledMaps,
    session: SessionFacts,
    context: VerifyContext,
) -> VerifyResult:
    """Verify one spoken clause against the control header, maps and facts.

    Returns a passing result, or a block with a reason and offending span.
    """
    # Rule 1: the header.
    parsed = _parse_header(header_line)
    if isinstance(parsed, str):
        return _block(BlockReason.BLOCKED_HEADER_INVALID, None, parsed)
    header = parsed
    now = _as_ist(context.now_ist)

    if len(clause) > MAX_CLAUSE_CHARS:
        return _block(BlockReason.BLOCKED_ORPHAN_NUMBER, (0, len(clause)), "CLAUSE_TOO_LONG")

    # Header claims are checked first: a lying header fails even if its numbers
    # are never spoken in this clause.
    state = _HeaderClaims(header, maps, session, now)
    header_failure = state.check()
    if header_failure is not None:
        return header_failure

    tokens = tokenize(clause)
    segments = segment_ids(tokens)
    item_mentions = maps.match_items(tokens)
    # Item names and recognized restricted terms are matched already, so words
    # inside them are not number candidates (for example అరువు, or "zero cost").
    masked: set[int] = set()
    for mention in item_mentions:
        masked.update(range(mention.token_start, mention.token_end))
    # A restricted word inside a catalog item's own name ("Free Camp Screening")
    # is part of the name, not a policy claim.
    restricted = [
        term
        for term in find_restricted_mentions(tokens, clause)
        if not masked.intersection(range(term.token_start, term.token_end))
    ]
    for term in restricted:
        masked.update(range(term.token_start, term.token_end))
    # A locality word in the cited address is not a number, even if it spells one (SC-251).
    address_units: frozenset[str] = frozenset()
    address_facts = [fact for fact in state.fact_entries if fact.fact_type == "ADDRESS"]
    if address_facts:
        address_units = frozenset(
            unit.text for fact in address_facts for unit in fact.address_units if not unit.text.isdigit()
        )
        address_words: frozenset[str] = frozenset().union(*(fact.address_words for fact in address_facts))
        for index, token in enumerate(tokens):
            if (
                token.kind == 0
                and index not in masked
                and is_number_word(token.norm)
                and place_skeleton(token.norm) in address_words
            ):
                masked.add(index)
    callback_cue = has_callback_cue(tokens)
    has_item_or_price_cue = bool(item_mentions) or has_price_cue(tokens)
    numbers = find_numbers(
        clause,
        tokens=tokens,
        masked=masked,
        language=context.language,
        price_context=has_item_or_price_cue,
        address_units=address_units,
        idioms=not (callback_cue or has_duration_cue(tokens)),
    )
    statements = find_hours_statements(tokens, clause, segments, numbers)
    caller_items = maps.items_named_in(context.caller_last_turn)
    caller_terms = maps.restricted_terms_named_in(context.caller_last_turn)
    recent_items = frozenset(context.recent_item_ids or ())
    checker = _ClauseChecker(
        clause,
        tokens,
        segments,
        header,
        maps,
        session,
        state,
        item_mentions,
        numbers,
        restricted,
        statements,
        caller_items,
        caller_terms,
        maps.boolean_keys_named_in(context.caller_last_turn),
        recent_items,
        address_facts,
        callback_cue,
        now,
    )

    for check in (
        checker.check_numbers,
        checker.check_additive_items,
        checker.check_policy,
        checker.check_caller_policy,
        checker.check_hours_statements,
        checker.check_hours_spans,
        checker.check_full_day_claims,
        checker.check_callback_timing,
        checker.check_location_claims,
    ):
        result = check()
        if result is not None:
            return result

    if header.status == "ESCALATE" or header.escalation:
        return _PASS_ESCALATE
    return _PASS


class _HeaderClaims:
    """Validate header claims against the maps and hold derived lookups."""

    def __init__(
        self, header: _ControlHeader, maps: CompiledMaps, session: SessionFacts, now: datetime
    ) -> None:
        self.header = header
        self.maps = maps
        self.session = session
        self.now = now
        self.today = now.date()
        self.cited_price_items: dict[str, set[int]] = {}
        self.quoted_values: set[int] = set()
        self.duration_values: set[int] = set()
        self.hours_days: list[tuple[str, date | None]] = []
        self.declared_clocks: set[str] = set()
        # Clock times held by a cited fact, such as a booked slot, and not by the hours map.
        self.fact_clocks: set[str] = set()
        self.declared_dates: list[str] = []
        self.fact_entries: list[_IndexedFact] = []
        self.callback_minutes: set[int] = set()
        # Declared discount percentages and the items they were declared for
        # (None means the whole catalog).
        self.discount_percents: dict[int, list[str | None]] = {}

    def fact(self, key: str) -> _IndexedFact | None:
        if key.startswith("FACT."):
            return self.maps.facts.get(key)
        return self.session.get(key)

    def check(self) -> VerifyResult | None:
        return (
            self._check_price_claims()
            or self._check_duration_claims()
            or self._check_fact_claims()
            or self._check_policy_claims()
            or self._check_discount_claims()
            or self._check_hours_claims()
        )

    def _check_price_claims(self) -> VerifyResult | None:
        maps = self.maps
        for claim in self.header.item_price_claims:
            item_id = claim.item_id
            quoted = claim.quoted_inr
            if item_id.startswith(("SESSION.", "TOOL.", "FACT.")):
                fact = self.fact(item_id)
                if fact is None or fact.fact_type != "CURRENCY_INR":
                    return _block(BlockReason.BLOCKED_PRICE, None, "PRICE_FACT_UNKNOWN", item_id)
                if not set(quoted) <= fact.ints:
                    return _block(BlockReason.BLOCKED_PRICE, None, "PRICE_FACT_MISMATCH", item_id)
                if claim.qualifier is not None:
                    return _block(BlockReason.BLOCKED_PRICE, None, "QUALIFIER_ON_FACT", item_id)
            else:
                allowed = maps.prices_of(item_id)
                if allowed is None:
                    return _block(BlockReason.BLOCKED_PRICE, None, "ITEM_UNKNOWN", item_id)
                if not set(quoted) <= allowed:
                    return _block(BlockReason.BLOCKED_PRICE, None, "PRICE_NOT_OF_ITEM", item_id)
                entry = maps.entity_prices.get(item_id)
                failure = self._check_range_shape(entry, claim)
                if failure is not None:
                    return failure
            self.cited_price_items.setdefault(item_id, set()).update(quoted)
            self.quoted_values.update(quoted)
        return None

    @staticmethod
    def _check_range_shape(entry: _EntityPrice | None, claim: _ItemPriceClaim) -> VerifyResult | None:
        """SC-031: a range item may be quoted in full, or one bound with a qualifier."""
        if entry is None:
            # An add-on id: a single exact price.
            if claim.qualifier is not None:
                return _block(BlockReason.BLOCKED_PRICE, None, "QUALIFIER_ON_ADDON", claim.item_id)
            return None
        if entry.price_type != "RANGE_REQUIRES_INSPECTION":
            if claim.qualifier is not None:
                return _block(BlockReason.BLOCKED_PRICE, None, "QUALIFIER_ON_FIXED", claim.item_id)
            return None
        bounds_quoted = {value for value in claim.quoted_inr if value in (entry.minimum, entry.maximum)}
        if len(bounds_quoted) == 2:
            if claim.qualifier is not None:
                return _block(BlockReason.BLOCKED_PRICE, None, "QUALIFIER_ON_FULL_RANGE", claim.item_id)
        elif len(bounds_quoted) == 1:
            bound = next(iter(bounds_quoted))
            needed = "FROM" if bound == entry.minimum else "UP_TO"
            if claim.qualifier != needed:
                return _block(BlockReason.BLOCKED_PRICE, None, "RANGE_QUALIFIER_REQUIRED", claim.item_id)
        elif claim.qualifier is not None:
            return _block(BlockReason.BLOCKED_PRICE, None, "QUALIFIER_WITHOUT_BOUND", claim.item_id)
        return None

    def _check_duration_claims(self) -> VerifyResult | None:
        for item_id, minutes in self.header.duration_claims:
            entry = self.maps.entity_prices.get(item_id)
            if entry is None:
                return _block(BlockReason.BLOCKED_ORPHAN_NUMBER, None, "DURATION_ITEM_UNKNOWN", item_id)
            if entry.duration_mins != minutes:
                return _block(BlockReason.BLOCKED_ORPHAN_NUMBER, None, "DURATION_NOT_OF_ITEM", item_id)
            self.duration_values.add(minutes)
        return None

    def _check_fact_claims(self) -> VerifyResult | None:
        for key in self.header.fact_claims:
            fact = self.fact(key)
            if fact is None:
                return _block(BlockReason.BLOCKED_ORPHAN_NUMBER, None, "FACT_UNKNOWN", key)
            self.fact_entries.append(fact)
            self.declared_clocks.update(fact.clock_times)
            self.fact_clocks.update(fact.clock_times)
            self.declared_dates.extend(fact.iso_dates)
            # The callback promise is the reserved key only (SC-032, SC-223).
            if key == "FACT.callback_sla_minutes":
                self.callback_minutes.update(fact.ints)
        return None

    def _check_policy_claims(self) -> VerifyResult | None:
        policy_map = self.maps.policy_map
        for key, value in self.header.policy_claims:
            if key not in policy_map:
                return _block(BlockReason.BLOCKED_POLICY, None, "POLICY_KEY_UNKNOWN", key)
            mapped = policy_map[key]
            if key == "max_discount_pct":
                # The header cannot state a percentage here: percentages go in
                # discount_claims (SC-222). A boolean on this key declares whether
                # a discount exists at all, so a correct "no discount" has a
                # declared claim (see the design note, section 10).
                if not isinstance(value, bool) or value != self.maps.discount_offered:
                    return _block(BlockReason.BLOCKED_POLICY, None, "POLICY_NOT_EQUAL_MAP", key)
            elif key.endswith("_details") or value != mapped or type(value) is not type(mapped):
                return _block(BlockReason.BLOCKED_POLICY, None, "POLICY_NOT_EQUAL_MAP", key)
            if mapped == _POLICY_UNSPECIFIED and self.header.status != "ESCALATE":
                return _block(BlockReason.BLOCKED_POLICY, None, "UNSPECIFIED_MUST_ESCALATE", key)
        return None

    def _check_discount_claims(self) -> VerifyResult | None:
        """SC-222: a percentage must be declared, within the limit, under ALLOW_UP_TO_X_PCT."""
        claims = self.header.discount_claims
        if not claims:
            return None
        maps = self.maps
        if maps.bargaining_policy != "ALLOW_UP_TO_X_PCT":
            return _block(BlockReason.BLOCKED_POLICY, None, "DISCOUNT_NOT_ALLOWED", "discount_claims")
        for item_id, percent in claims:
            if percent > maps.max_discount_pct:
                return _block(BlockReason.BLOCKED_POLICY, None, "DISCOUNT_OVER_LIMIT", str(percent))
            if item_id is not None:
                entry = maps.entity_of(item_id)
                if entry is None:
                    return _block(BlockReason.BLOCKED_POLICY, None, "DISCOUNT_ITEM_UNKNOWN", item_id)
                if not entry.negotiable:
                    return _block(BlockReason.BLOCKED_POLICY, None, "DISCOUNT_ITEM_NOT_NEGOTIABLE", item_id)
            self.discount_percents.setdefault(percent, []).append(item_id)
        return None

    def _check_hours_claims(self) -> VerifyResult | None:
        for claim in self.header.hours_claims:
            day = self._resolve_day(claim.day)
            if day is None:
                return _block(BlockReason.BLOCKED_HOURS, None, "INVALID_DAY", claim.day)
            windows = self.maps.windows_for(day)
            if (claim.open is not None or claim.close is not None) and not any(
                (claim.open is None or window[0] == claim.open)
                and (claim.close is None or window[1] == claim.close)
                for window in windows
            ):
                return _block(BlockReason.BLOCKED_HOURS, None, "HOURS_NOT_IN_MAP", claim.day)
            if claim.state is not None:
                failure = self._check_state(claim, day, windows)
                if failure is not None:
                    return failure
            if claim.open is not None:
                self.declared_clocks.add(claim.open)
            if claim.close is not None:
                self.declared_clocks.add(claim.close)
            self.hours_days.append((claim.day, day))
        return None

    def _resolve_day(self, value: str) -> date | None:
        today = self.today
        if value == "today":
            return today
        if value == "tomorrow":
            return today + timedelta(days=1)
        if value in _WEEKDAY_NAMES:
            target = _WEEKDAY_NAMES.index(value)
            return today + timedelta(days=(target - today.weekday()) % 7)
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None

    def _check_state(
        self, claim: _HoursClaim, day: date, windows: tuple[tuple[str, str], ...]
    ) -> VerifyResult | None:
        """SC-224: for ``today`` the state is about right now; otherwise about the day."""
        is_now_claim = claim.day == "today"
        if claim.state == "OPEN":
            if is_now_claim:
                now_text = self.now.strftime("%H:%M")
                if not any(window[0] <= now_text < window[1] for window in windows):
                    return _block(BlockReason.BLOCKED_HOURS, None, "NOT_OPEN_NOW", claim.day)
            elif not windows:
                return _block(BlockReason.BLOCKED_HOURS, None, "NOT_OPEN_THAT_DAY", claim.day)
        else:  # CLOSED
            if is_now_claim:
                now_text = self.now.strftime("%H:%M")
                if any(window[0] <= now_text < window[1] for window in windows):
                    return _block(BlockReason.BLOCKED_HOURS, None, "NOT_CLOSED_NOW", claim.day)
            elif windows:
                return _block(BlockReason.BLOCKED_HOURS, None, "NOT_CLOSED_THAT_DAY", claim.day)
        return None


_CURRENCY_CUE_WORDS = frozenset(("₹", "rs", "rupees", "rupee", "inr"))
# Tokens that can join the two prices of a range: "₹6,000 to ₹12,000", "₹2500 से ₹4500",
# "between ₹90,000 and ₹1,80,000", "₹35,000 నుండి ₹55,000".
_RANGE_JOINERS = frozenset(
    normalize_word(word)
    for word in (
        "to",
        "-",
        "\u2013",
        "\u2014",
        "se",
        "से",
        "nundi",
        "nunchi",
        "నుండి",
        "నుంచి",
        "and",
        "aur",
        "और",
        "मरियु",
        "మరియు",
        "mariyu",
        "till",
        "until",
        "upto",
    )
)
_FREE_KEY_PART = "free"
# Number kinds that state their own subject, so one in a clause is a claim of its own (SC-280).
_SELF_TYPED_CLAIMS = frozenset(
    (
        NumberKind.CLOCK_TIME,
        NumberKind.DURATION,
        NumberKind.DATE,
        NumberKind.PHONE,
        NumberKind.ADDRESS,
        NumberKind.PERCENT,
    )
)
# Words that may join two restricted terms sharing one predicate: "credit or udhaar is not allowed".
_TERM_JOINERS = frozenset(
    normalize_word(word)
    for word in ("or", "ya", "या", "leda", "లేదా", "and", "aur", "और", "mariyu", "మరియు", "/")
)


def _key_is_free(key: str) -> bool:
    return _FREE_KEY_PART in key.split("_")


def _same_clock(spoken: str, known: bool, window: str) -> bool:
    """Do these clock times match? A spoken time with no AM or PM matches either half of the day."""
    if spoken == window:
        return True
    if known:
        return False
    return window[3:] == spoken[3:] and int(window[:2]) % 12 == int(spoken[:2]) % 12


def _is_whole(value: Any) -> bool:
    return isinstance(value, int) or (isinstance(value, Fraction) and value.denominator == 1)


@dataclass(frozen=True, slots=True)
class _SpokenTime:
    """A time of day spoken in the clause, read from a clock or a bare hour number."""

    index: int
    value: str
    known: bool


class _ClauseChecker:
    """Check one clause against validated header claims."""

    def __init__(
        self,
        clause: str,
        tokens: list[Token],
        segments: list[int],
        header: _ControlHeader,
        maps: CompiledMaps,
        session: SessionFacts,
        claims: _HeaderClaims,
        item_mentions: list[_ItemMention],
        numbers: list[NumberExpression],
        restricted: list[RestrictedMention],
        statements: list[HoursStatement],
        caller_items: frozenset[str],
        caller_terms: frozenset[RestrictedCategory],
        caller_boolean_keys: tuple[str, ...],
        recent_items: frozenset[str],
        address_facts: list[_IndexedFact],
        callback_cue: bool,
        now: datetime,
    ) -> None:
        self.clause = clause
        self.tokens = tokens
        self.segments = segments
        self.header = header
        self.maps = maps
        self.session = session
        self.claims = claims
        self.item_mentions = item_mentions
        self.numbers = numbers
        self.restricted = restricted
        self.statements = statements
        self.caller_items = caller_items
        self.caller_terms = caller_terms
        self.caller_boolean_keys = caller_boolean_keys
        self.recent_items = recent_items
        self.address_facts = address_facts
        self.callback_cue = callback_cue
        self.now = now
        self.has_hours_phrase = bool(statements)
        self.quoted_bounds_spoken: dict[str, set[int]] = {}
        self.price_targets = self._bind_price_targets()
        self._accepted_address: frozenset[int] | None = None
        self._location_claims_found: list[LocationClaim] | None = None

    # -- numbers ------------------------------------------------------------

    def check_numbers(self) -> VerifyResult | None:
        for index, expression in enumerate(self.numbers):
            kind = expression.kind
            if kind is NumberKind.UNKNOWN:
                result = self._check_unknown(expression)
            elif kind is NumberKind.CURRENCY:
                result = self._check_currency(index, expression)
            elif kind is NumberKind.PERCENT:
                result = self._check_percent(expression)
            elif kind is NumberKind.CLOCK_TIME:
                result = self._check_clock(expression)
            elif kind is NumberKind.DURATION:
                result = self._check_duration(expression)
            elif kind is NumberKind.DATE:
                result = self._check_date(expression)
            elif kind is NumberKind.PHONE:
                result = self._check_phone(expression)
            elif kind is NumberKind.ADDRESS:
                result = self._check_address(index, expression)
            else:
                result = self._check_count(index, expression)
            if result is not None:
                return result
        return self._check_range_bounds_in_clause()

    def _span(self, expression: NumberExpression) -> tuple[int, int]:
        return (expression.start, expression.end)

    def _check_unknown(self, expression: NumberExpression) -> VerifyResult | None:
        """Anything numeric that did not parse fails closed.

        A digit read-out that matches a cited identifier or phone fact exactly
        is the one exception, because it was declared.
        """
        if expression.digits and self._digits_cited(expression.digits):
            return None
        reason = BlockReason.BLOCKED_ORPHAN_NUMBER
        if self._near_currency(expression) or (self.item_mentions and not self._has_time_unit(expression)):
            # An unparseable amount next to a price or a named item reads as a quote.
            reason = BlockReason.BLOCKED_PRICE
        return _block(
            reason, self._span(expression), expression.detail or "UNPARSEABLE_NUMBER", expression.text
        )

    def _has_time_unit(self, expression: NumberExpression) -> bool:
        return any(
            is_time_unit(self.tokens[index].norm)
            for index in range(expression.token_start, expression.token_end)
        )

    def _digits_cited(self, digits: str) -> bool:
        """Is this digit read-out a cited phone, identifier or address number?

        With an item named in the clause, only a phone qualifies: digits spoken
        beside a named item are read as a price (SC-247).
        """
        stripped = digits.lstrip("0") or "0"
        named = bool(self.item_mentions)
        for fact in self.claims.fact_entries:
            if fact.fact_type == "PHONE" and _national_phone(digits) in fact.phones:
                return True
            if named:
                continue
            if fact.fact_type in ("IDENTIFIER", "TEXT") and stripped in fact.digit_runs:
                return True
            if fact.fact_type == "ADDRESS" and any(
                unit.digits and (unit.digits.lstrip("0") or "0") == stripped for unit in fact.address_units
            ):
                return True
        return False

    def _near_currency(self, expression: NumberExpression) -> bool:
        """Does a currency word or symbol touch this expression?"""
        for index in range(expression.token_start - 1, expression.token_end + 1):
            if 0 <= index < len(self.tokens):
                token = self.tokens[index]
                if (
                    token.norm in _CURRENCY_CUE_WORDS
                    or token.text == "₹"
                    or _looks_like_currency_word(token.norm)
                ):
                    return True
        return False

    def _nearest_mention_at(self, token_start: int, token_end: int) -> _ItemMention | None:
        """The named item closest to a token span, anywhere in the clause."""
        best: _ItemMention | None = None
        best_distance = len(self.tokens) + 1
        best_after = True
        for mention in self.item_mentions:
            if mention.token_end <= token_start:
                distance = token_start - mention.token_end
                after = False
            elif mention.token_start >= token_end:
                distance = mention.token_start - token_end
                after = True
            else:
                distance = 0
                after = False
            # On a tie the mention before the number wins (Telugu and Hindi put
            # the item first).
            if distance < best_distance or (distance == best_distance and best_after and not after):
                best = mention
                best_distance = distance
                best_after = after
        return best

    def _nearest_mention(self, expression: NumberExpression) -> _ItemMention | None:
        return self._nearest_mention_at(expression.token_start, expression.token_end)

    # -- binding prices to items --------------------------------------------

    def _is_priceable(self, expression: NumberExpression) -> bool:
        """Is this number a price claim?

        Currency always is. In a clause naming an item, a bare number is too,
        unless the words around it show it is an address number (SC-247, FR-31).
        """
        if expression.kind is NumberKind.CURRENCY:
            return True
        if expression.kind is NumberKind.COUNT and self.item_mentions:
            if self._address_context(expression)[0]:
                return False
            return _is_whole(expression.value)
        return False

    def _joined_as_range(self, first: NumberExpression, second: NumberExpression) -> bool:
        """Are these two prices the two ends of one range, as in "₹6,000 to ₹12,000"?"""
        between = self.tokens[first.token_end : second.token_start]
        return bool(between) and all(
            token.norm in _RANGE_JOINERS or token.text in ("-", "\u2013", "\u2014", "/") for token in between
        )

    def _bind_price_targets(self) -> dict[int, tuple[str, ...]]:
        """Attach every price in the clause to the item or items it is spoken for (SC-247).

        The walk is left to right over items and prices. A price attaches to every
        item named since the last price, so one price after two names must be true
        of both. With no item waiting, the price attaches to the items after it (the
        last of them when another price follows, "₹500 for consultation, X-ray ₹300"),
        then to the previous price's items, or stays bare (SC-256).
        """
        events: list[tuple[int, int, int]] = []  # (token_start, order, payload index)
        for index, mention in enumerate(self.item_mentions):
            events.append((mention.token_start, 0, index))
        for index, expression in enumerate(self.numbers):
            if self._is_priceable(expression):
                events.append((expression.token_start, 1, index))
        events.sort(key=lambda event: (event[0], event[1]))

        targets: dict[int, tuple[str, ...]] = {}
        open_items: list[str] = []
        consumed: set[int] = set()
        last_targets: tuple[str, ...] = ()
        last_price: NumberExpression | None = None
        for position, (_, order, payload) in enumerate(events):
            if order == 0:
                if position not in consumed:
                    open_items.append(self.item_mentions[payload].item_id)
                continue
            expression = self.numbers[payload]
            bound: tuple[str, ...]
            if open_items:
                bound = tuple(dict.fromkeys(open_items))
                open_items = []
            elif last_price is not None and self._joined_as_range(last_price, expression):
                bound = last_targets
            else:
                bound = self._items_after(events, position, consumed) or last_targets
            targets[payload] = bound
            if bound:
                last_targets = bound
            last_price = expression
        # SC-247, SC-279: an item named after the last price counts as attached to it,
        # whatever word connects them, so the price must be that item's too.
        if open_items and last_price is not None:
            last_index = self.numbers.index(last_price)
            targets[last_index] = tuple(dict.fromkeys((*targets[last_index], *open_items)))
        return targets

    def _items_after(
        self, events: list[tuple[int, int, int]], position: int, consumed: set[int]
    ) -> tuple[str, ...]:
        """Items named after a price, up to the next price, that the price can attach to."""
        following: list[int] = []
        next_price_seen = False
        for later in range(position + 1, len(events)):
            order = events[later][1]
            if order == 1:
                next_price_seen = True
                break
            if later not in consumed:
                following.append(later)
        if next_price_seen and len(following) > 1:
            # The last name before the next price belongs to that price.
            following.pop()
        consumed.update(following)
        return tuple(dict.fromkeys(self.item_mentions[events[later][2]].item_id for later in following))

    def check_additive_items(self) -> VerifyResult | None:
        """SC-279: "root canal too" with no price of its own claims someone else's.

        The clause chunker splits at a comma, so "Consultation is ₹500, root canal too."
        reaches the verifier as two clauses. The second has no price at all, and the
        additive word on its item is the only thing left that shows the inheritance.
        """
        priced = {item_id for targets in self.price_targets.values() for item_id in targets}
        for mention in self.item_mentions:
            if mention.item_id not in priced and item_has_additive_word(
                self.tokens, self.segments, mention.token_start, mention.token_end
            ):
                first = self.tokens[mention.token_start]
                last = self.tokens[mention.token_end - 1]
                return _block(
                    BlockReason.BLOCKED_PRICE,
                    (first.start, last.end),
                    "ITEM_INHERITS_A_PRICE",
                    self.clause[first.start : last.end],
                )
        return None

    def _cited_for(self, item_id: str, value: int) -> bool:
        """Is this value cited for this item? An add-on's price may be cited under its parent."""
        cited = self.claims.cited_price_items
        if value in cited.get(item_id, ()):
            return True
        parent = self.maps.addon_parents.get(item_id)
        return parent is not None and value in cited.get(parent, ())

    def _check_currency(self, index: int, expression: NumberExpression) -> VerifyResult | None:
        value = expression.value
        if isinstance(value, Fraction):
            if value.denominator != 1:
                return _block(
                    BlockReason.BLOCKED_PRICE, self._span(expression), "FRACTIONAL_PRICE", expression.text
                )
            value = int(value)
        if not isinstance(value, int) or value not in self.claims.quoted_values:
            return _block(
                BlockReason.BLOCKED_PRICE, self._span(expression), "PRICE_NOT_CLAIMED", expression.text
            )
        return self._check_price_binding(index, expression, value)

    def _check_price_binding(
        self, index: int, expression: NumberExpression, value: int
    ) -> VerifyResult | None:
        """Doc 03:133, SC-034, SC-247: the number must be the own price of the item it is spoken for."""
        targets = self.price_targets.get(index, ())
        if targets:
            for item_id in targets:
                owned = self.maps.own_prices_of(item_id)
                if owned is None or value not in owned or not self._cited_for(item_id, value):
                    return _block(
                        BlockReason.BLOCKED_PRICE,
                        self._span(expression),
                        "PRICE_BELONGS_TO_OTHER_ITEM",
                        expression.text,
                    )
            self._note_range_bound(expression, value, targets)
            return None
        return self._check_bare_price(expression, value)

    def _bare_price_owner(self, value: int, candidates: Collection[str]) -> str | None:
        """Which candidate item holds this price and has it cited?"""
        for item_id in candidates:
            owned = self.maps.own_prices_of(item_id)
            if owned is not None and value in owned and self._cited_for(item_id, value):
                return item_id
        return None

    def _check_bare_price(self, expression: NumberExpression, value: int) -> VerifyResult | None:
        """A price with no item named in the clause (SC-256, SC-258, SC-034)."""
        if self.caller_items:
            owner = self._bare_price_owner(value, self.caller_items)
            if owner is None:
                return _block(
                    BlockReason.BLOCKED_PRICE,
                    self._span(expression),
                    "CALLER_ITEM_NOT_CITED",
                    expression.text,
                )
            self._note_range_bound(expression, value, (owner,))
            return None
        # A typed session or tool amount is its own subject (SC-003).
        for key, values in self.claims.cited_price_items.items():
            if key.startswith(("SESSION.", "TOOL.", "FACT.")) and value in values:
                return None
        owner = self._bare_price_owner(value, self.recent_items)
        if owner is None:
            return _block(
                BlockReason.BLOCKED_PRICE,
                self._span(expression),
                "BARE_PRICE_NO_ITEM",
                expression.text,
            )
        self._note_range_bound(expression, value, (owner,))
        return None

    def _note_range_bound(self, expression: NumberExpression, value: int, targets: Sequence[str]) -> None:
        for item_id in targets:
            entry = self.maps.entity_prices.get(item_id)
            if entry is None or entry.price_type != "RANGE_REQUIRES_INSPECTION":
                continue
            if value in (entry.minimum, entry.maximum):
                self.quoted_bounds_spoken.setdefault(item_id, set()).add(value)

    def _check_range_bounds_in_clause(self) -> VerifyResult | None:
        """SC-031, SC-261: one bound spoken alone must carry a qualifier attached to it."""
        for item_id, spoken in self.quoted_bounds_spoken.items():
            entry = self.maps.entity_prices[item_id]
            if len(spoken) >= 2:
                continue
            bound = next(iter(spoken))
            needed = "FROM" if bound == entry.minimum else "UP_TO"
            expression = self._find_expression_with_value(bound)
            qualifier = (
                qualifier_attached(self.tokens, expression.token_start, expression.token_end)
                if expression
                else None
            )
            if qualifier != needed:
                span = self._span(expression) if expression else None
                return _block(
                    BlockReason.BLOCKED_PRICE,
                    span,
                    "RANGE_BOUND_WITHOUT_QUALIFIER",
                    expression.text if expression else None,
                )
        return None

    def _find_expression_with_value(self, value: int) -> NumberExpression | None:
        for expression in self.numbers:
            if expression.value == value and expression.kind in (NumberKind.CURRENCY, NumberKind.COUNT):
                return expression
        return None

    def _check_percent(self, expression: NumberExpression) -> VerifyResult | None:
        """SC-222: every spoken percentage is a declared discount, or it blocks.

        The header-level check has already confined declared percentages to
        ALLOW_UP_TO_X_PCT and to at most max_discount_pct.
        """
        value = expression.value
        if isinstance(value, Fraction) and value.denominator == 1:
            value = int(value)
        if not isinstance(value, int):
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                self._span(expression),
                "FRACTIONAL_PERCENT",
                expression.text,
            )
        declared_for = self.claims.discount_percents.get(value)
        if declared_for is None:
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                self._span(expression),
                "PERCENT_NOT_DECLARED",
                expression.text,
            )
        mention = self._nearest_mention(expression)
        if mention is not None:
            entry = self.maps.entity_of(mention.item_id)
            if entry is None or not entry.negotiable:
                return _block(
                    BlockReason.BLOCKED_POLICY,
                    self._span(expression),
                    "DISCOUNT_ITEM_NOT_NEGOTIABLE",
                    expression.text,
                )
            cited = [item_id for item_id in declared_for if item_id is not None]
            if cited and not any(self.maps.same_item_family(mention.item_id, item_id) for item_id in cited):
                return _block(
                    BlockReason.BLOCKED_POLICY,
                    self._span(expression),
                    "DISCOUNT_BELONGS_TO_OTHER_ITEM",
                    expression.text,
                )
        return None

    def _clock_is_declared(self, value: str, meridiem_known: bool) -> bool:
        """Is this clock time declared by the hours claims or a cited fact?"""
        return self._clock_in(self.claims.declared_clocks, value, meridiem_known)

    @staticmethod
    def _clock_in(declared: Collection[str], value: str, meridiem_known: bool) -> bool:
        """Is this clock time in the set? An unstated AM or PM matches either."""
        if value in declared:
            return True
        if meridiem_known:
            return False
        hour, minute = value.split(":")
        return any(
            candidate.endswith(":" + minute) and int(candidate[:2]) % 12 == int(hour) % 12
            for candidate in declared
        )

    def _check_clock(self, expression: NumberExpression) -> VerifyResult | None:
        if self._clock_is_declared(str(expression.value), expression.meridiem_known):
            return None
        reason = BlockReason.BLOCKED_HOURS if self.has_hours_phrase else BlockReason.BLOCKED_ORPHAN_NUMBER
        return _block(reason, self._span(expression), "TIME_NOT_DECLARED", expression.text)

    def _check_duration(self, expression: NumberExpression) -> VerifyResult | None:
        value = expression.value
        if isinstance(value, Fraction) and value.denominator == 1:
            value = int(value)
        if self.callback_cue:
            if value in self.claims.callback_minutes:
                return None
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER, self._span(expression), "CALLBACK_NOT_SLA", expression.text
            )
        fact_covered = any(
            fact.fact_type == "DURATION_MINUTES" and value in fact.ints for fact in self.claims.fact_entries
        )
        claim_covered = value in self.claims.duration_values
        if not (fact_covered or claim_covered):
            if expression.alternate_clock is not None:
                # "ఆరు గంటలు పది నిమిషాలు" can be a clock time as well as a duration.
                if self._clock_is_declared(expression.alternate_clock, meridiem_known=False):
                    return None
                reason = (
                    BlockReason.BLOCKED_HOURS if self.has_hours_phrase else BlockReason.BLOCKED_ORPHAN_NUMBER
                )
                return _block(reason, self._span(expression), "DURATION_NOT_DECLARED", expression.text)
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                self._span(expression),
                "DURATION_NOT_DECLARED",
                expression.text,
            )
        if claim_covered and not fact_covered:
            mention = self._nearest_mention(expression)
            if mention is not None:
                entry = self.maps.entity_prices.get(mention.item_id)
                if entry is None or entry.duration_mins != value:
                    return _block(
                        BlockReason.BLOCKED_ORPHAN_NUMBER,
                        self._span(expression),
                        "DURATION_BELONGS_TO_OTHER_ITEM",
                        expression.text,
                    )
        return None

    def _check_date(self, expression: NumberExpression) -> VerifyResult | None:
        if self._date_covered(str(expression.value)):
            return None
        reason = BlockReason.BLOCKED_HOURS if self.has_hours_phrase else BlockReason.BLOCKED_ORPHAN_NUMBER
        return _block(reason, self._span(expression), "DATE_NOT_DECLARED", expression.text)

    def _claimed_weekdays(self) -> set[str]:
        """Weekdays the header's hours claims speak about, by name or by resolved date."""
        names: set[str] = set()
        for day_text, resolved in self.claims.hours_days:
            if day_text in _WEEKDAY_NAMES:
                names.add(day_text)
            elif resolved is not None:
                names.add(_WEEKDAY_NAMES[resolved.weekday()])
        return names

    def _days_of_set(self, value: str) -> tuple[str, ...]:
        if value == "daily":
            return _WEEKDAY_NAMES
        if value == "weekend":
            return ("sat", "sun")
        if value == "weekdays":
            return _WEEKDAY_NAMES[:5]
        first, _, last = value.partition("..")
        start = _WEEKDAY_NAMES.index(first)
        length = (_WEEKDAY_NAMES.index(last) - start) % 7 + 1
        return tuple(_WEEKDAY_NAMES[(start + offset) % 7] for offset in range(length))

    def _day_set_covered(self, days: tuple[str, ...]) -> bool:
        """SC-249: every weekday in a spoken set must be declared.

        The header cannot list twelve windows in 512 bytes, so a claim on the first
        day of the set also stands for the set when the map gives every day the
        same windows.
        """
        claimed = self._claimed_weekdays()
        if all(day in claimed for day in days):
            return True
        if days[0] not in claimed:
            return False
        weekly = self.maps.weekly_hours
        first_windows = weekly[days[0]]
        return all(weekly[day] == first_windows for day in days)

    def _date_covered(self, value: str) -> bool:
        claims = self.claims
        today = claims.today
        declared = {date.fromisoformat(d) for d in claims.declared_dates}
        for _day_text, resolved in claims.hours_days:
            if resolved is not None:
                declared.add(resolved)
        if value in _WEEKDAY_NAMES:
            target = _WEEKDAY_NAMES.index(value)
            if any(day_text == value for day_text, _ in claims.hours_days):
                return True
            return any(day.weekday() == target for day in declared)
        if value in ("daily", "weekend", "weekdays") or ".." in value:
            return self._day_set_covered(self._days_of_set(value))
        if value == "today":
            return today in declared
        if value == "tomorrow":
            return today + timedelta(days=1) in declared
        if value == "yesterday":
            return today - timedelta(days=1) in declared
        if value == "day_after_tomorrow":
            return today + timedelta(days=2) in declared
        if value == "kal":
            return (today + timedelta(days=1) in declared) or (today - timedelta(days=1) in declared)
        if value.startswith("--xx-"):
            day_of_month = int(value[5:])
            return any(day.day == day_of_month for day in declared)
        if value.startswith("--"):
            month, day_of_month = int(value[2:4]), int(value[5:7])
            return any(day.month == month and day.day == day_of_month for day in declared)
        try:
            return date.fromisoformat(value) in declared
        except ValueError:
            return False

    def _check_phone(self, expression: NumberExpression) -> VerifyResult | None:
        digits = expression.digits or str(expression.value)
        national = _national_phone(digits)
        if self.session.caller_national is not None and national == self.session.caller_national:
            return None
        for fact in self.claims.fact_entries:
            if fact.fact_type == "PHONE" and national in fact.phones:
                return None
            if fact.fact_type in ("IDENTIFIER", "TEXT") and (digits.lstrip("0") or "0") in fact.digit_runs:
                return None
        return _block(
            BlockReason.BLOCKED_ORPHAN_NUMBER, self._span(expression), "PHONE_NOT_DECLARED", expression.text
        )

    # -- address numbers (SC-251, FR-31) --------------------------------------

    def _address_context(self, expression: NumberExpression) -> tuple[bool, str | None]:
        """Do the words around this number make it an address number? (is_address, label)

        In a clause that names an item, only an address phrase after a location cue
        counts. Anything else is a number beside the item (SC-282, SC-247).
        """
        if not self.address_facts:
            return False, None
        if self.item_mentions and not self._follows_location_cue(expression):
            return False, None
        label = _address_label_before(self.tokens, expression.token_start)
        if expression.kind is NumberKind.ADDRESS:
            return True, label
        if expression.kind is not NumberKind.COUNT or not isinstance(expression.value, int):
            return False, None
        if label is not None:
            return True, label
        if len(str(expression.value)) == 6:
            return True, "pin"
        if not self.item_mentions and self._beside_address_word(expression):
            return True, None
        return False, None

    def _follows_location_cue(self, expression: NumberExpression) -> bool:
        """Is this number in an address phrase, after a location cue (SC-282)?

        The cue must come after the last item or price before the number, so "Consultation
        is ₹500 at Road No 36" counts and "Root canal is number 500" does not. Hindi and
        Telugu mark the place after it, so a postposition right after a labelled number
        counts too: "Road No 36 par", "ప్లాట్ 500 లో".
        """
        start = expression.token_start
        since = 0
        for mention in self.item_mentions:
            if mention.token_end <= start:
                since = max(since, mention.token_end)
        for other in self.numbers:
            if other.kind is NumberKind.CURRENCY and other.token_end <= start:
                since = max(since, other.token_end)
        if any(
            self.tokens[k].kind == 0 and self.tokens[k].norm in _LOCATION_CUE_WORDS
            for k in range(since, start)
        ):
            return True
        after = expression.token_end
        return (
            after < len(self.tokens)
            and self.tokens[after].norm in _LOCATION_POSTPOSITION_WORDS
            and _address_label_before(self.tokens, start) is not None
        )

    def _beside_address_word(self, expression: NumberExpression) -> bool:
        words = frozenset().union(*(fact.address_words for fact in self.address_facts))
        for index in (expression.token_start - 1, expression.token_end):
            if 0 <= index < len(self.tokens):
                token = self.tokens[index]
                if token.text == "," and index + 1 < len(self.tokens) and index == expression.token_end:
                    token = self.tokens[index + 1]
                if token.kind == 0 and place_skeleton(token.norm) in words:
                    return True
        return False

    def _address_text_of(self, expression: NumberExpression) -> str | None:
        if expression.kind is NumberKind.ADDRESS:
            return str(expression.value)
        if expression.kind is NumberKind.COUNT and isinstance(expression.value, int):
            return str(expression.value)
        return None

    def _accepted_address_numbers(self) -> frozenset[int]:
        """Numbers read as address numbers and found in a cited address, in order (SC-251)."""
        if self._accepted_address is not None:
            return self._accepted_address
        spoken: list[tuple[int, str, str | None]] = []
        for index, expression in enumerate(self.numbers):
            text = self._address_text_of(expression)
            if text is None:
                continue
            is_address, label = self._address_context(expression)
            if is_address:
                spoken.append((index, text, label))
        accepted: frozenset[int] = frozenset()
        if spoken:
            for fact in self.address_facts:
                indices = self._match_units_in_order(fact, spoken)
                if len(indices) > len(accepted):
                    accepted = frozenset(indices)
        self._accepted_address = accepted
        return accepted

    @staticmethod
    def _match_units_in_order(fact: _IndexedFact, spoken: list[tuple[int, str, str | None]]) -> list[int]:
        """Compare spoken address numbers, in order, with one cited address (SC-251)."""
        matched: list[int] = []
        position = 0
        for index, text, label in spoken:
            found: int | None = None
            for unit_index in range(position, len(fact.address_units)):
                unit = fact.address_units[unit_index]
                if unit.text != text:
                    continue
                if label in (None, "generic") or unit.label in (None, "generic") or unit.label == label:
                    found = unit_index
                    break
            if found is None:
                return []
            matched.append(index)
            position = found + 1
        return matched

    def _check_address(self, index: int, expression: NumberExpression) -> VerifyResult | None:
        if index in self._accepted_address_numbers():
            return None
        return _block(
            BlockReason.BLOCKED_ORPHAN_NUMBER, self._span(expression), "ADDRESS_NOT_DECLARED", expression.text
        )

    def _identifier_cue_before(self, expression: NumberExpression) -> bool:
        j = expression.token_start - 1
        while j >= 0 and self.tokens[j].kind == TOKEN_SYMBOL and self.tokens[j].text in _ADDRESS_LABEL_SKIP:
            j -= 1
        return j >= 0 and self.tokens[j].kind == 0 and self.tokens[j].norm in _IDENTIFIER_CUE_WORDS

    def _check_count(self, index: int, expression: NumberExpression) -> VerifyResult | None:
        value = expression.value
        if isinstance(value, Fraction):
            if value.denominator != 1:
                return _block(
                    BlockReason.BLOCKED_ORPHAN_NUMBER,
                    self._span(expression),
                    "FRACTIONAL_COUNT",
                    expression.text,
                )
            value = int(value)
        if value is None or isinstance(value, str):
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                self._span(expression),
                "COUNT_NOT_DECLARED",
                expression.text,
            )
        if index in self._accepted_address_numbers():
            return None
        named = bool(self.item_mentions)
        text = str(value)
        for fact in self.claims.fact_entries:
            if fact.fact_type == "COUNT" and value in fact.ints and not named:
                return None
            if (
                fact.fact_type in ("IDENTIFIER", "TEXT")
                and text in fact.digit_runs
                and (not named or self._identifier_cue_before(expression))
            ):
                return None
        # A bare number in a sentence about opening hours reads as a time. Beside a
        # named item it must be part of a time phrase, or it is read as a price.
        if self.has_hours_phrase and 1 <= value <= 12 and (not named or self._is_spoken_hour(index)):
            for candidate in self.claims.declared_clocks:
                if candidate.endswith(":00") and int(candidate[:2]) % 12 == value % 12:
                    return None
        if named or value in self.claims.quoted_values:
            return self._check_price_binding(index, expression, value)
        return _block(
            BlockReason.BLOCKED_ORPHAN_NUMBER, self._span(expression), "NUMBER_NOT_DECLARED", expression.text
        )

    def _is_spoken_hour(self, index: int) -> bool:
        """Is this bare number part of a time phrase ("9 to 5", "till 5")?"""
        times = self._spoken_times()
        for position, spoken in enumerate(times):
            if spoken.index != index:
                continue
            joined_after = position + 1 < len(times) and self._span_joined(spoken, times[position + 1])
            joined_before = position > 0 and self._span_joined(times[position - 1], spoken)
            return joined_after or joined_before or self._time_role(spoken) is not None
        return False

    # -- policy -------------------------------------------------------------

    def _joined_to_next_term(self, index: int) -> bool:
        """Do this restricted term and the next share one predicate ("credit or udhaar")?"""
        between = self.tokens[self.restricted[index].token_end : self.restricted[index + 1].token_start]
        return bool(between) and all(token.norm in _TERM_JOINERS for token in between)

    def _term_polarities(self) -> list[Polarity]:
        """Each term's polarity. Terms joined by "or" or "and" share a denial, in either order."""
        spans = [(m.token_start, m.token_end) for m in self.restricted]
        polarities = [
            polarity_of(
                self.tokens,
                mention.token_start,
                mention.token_end,
                self.segments,
                [span for span in spans if span != (mention.token_start, mention.token_end)],
                denies_topic=mention.denies_topic,
                category=mention.category,
                free_claim_in_segment=self._free_mention_in_segment(mention),
            )
            for mention in self.restricted
        ]
        for index in range(len(polarities) - 2, -1, -1):
            if self._joined_to_next_term(index) and Polarity.NEGATIVE in polarities[index : index + 2]:
                polarities[index] = polarities[index + 1] = Polarity.NEGATIVE
        for index in range(len(polarities) - 1):
            if self._joined_to_next_term(index) and polarities[index] is Polarity.NEGATIVE:
                polarities[index + 1] = Polarity.NEGATIVE
        return polarities

    def check_policy(self) -> VerifyResult | None:
        policy_map = self.maps.policy_map
        declared_claims = dict(self.header.policy_claims)
        for mention, polarity in zip(self.restricted, self._term_polarities(), strict=True):
            keys = self.maps.policy_keys_by_category[mention.category]
            cited = [key for key in keys if key in declared_claims]
            result = self._policy_mention_verdict(mention, polarity, keys, cited, policy_map)
            if result is not None:
                return result
        return None

    def _free_subject(self, mention: RestrictedMention) -> tuple[str, Any] | None:
        """What a "free" mention is about: a named item, another topic, or the caller's subject.

        Returns ("item", item_id), ("category", category) or None.
        """
        named = self._nearest_mention_at(mention.token_start, mention.token_end)
        if named is not None:
            return ("item", named.item_id)
        others = [other for other in self.restricted if other.category is not RestrictedCategory.FREE]
        if others:
            nearest = min(others, key=lambda other: abs(other.token_start - mention.token_start))
            return ("category", nearest.category)
        if self.caller_items:
            return ("item", sorted(self.caller_items)[0])
        caller_topics = sorted(self.caller_terms - {RestrictedCategory.FREE}, key=str)
        if caller_topics:
            return ("category", caller_topics[0])
        return None

    def _free_key_covers(self, key: str, mention: RestrictedMention) -> bool:
        """SC-254: a free key covers only its own subject."""
        subject = self._free_subject(mention)
        if subject is None:
            return True
        kind, value = subject
        if kind == "category":
            return _key_matches_category(key, value)
        subject_words = set(key.split("_")) - {_FREE_KEY_PART}
        if not subject_words:
            return True
        return bool(subject_words & self.maps.item_name_words(value))

    def _free_mention_in_segment(self, mention: RestrictedMention) -> bool:
        segment = self.segments[mention.token_start]
        return any(
            other.category is RestrictedCategory.FREE and self.segments[other.token_start] == segment
            for other in self.restricted
        )

    def _policy_mention_verdict(
        self,
        mention: RestrictedMention,
        polarity: Polarity,
        keys: tuple[str, ...],
        cited: list[str],
        policy_map: Mapping[str, Any],
    ) -> VerifyResult | None:
        span = (mention.start, mention.end)
        status = self.header.status
        is_free = mention.category is RestrictedCategory.FREE

        # A price of zero on the cited item is the other way "free" can be true (SC-221).
        if is_free and polarity is Polarity.AFFIRMATIVE and self._free_price_zero(mention):
            return None

        # A discount is declared with discount_claims (SC-222), or with a boolean
        # on max_discount_pct when no percentage is spoken.
        discount_declared = mention.category is RestrictedCategory.DISCOUNT and bool(
            self.header.discount_claims
        )

        if is_free:
            # A free key covers only its own subject (SC-254).
            cited = [key for key in cited if self._free_key_covers(key, mention)]
        else:
            # A free key says nothing about availability (SC-254, SC-038): the
            # availability keys are what this mention must rest on.
            availability_keys = [key for key in keys if not _key_is_free(key)]
            availability_cited = [key for key in cited if not _key_is_free(key)]
            if availability_keys and not availability_cited and cited:
                if self._free_mention_in_segment(mention) and all(
                    policy_map[key] is True for key in availability_keys
                ):
                    # "Parking free kaadu": the word is the subject of the free claim.
                    return None
                cited = []

        if not cited and not discount_declared:
            # "It is not free, it is ₹500": a denial backed by the cited price or a
            # cited false availability key needs no free key of its own (SC-280).
            if is_free and polarity is Polarity.NEGATIVE and self._free_denial_is_backed(mention):
                return None
            if status == "ESCALATE":
                # A declared claim is not required on the escalation path, but
                # the clause must not assert something the map does not hold.
                if polarity is Polarity.DEFERRED:
                    return None
                value = self._primary_value(mention.category, keys, policy_map)
                if not self._polarity_allowed(value, polarity):
                    return _block(BlockReason.BLOCKED_POLICY, span, "ASSERTION_ON_ESCALATION", mention.text)
                return None
            # A "free" claim needs its own true key or a price of zero (SC-221);
            # other restricted words need a declared claim.
            detail = "FREE_WITHOUT_OWN_KEY" if is_free else "RESTRICTED_WORD_NOT_DECLARED"
            return _block(BlockReason.BLOCKED_POLICY, span, detail, mention.text)

        # A declared discount percentage cannot sit beside "no discount".
        if discount_declared and polarity is Polarity.NEGATIVE:
            return _block(BlockReason.BLOCKED_POLICY, span, "CLAUSE_CONTRADICTS_POLICY", mention.text)

        # A key about "free" answers only the free question: a "parking_free" claim
        # says nothing about whether parking exists, and vice versa (SC-038).
        relevant = [key for key in cited if is_free == _key_is_free(key)]
        for key in relevant:
            value = self.maps.discount_offered if key == "max_discount_pct" else policy_map[key]
            if value == _POLICY_UNSPECIFIED:
                if status != "ESCALATE":
                    return _block(BlockReason.BLOCKED_POLICY, span, "UNSPECIFIED_MUST_ESCALATE", mention.text)
                if polarity is not Polarity.DEFERRED:
                    return _block(BlockReason.BLOCKED_POLICY, span, "UNSPECIFIED_ASSERTED", mention.text)
                continue
            if not self._polarity_allowed(value, polarity):
                return _block(BlockReason.BLOCKED_POLICY, span, "CLAUSE_CONTRADICTS_POLICY", mention.text)
        return None

    def _free_denial_is_backed(self, mention: RestrictedMention) -> bool:
        """Does the header cite what makes "not free" true (SC-280, SC-221)?"""
        declared = {key for key, _value in self.header.policy_claims}
        subject = self._free_subject(mention)
        if subject is None:
            return False
        kind, value = subject
        if kind == "item":
            prices = self.claims.cited_price_items.get(value, ())
            return bool(prices) and all(price != 0 for price in prices)
        return any(
            key in declared and self.maps.policy_map[key] is False
            for key in self.maps.policy_keys_by_category[value]
            if not _key_is_free(key) and key != "max_discount_pct"
        )

    def _free_price_zero(self, mention: RestrictedMention) -> bool:
        """Is a zero price cited for the item this "free" is spoken about?

        When the clause names an item beside the word, that item must be the
        one with the cited zero price (SC-221).
        """
        named = self._nearest_mention_at(mention.token_start, mention.token_end)
        for item_id, values in self.claims.cited_price_items.items():
            if 0 not in values or 0 not in (self.maps.prices_of(item_id) or ()):
                continue
            if named is None or self.maps.same_item_family(named.item_id, item_id):
                return True
        return False

    def _primary_value(
        self, category: RestrictedCategory, keys: tuple[str, ...], policy_map: Mapping[str, Any]
    ) -> Any:
        """What the maps say about a restricted topic, for undeclared escalation clauses."""
        if category is RestrictedCategory.DISCOUNT:
            return self.maps.discount_offered
        for key in keys:
            if category is not RestrictedCategory.FREE and _key_is_free(key):
                continue
            return policy_map[key]
        return None

    @staticmethod
    def _polarity_allowed(value: Any, polarity: Polarity) -> bool:
        if value is True:
            return polarity in (Polarity.AFFIRMATIVE, Polarity.DEFERRED)
        if value is False:
            return polarity in (Polarity.NEGATIVE, Polarity.DEFERRED)
        return polarity is Polarity.DEFERRED

    # -- the caller's policy question (SC-244, FR-31) ---------------------------

    def _intent_keys(self, category: RestrictedCategory) -> list[str]:
        """The policy keys a caller's question on this topic is asking about."""
        keys = list(self.maps.policy_keys_by_category[category])
        if category is RestrictedCategory.FREE:
            subject_keys = [key for key in keys if self._caller_subject_matches(key)]
            return subject_keys if subject_keys else keys
        return [key for key in keys if not _key_is_free(key)]

    def _caller_subject_matches(self, key: str) -> bool:
        """Does this free key concern what the caller asked about, or is the subject open?"""
        topics = self.caller_terms - {RestrictedCategory.FREE}
        if topics:
            return any(_key_matches_category(key, topic) for topic in topics)
        if self.caller_items:
            subject_words = set(key.split("_")) - {_FREE_KEY_PART}
            return any(subject_words & self.maps.item_name_words(item_id) for item_id in self.caller_items)
        return True

    def _intent_value(self, category: RestrictedCategory, keys: list[str]) -> Any:
        """What the maps say about the caller's question: true, false, unspecified or None."""
        values: list[_PolicyValue] = []
        for key in keys:
            if key == "max_discount_pct":
                values.append(self.maps.discount_offered)
            else:
                values.append(self.maps.policy_map[key])
        if not values and category is RestrictedCategory.DISCOUNT:
            values.append(self.maps.discount_offered)
        if not values:
            return None
        if any(value == _POLICY_UNSPECIFIED for value in values):
            return _POLICY_UNSPECIFIED
        return not any(value is False for value in values)

    def _carries_its_own_claim(self) -> bool:
        """SC-280: does the clause state something verified on another topic?

        A price, time, date, duration, phone number, percentage or address, an
        hours statement, or a restricted topic judged by its own key. Naming an item
        is not a claim, and a word saying something is available ties the clause to
        the question ("It is available till 9 PM").
        """
        if asserts_availability(self.tokens):
            return False
        if self.restricted or self.statements or self._location_claims():
            return True
        for index, expression in enumerate(self.numbers):
            if expression.kind in _SELF_TYPED_CLAIMS:
                return True
            if expression.kind in (NumberKind.CURRENCY, NumberKind.COUNT) and (
                self.price_targets.get(index) or self.caller_items
            ):
                return True
        return False

    def _answer_verdict(
        self,
        topic: str,
        value: Any,
        cited: bool,
        words: frozenset[str],
    ) -> VerifyResult | None:
        """SC-280: a clause not naming the topic passes only by what is positively recognised."""
        span = (0, len(self.clause))
        form = answer_form(self.tokens, self.segments, words)
        if form in (AnswerForm.COURTESY, AnswerForm.DEFERRAL):
            return None
        stance = answer_stance(self.tokens)
        if value == _POLICY_UNSPECIFIED:
            # Only the escalation form is spoken on an unspecified key.
            if self.callback_cue and stance is not AnswerStance.YES:
                return None
            detail = "ANSWER_NEEDS_POLICY_KEY" if stance is AnswerStance.NO else "UNSPECIFIED_ASSERTED"
            return _block(BlockReason.BLOCKED_POLICY, span, detail, topic)
        own_claim = stance is not AnswerStance.YES and self._carries_its_own_claim()
        if value is False:
            if form is AnswerForm.NEGATIVE or own_claim:
                return None
            detail = "ANSWER_CONTRADICTS_POLICY" if stance is AnswerStance.YES else "ANSWER_NOT_RECOGNISED"
            return _block(BlockReason.BLOCKED_POLICY, span, detail, topic)
        if value is True:
            # A restricted term in the clause has been judged by its own key already.
            if stance is AnswerStance.NO and not self.restricted:
                return _block(BlockReason.BLOCKED_POLICY, span, "ANSWER_CONTRADICTS_POLICY", topic)
            if cited or self.restricted:
                return None
            if stance is AnswerStance.YES or asserts_availability(self.tokens):
                return _block(BlockReason.BLOCKED_POLICY, span, "ANSWER_NEEDS_POLICY_KEY", topic)
            return None
        # The map holds nothing on this topic, so only another verified claim stands.
        if own_claim:
            return None
        return _block(BlockReason.BLOCKED_POLICY, span, "ANSWER_NEEDS_POLICY_KEY", topic)

    def _resolve_free_question(self, declared: set[str]) -> tuple[Any, bool]:
        """SC-280: a "free?" question with no key of its own rests on what the header cites.

        A cited availability key that is false means it cannot be free. A true one
        says nothing either way (SC-038). Otherwise the cited price of the item asked
        about answers it: zero is free, anything else is not.
        """
        for topic in self.caller_terms - {RestrictedCategory.FREE}:
            values = [
                self.maps.discount_offered if key == "max_discount_pct" else self.maps.policy_map[key]
                for key in self._intent_keys(topic)
                if key in declared
            ]
            if values:
                if _POLICY_UNSPECIFIED in values:
                    return _POLICY_UNSPECIFIED, True
                return (False, True) if False in values else (None, True)
        prices = [
            value
            for item_id in (self.caller_items or self.recent_items)
            for value in self.claims.cited_price_items.get(item_id, ())
        ]
        if prices and all(value == 0 for value in prices):
            return True, True
        if prices and all(value != 0 for value in prices):
            return False, True
        return None, False

    def check_caller_policy(self) -> VerifyResult | None:
        """Bind the answer to the caller's policy question (SC-244, SC-280, FR-31).

        A clause that names the topic is checked by its own words in ``check_policy``.
        Any other clause is checked here, and on a false or unspecified topic it must
        be positively recognised as a denial, a deferral or a claim of its own.
        """
        if not self.caller_terms and not self.caller_boolean_keys:
            return None
        declared = {key for key, _value in self.header.policy_claims}
        mentioned = {mention.category for mention in self.restricted}
        escalating = self.header.status == "ESCALATE" or self.header.escalation
        for category in sorted(self.caller_terms, key=str):
            if category in mentioned:
                continue
            keys = self._intent_keys(category)
            # The answer rests on the key the header cites, when it cites one of the topic's keys.
            cited_keys = [key for key in keys if key in declared]
            value = self._intent_value(category, cited_keys or keys)
            cited = bool(cited_keys)
            if category is RestrictedCategory.DISCOUNT and self.header.discount_claims:
                cited = True
            if category is RestrictedCategory.FREE and value is None:
                value, cited = self._resolve_free_question(declared)
            if (value == _POLICY_UNSPECIFIED or value is False) and not cited and not escalating:
                return _block(
                    BlockReason.BLOCKED_POLICY,
                    (0, len(self.clause)),
                    "CALLER_POLICY_NOT_CITED",
                    category.value,
                )
            verdict = self._answer_verdict(category.value, value, cited, frozenset())
            if verdict is not None:
                return verdict
        # A boolean policy outside the six restricted topics (FR-31): the caller's words
        # name it through the policy key, and the answer rests on the key too.
        for key in self.caller_boolean_keys:
            value = self.maps.policy_map[key]
            cited = key in declared
            if (value == _POLICY_UNSPECIFIED or value is False) and not cited and not escalating:
                return _block(
                    BlockReason.BLOCKED_POLICY, (0, len(self.clause)), "CALLER_POLICY_NOT_CITED", key
                )
            verdict = self._answer_verdict(key, value, cited, self.maps.topic_words_of(key))
            if verdict is not None:
                return verdict
        return None

    # -- hours --------------------------------------------------------------

    def check_hours_statements(self) -> VerifyResult | None:
        if not self.statements:
            return None
        claims = self.header.hours_claims
        if not claims:
            statement = self.statements[0]
            return _block(
                BlockReason.BLOCKED_HOURS,
                (statement.start, statement.end),
                "HOURS_NOT_DECLARED",
                statement.text,
            )
        for statement in self.statements:
            if statement.state is None:
                continue
            span = (statement.start, statement.end)
            stated = [claim.state for claim in claims if claim.state is not None]
            if stated and statement.state not in stated:
                return _block(BlockReason.BLOCKED_HOURS, span, "STATE_CONTRADICTS_CLAIM", statement.text)
            if statement.now:
                result = self._check_now_statement(statement, span, claims)
                if result is not None:
                    return result
        return None

    def _check_now_statement(
        self, statement: HoursStatement, span: tuple[int, int], claims: tuple[_HoursClaim, ...]
    ) -> VerifyResult | None:
        """A phrase saying open or closed right now is checked against the map at
        the current IST time, and must rest on a ``today`` claim (SC-029, SC-224)."""
        if not any(claim.day == "today" for claim in claims):
            return _block(BlockReason.BLOCKED_HOURS, span, "NOW_NEEDS_TODAY_CLAIM", statement.text)
        now_text = self.now.strftime("%H:%M")
        windows = self.maps.windows_for(self.claims.today)
        is_open = any(window[0] <= now_text < window[1] for window in windows)
        if statement.state == "OPEN" and not is_open:
            return _block(BlockReason.BLOCKED_HOURS, span, "NOT_OPEN_NOW", statement.text)
        if statement.state == "CLOSED" and is_open:
            return _block(BlockReason.BLOCKED_HOURS, span, "NOT_CLOSED_NOW", statement.text)
        return None

    # -- hours as spans (SC-249, FR-31) ---------------------------------------

    def _spoken_times(self) -> list[_SpokenTime]:
        """Times of day in the clause, in order: clock times, and bare hour numbers
        when the clause is about opening hours."""
        times: list[_SpokenTime] = []
        for index, expression in enumerate(self.numbers):
            if expression.kind is NumberKind.CLOCK_TIME and expression.value is not None:
                times.append(_SpokenTime(index, str(expression.value), expression.meridiem_known))
            elif (
                expression.kind is NumberKind.COUNT
                and self.has_hours_phrase
                and isinstance(expression.value, int)
                and 1 <= expression.value <= 12
            ):
                times.append(_SpokenTime(index, f"{expression.value:02d}:00", False))
        return times

    def _span_joined(self, first: _SpokenTime, second: _SpokenTime) -> bool:
        """Are these two times joined as one open-close span?"""
        left = self.numbers[first.index]
        right = self.numbers[second.index]
        between = self.tokens[left.token_end : right.token_start]
        if not between:
            return False
        saw_joiner = False
        for token in between:
            if token.norm in _SPAN_JOINERS or token.text in ("-", "\u2013", "\u2014"):
                saw_joiner = True
            elif not (token.norm in _SPAN_FILLERS or is_time_unit(token.norm) or _is_time_of_day(token.norm)):
                return False
        return saw_joiner

    def _hours_scope(self) -> tuple[list[tuple[tuple[str, str], ...]], bool]:
        """The windows of the days a spoken time is about, and whether every day must hold.

        Days named in the clause must each hold the spoken hours. With no day named
        the time is about the header's claimed days, and one match is enough.
        """
        spoken: list[tuple[tuple[str, str], ...]] = []
        for expression in self.numbers:
            if expression.kind is NumberKind.DATE and expression.value is not None:
                value = str(expression.value)
                if value in _WEEKDAY_NAMES:
                    spoken.append(self.maps.weekly_hours[value])
                elif ".." in value or value in ("daily", "weekend", "weekdays"):
                    spoken.extend(self.maps.weekly_hours[day] for day in self._days_of_set(value))
        if spoken:
            return spoken, True
        claimed = [
            self.maps.windows_for(resolved)
            for _text, resolved in self.claims.hours_days
            if resolved is not None
        ]
        return claimed, False

    def _time_matches_window(self, time: _SpokenTime, day_windows: Sequence[Any], role: str) -> bool:
        """Is this time the opening (role OPEN) or closing (role CLOSE) of a window?"""
        return any(
            _same_clock(time.value, time.known, window[0 if role == "OPEN" else 1]) for window in day_windows
        )

    def _is_a_break(self, closing: _SpokenTime, reopening: _SpokenTime, day_windows: Sequence[Any]) -> bool:
        """Is this the close of one window and the opening of the next?"""
        return any(
            _same_clock(closing.value, closing.known, first[1])
            and _same_clock(reopening.value, reopening.known, second[0])
            for first, second in itertools.pairwise(day_windows)
        )

    def _span_is_a_window(
        self, opening: _SpokenTime, closing: _SpokenTime, day_windows: Sequence[Any]
    ) -> bool:
        return any(
            _same_clock(opening.value, opening.known, window[0])
            and _same_clock(closing.value, closing.known, window[1])
            for window in day_windows
        )

    def _time_role(self, time: _SpokenTime) -> str | None:
        """Does the speech mark this single time as an opening or a closing time?"""
        expression = self.numbers[time.index]
        tokens = self.tokens
        before = expression.token_start - 1
        previous = tokens[before].norm if before >= 0 else ""
        previous_two = f"{tokens[before - 1].norm} {tokens[before].norm}" if before >= 1 else previous
        after = expression.token_end
        # "9:00 बजे तक", "9 గంటల వరకు": the hour word sits between the time and "until".
        while after < len(tokens) and tokens[after].norm in _HOUR_WORDS:
            after += 1
        following = tokens[after].norm if after < len(tokens) else ""
        if (
            previous in _CLOSE_TIME_CUES_BEFORE
            or previous_two in _CLOSE_TIME_CUES_BEFORE
            or (following in _CLOSE_TIME_CUES_AFTER)
        ):
            return "CLOSE"
        if previous in _OPEN_TIME_CUES_BEFORE or previous_two in _OPEN_TIME_CUES_BEFORE:
            return "OPEN"
        return None

    def _role_of(self, time: _SpokenTime, next_time: _SpokenTime | None) -> str | None:
        """A time's role, from the words beside it or the open or close verb governing it.

        Hindi and Telugu put the verb after the time ("9:30 बजे खुलते हैं"), so the
        verb between this time and the next one governs it.
        """
        role = self._time_role(time)
        if role is not None:
            return role
        expression = self.numbers[time.index]
        limit = self.numbers[next_time.index].token_start if next_time is not None else len(self.tokens)
        for statement in self.statements:
            if statement.state is not None and statement.token_end == expression.token_start:
                return "OPEN" if statement.state == "OPEN" else "CLOSE"
        for statement in self.statements:
            if statement.state is not None and expression.token_end <= statement.token_start < limit:
                return "OPEN" if statement.state == "OPEN" else "CLOSE"
        return None

    def _pair_holds(
        self,
        first: _SpokenTime,
        second: _SpokenTime,
        first_role: str | None,
        second_role: str | None,
        day_windows: Sequence[Any],
    ) -> bool:
        """Two times in an hours clause (SC-281), checked by what the words make of them.

        Close then open is the break between two windows, and two openings or two
        closings are each checked alone. Anything else is one open-close span.
        """
        if first_role == "CLOSE" and second_role == "OPEN":
            return self._is_a_break(first, second, day_windows)
        if first_role is not None and first_role == second_role:
            return self._time_matches_window(first, day_windows, first_role) and self._time_matches_window(
                second, day_windows, first_role
            )
        return self._span_is_a_window(first, second, day_windows)

    def check_hours_spans(self) -> VerifyResult | None:
        """SC-249, SC-281, FR-31: spoken hours are checked as open-close spans against the map."""
        if not self.header.hours_claims:
            return None
        times = self._spoken_times()
        if not times:
            return None
        days, every_day_must_hold = self._hours_scope()
        if not days:
            return None
        day_holds = all if every_day_must_hold else any
        index = 0
        singles: list[tuple[_SpokenTime, str | None]] = []
        while index < len(times):
            current = times[index]
            following = times[index + 1] if index + 1 < len(times) else None
            if following is None:
                singles.append((current, self._role_of(current, None)))
                break
            after_following = times[index + 2] if index + 2 < len(times) else None
            joined = self._span_joined(current, following)
            if not joined and after_following is not None and self._span_joined(following, after_following):
                # This time stands alone: the next two are a span of their own.
                singles.append((current, self._role_of(current, following)))
                index += 1
                continue
            # Two times in an hours clause always form a span, whatever connects them.
            first_role = None if joined else self._role_of(current, following)
            second_role = None if joined else self._role_of(following, after_following)
            if not day_holds(
                self._pair_holds(current, following, first_role, second_role, windows) for windows in days
            ):
                expression = self.numbers[current.index]
                return _block(
                    BlockReason.BLOCKED_HOURS,
                    self._span(expression),
                    "SPAN_NOT_A_WINDOW",
                    expression.text,
                )
            index += 2
        for time, role in singles:
            if role is None:
                continue
            if not day_holds(self._time_matches_window(time, windows, role) for windows in days):
                expression = self.numbers[time.index]
                detail = "TIME_IS_NOT_A_CLOSING" if role == "CLOSE" else "TIME_IS_NOT_AN_OPENING"
                return _block(BlockReason.BLOCKED_HOURS, self._span(expression), detail, expression.text)
        return None

    def check_full_day_claims(self) -> VerifyResult | None:
        """SC-281: "all day" or "subah se raat tak" is a span over the whole day, checked against the map."""
        names_a_day = any(e.kind is NumberKind.DATE for e in self.numbers)
        if not (self.statements or names_a_day or asserts_availability(self.tokens)):
            return None
        claim = find_full_day_claim(self.tokens, self.clause, self.statements)
        if claim is None:
            return None
        span = (claim.start, claim.end)
        if not self.header.hours_claims:
            return _block(BlockReason.BLOCKED_HOURS, span, "HOURS_NOT_DECLARED", claim.text)
        days, _every_day_must_hold = self._hours_scope()
        holds = _window_is_round_the_clock if claim.round_the_clock else _window_is_a_full_day
        if not days or not all(holds(windows) for windows in days):
            return _block(BlockReason.BLOCKED_HOURS, span, "FULL_DAY_NOT_IN_MAP", claim.text)
        return None

    # -- callback timing (SC-250) ---------------------------------------------

    def check_callback_timing(self) -> VerifyResult | None:
        """A callback promise must be the SLA: a duration, never a time of day (SC-250, SC-283).

        Immediate words hold only for an SLA of 5 minutes or less (SC-276). Vague words
        such as "soon" stay with QA.
        """
        if not self.callback_cue:
            return None
        for expression in self.numbers:
            # A day is no more the SLA than a time of day is, unless a cited fact holds it.
            if expression.kind is NumberKind.DATE and not self.claims.declared_dates:
                return _block(
                    BlockReason.BLOCKED_ORPHAN_NUMBER,
                    self._span(expression),
                    "CALLBACK_NOT_SLA",
                    expression.text,
                )
            # A cited fact can hold a time agreed with the caller. The hours map cannot.
            if expression.kind is NumberKind.CLOCK_TIME and not self._clock_in(
                self.claims.fact_clocks, str(expression.value), expression.meridiem_known
            ):
                return _block(
                    BlockReason.BLOCKED_ORPHAN_NUMBER,
                    self._span(expression),
                    "CALLBACK_NOT_SLA",
                    expression.text,
                )
        day_part = time_of_day_span(self.tokens)
        if day_part is not None:
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                day_part,
                "CALLBACK_NOT_SLA",
                self.clause[day_part[0] : day_part[1]],
            )
        if any(e.kind is NumberKind.DURATION for e in self.numbers):
            return None
        span = immediate_timing_span(self.tokens)
        if span is None:
            return None
        minutes = self.claims.callback_minutes
        if minutes and min(minutes) <= IMMEDIATE_CALLBACK_MAX_MINUTES:
            return None
        return _block(
            BlockReason.BLOCKED_ORPHAN_NUMBER, span, "CALLBACK_NOT_SLA", self.clause[span[0] : span[1]]
        )

    # -- location claims (SC-259) ----------------------------------------------

    def _location_claims(self) -> list[LocationClaim]:
        if self._location_claims_found is None:
            self._location_claims_found = find_location_claims(self.tokens, self.clause, self.segments)
        return self._location_claims_found

    def check_location_claims(self) -> VerifyResult | None:
        """A location claim must cite the address, and the places it names must be in it."""
        claims = self._location_claims()
        if not claims:
            return None
        address = self.maps.facts.get("FACT.address") if "FACT.address" in self.header.fact_claims else None
        if address is None:
            claim = claims[0]
            return _block(
                BlockReason.BLOCKED_ORPHAN_NUMBER,
                (claim.start, claim.end),
                "ADDRESS_NOT_DECLARED",
                claim.text,
            )
        words = address.address_words
        for claim in claims:
            for token_index in claim.place_tokens:
                if place_skeleton(self.tokens[token_index].norm) not in words:
                    token = self.tokens[token_index]
                    return _block(
                        BlockReason.BLOCKED_ORPHAN_NUMBER,
                        (token.start, token.end),
                        "PLACE_NOT_IN_ADDRESS",
                        token.text,
                    )
        return None


_SPAN_JOINERS = frozenset(
    normalize_word(word)
    for word in (
        "to",
        "se",
        "से",
        "nundi",
        "nunchi",
        "నుండి",
        "నుంచి",
        "నుంచీ",
        "till",
        "until",
        "untill",
        "upto",
        "between",
        "and",
        "aur",
        "और",
        "మరియు",
    )
)
# Words that may sit between the two times of a span without breaking it.
_SPAN_FILLERS = frozenset(
    normalize_word(word)
    for word in (
        "from",
        "tak",
        "तक",
        "varaku",
        "వరకు",
        "వరకూ",
        "baje",
        "बजे",
        "గంటలు",
        "గంటల",
        "గంటలకు",
        "గంట",
    )
)
_HOUR_WORDS = frozenset(
    normalize_word(word)
    for word in ("baje", "बजे", "గంటలు", "గంటల", "గంటలకు", "గంట", "ganta", "gantala", "gantalaku")
)
_CLOSE_TIME_CUES_BEFORE = frozenset(
    (
        "till",
        "until",
        "untill",
        "upto",
        "up to",
        "close at",
        "closes at",
        "closing at",
        "closed at",
        "shut at",
        "shuts at",
        "open till",
        "open until",
        "open upto",
        "finish at",
        "finishes at",
        "finishing at",
        "end at",
        "ends at",
        "ending at",
    )
)
_CLOSE_TIME_CUES_AFTER = frozenset(
    normalize_word(word) for word in ("tak", "तक", "varaku", "వరకు", "వరకూ", "daaka", "దాకా", "daka", "వరకే")
)
_OPEN_TIME_CUES_BEFORE = frozenset(
    (
        "from",
        "open at",
        "opens at",
        "opening at",
        "open from",
        "opens from",
        "starts at",
        "start at",
        "starting at",
        "begin at",
        "begins at",
        "reopen at",
        "reopens at",
        "reopening at",
        "again at",
    )
)


def _window_is_a_full_day(windows: Sequence[Any]) -> bool:
    """One unbroken window that runs from before noon to the evening."""
    return len(windows) == 1 and windows[0][0] < "12:00" and windows[0][1] >= "17:00"


def _window_is_round_the_clock(windows: Sequence[Any]) -> bool:
    return len(windows) == 1 and windows[0][0] == "00:00" and windows[0][1] in ("23:59", "24:00")


def _is_time_of_day(norm: str) -> bool:
    return is_time_of_day_word(norm)


_CURRENCY_LIKE = re.compile(r"rupa|rupe|rs$|inr$|రూప|रुप|रूप")


@lru_cache(maxsize=4096)
def _looks_like_currency_word(norm: str) -> bool:
    """Heuristic used only to decide which block reason to report."""
    return bool(_CURRENCY_LIKE.search(norm))
