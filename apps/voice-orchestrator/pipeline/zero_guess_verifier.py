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

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from fractions import Fraction
from functools import lru_cache
from typing import Any, TypeGuard

from .number_normalizer import (
    TOKEN_SYMBOL,
    NumberExpression,
    NumberKind,
    Token,
    find_numbers,
    is_time_unit,
    tokenize,
)
from .restricted_lexicon import (
    HoursStatement,
    PhraseIndex,
    Polarity,
    RestrictedCategory,
    RestrictedMention,
    find_hours_statements,
    find_restricted_mentions,
    has_callback_cue,
    polarity_of,
    qualifier_near,
    segment_ids,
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
ITEM_PROXIMITY_TOKENS = 12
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
        values = set(self.extra.values())
        if self.exact is not None:
            values.add(self.exact)
        if self.minimum is not None:
            values.add(self.minimum)
        if self.maximum is not None:
            values.add(self.maximum)
        return frozenset(values)


@dataclass(frozen=True, slots=True)
class _IndexedFact:
    fact_type: str
    ints: frozenset[int]
    strings: tuple[str, ...]
    digit_runs: frozenset[str]
    clock_times: frozenset[str]
    iso_dates: frozenset[str]
    phones: frozenset[str]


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


def _key_matches_category(key: str, category: RestrictedCategory) -> bool:
    """Does a policy key concern this restricted topic?"""
    if category is RestrictedCategory.FREE:
        return "free" in key.split("_")
    if category is RestrictedCategory.HOME_VISIT:
        parts = key.split("_")
        return "home_visit" in key or ("home" in parts and "visit" in parts)
    return any(token in key for token in _CATEGORY_KEY_MATCH[category])


class CompiledMaps:
    """In-memory snapshot of a tenant's compiled maps (compiled-maps.v2.json)."""

    __slots__ = (
        "_lexicon",
        "_named_cache",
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
    _lexicon: PhraseIndex
    _named_cache: dict[str, frozenset[str]]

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

        lexicon = PhraseIndex()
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
        lexicon.finish()
        self._lexicon = lexicon
        self._named_cache = {}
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
    """What the verifier needs to know about the moment of speech."""

    caller_last_turn: str
    now_ist: datetime
    language: str  # "te-IN", "hi-IN" or "en-IN"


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
    numbers = find_numbers(clause, tokens=tokens, masked=masked, language=context.language)
    statements = find_hours_statements(tokens, clause, segments)
    caller_items = maps.items_named_in(context.caller_last_turn)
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
        now,
    )

    for result in (
        checker.check_numbers(),
        checker.check_policy(),
        checker.check_hours_statements(),
    ):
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
        self.now = now
        self.has_hours_phrase = bool(statements)
        self.callback_cue = has_callback_cue(tokens) if numbers else False
        self.quoted_bounds_spoken: dict[str, set[int]] = {}

    # -- numbers ------------------------------------------------------------

    def check_numbers(self) -> VerifyResult | None:
        for expression in self.numbers:
            kind = expression.kind
            if kind is NumberKind.UNKNOWN:
                result = self._check_unknown(expression)
            elif kind is NumberKind.CURRENCY:
                result = self._check_currency(expression)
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
            else:
                result = self._check_count(expression)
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
        if self._near_currency(expression) or (
            self._nearest_mention(expression) is not None and not self._has_time_unit(expression)
        ):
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
        stripped = digits.lstrip("0") or "0"
        for fact in self.claims.fact_entries:
            if fact.fact_type in ("IDENTIFIER", "ADDRESS", "TEXT") and stripped in fact.digit_runs:
                return True
            if fact.fact_type == "PHONE" and _national_phone(digits) in fact.phones:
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

    def _nearest_mention(self, expression: NumberExpression) -> _ItemMention | None:
        """The named item closest to a number, within the proximity window."""
        return self._nearest_mention_at(expression.token_start, expression.token_end)

    def _nearest_mention_at(self, token_start: int, token_end: int) -> _ItemMention | None:
        """The named item closest to a token span, within the proximity window."""
        best: _ItemMention | None = None
        best_distance = ITEM_PROXIMITY_TOKENS + 1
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

    def _cited_with_value(self, item_id: str, value: int) -> bool:
        """Is this item (or its add-on family) cited in the header with this value?"""
        cited = self.claims.cited_price_items
        if value in cited.get(item_id, ()):
            return True
        parent = self.maps.addon_parents.get(item_id)
        if parent is not None and value in cited.get(parent, ()):
            return True
        for addon_id, addon_parent in self.maps.addon_parents.items():
            if addon_parent == item_id and value in cited.get(addon_id, ()):
                return True
        return False

    def _check_currency(self, expression: NumberExpression) -> VerifyResult | None:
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
        return self._check_price_binding(expression, value)

    def _check_price_binding(self, expression: NumberExpression, value: int) -> VerifyResult | None:
        """SC-034 and Doc 03:133: the number must belong to the item it is spoken for."""
        mention = self._nearest_mention(expression)
        if mention is not None:
            owned = self.maps.prices_of(mention.item_id)
            if owned is None or value not in owned or not self._cited_with_value(mention.item_id, value):
                return _block(
                    BlockReason.BLOCKED_PRICE,
                    self._span(expression),
                    "PRICE_BELONGS_TO_OTHER_ITEM",
                    expression.text,
                )
        if self.caller_items and not any(
            self._cited_with_value(item_id, value) for item_id in self.caller_items
        ):
            return _block(
                BlockReason.BLOCKED_PRICE, self._span(expression), "CALLER_ITEM_NOT_CITED", expression.text
            )
        self._note_range_bound(expression, value)
        return None

    def _note_range_bound(self, expression: NumberExpression, value: int) -> None:
        for claim in self.header.item_price_claims:
            entry = self.maps.entity_prices.get(claim.item_id)
            if entry is None or entry.price_type != "RANGE_REQUIRES_INSPECTION":
                continue
            if value in (entry.minimum, entry.maximum) and value in claim.quoted_inr:
                self.quoted_bounds_spoken.setdefault(claim.item_id, set()).add(value)

    def _check_range_bounds_in_clause(self) -> VerifyResult | None:
        """SC-031: one bound spoken alone must carry a 'from' or 'up to' qualifier."""
        for item_id, spoken in self.quoted_bounds_spoken.items():
            entry = self.maps.entity_prices[item_id]
            if len(spoken) >= 2:
                continue
            bound = next(iter(spoken))
            needed = "FROM" if bound == entry.minimum else "UP_TO"
            expression = self._find_expression_with_value(bound)
            qualifier = (
                qualifier_near(self.tokens, expression.token_start, expression.token_end)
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
        """Is this clock time declared? An unstated AM or PM matches either."""
        declared = self.claims.declared_clocks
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

    def _check_count(self, expression: NumberExpression) -> VerifyResult | None:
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
        for fact in self.claims.fact_entries:
            if fact.fact_type == "COUNT" and value in fact.ints:
                return None
            if fact.fact_type in ("ADDRESS", "IDENTIFIER", "TEXT") and str(value) in fact.digit_runs:
                return None
        if value in self.claims.quoted_values:
            return self._check_price_binding(expression, value)
        # A bare number in a sentence about opening hours reads as a time.
        if self.has_hours_phrase and 1 <= value <= 12:
            for candidate in self.claims.declared_clocks:
                if candidate.endswith(":00") and int(candidate[:2]) % 12 == value % 12:
                    return None
        return _block(
            BlockReason.BLOCKED_ORPHAN_NUMBER, self._span(expression), "NUMBER_NOT_DECLARED", expression.text
        )

    # -- policy -------------------------------------------------------------

    def check_policy(self) -> VerifyResult | None:
        spans = [(m.token_start, m.token_end) for m in self.restricted]
        policy_map = self.maps.policy_map
        declared_claims = dict(self.header.policy_claims)
        for mention in self.restricted:
            others = [span for span in spans if span != (mention.token_start, mention.token_end)]
            polarity = polarity_of(
                self.tokens,
                mention.token_start,
                mention.token_end,
                self.segments,
                others,
                denies_topic=mention.denies_topic,
            )
            keys = self.maps.policy_keys_by_category[mention.category]
            cited = [key for key in keys if key in declared_claims]
            result = self._policy_mention_verdict(mention, polarity, keys, cited, policy_map)
            if result is not None:
                return result
        return None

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

        # A price of zero on the cited item is the other way "free" can be true (SC-221).
        if (
            mention.category is RestrictedCategory.FREE
            and polarity is Polarity.AFFIRMATIVE
            and self._free_price_zero(mention)
        ):
            return None

        # A discount is declared with discount_claims (SC-222), or with a boolean
        # on max_discount_pct when no percentage is spoken.
        discount_declared = mention.category is RestrictedCategory.DISCOUNT and bool(
            self.header.discount_claims
        )

        if not cited and not discount_declared:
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
            detail = (
                "FREE_WITHOUT_OWN_KEY"
                if mention.category is RestrictedCategory.FREE
                else "RESTRICTED_WORD_NOT_DECLARED"
            )
            return _block(BlockReason.BLOCKED_POLICY, span, detail, mention.text)

        # A declared discount percentage cannot sit beside "no discount".
        if discount_declared and polarity is Polarity.NEGATIVE:
            return _block(BlockReason.BLOCKED_POLICY, span, "CLAUSE_CONTRADICTS_POLICY", mention.text)

        # A key about "free" answers only the free question: a "parking_free" claim
        # says nothing about whether parking exists, and vice versa (SC-038).
        relevant = [
            key
            for key in cited
            if (mention.category is RestrictedCategory.FREE) == ("free" in key.split("_"))
        ]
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
            return policy_map[key]
        return None

    @staticmethod
    def _polarity_allowed(value: Any, polarity: Polarity) -> bool:
        if value is True:
            return polarity in (Polarity.AFFIRMATIVE, Polarity.DEFERRED)
        if value is False:
            return polarity in (Polarity.NEGATIVE, Polarity.DEFERRED)
        return polarity is Polarity.DEFERRED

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


_CURRENCY_LIKE = re.compile(r"rupa|rupe|rs$|inr$|రూప|रुप|रूप")


@lru_cache(maxsize=4096)
def _looks_like_currency_word(norm: str) -> bool:
    """Heuristic used only to decide which block reason to report."""
    return bool(_CURRENCY_LIKE.search(norm))
