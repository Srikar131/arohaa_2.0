"""Resolve an inbound SIP call to a tenant before it is answered.

Written from Doc 04 section 2.1 as corrected by SC-071 (tel: and sip: forms, national numbers,
History-Info index handling, malformed headers fall to the next priority), SC-072 (headers are
trusted only from allow-listed trunks, BYOT is limited to numbers the tenant owns), SC-155 (this
runs in the worker, before the call is answered), SC-158 (the Doc 08:30 loop guard stays), SC-173
(a dedicated DID is the default and needs no header) and SC-174 (the custom CPaaS header is
priority 3 but is not relied on for Zentrunk). FR-18 and SC-070 define the Redis hash that is
read, ``diversion:e164:<number>``.

Resolution order for a call on a trunk that is on the allow-list:

1. The called number (``To``, LiveKit's ``sip.trunkPhoneNumber``), unless it is a known shared
   ingress DID. If it maps to a tenant, that is a dedicated DID: the call belongs to that tenant
   and no header can move it to another one. Headers on such a call are only used as call-log
   detail. This is why the dedicated-DID step is evaluated first (SC-173, architecture section 4
   step 3) even though Doc 04 lists it last: on a shared-ingress number, the only place where
   the header path matters, the order below is exactly Doc 04's.
2. ``Diversion`` (RFC 5806), earliest diverting party first.
3. ``History-Info`` (RFC 7044), lowest index first.
4. A custom header named by the trunk policy (SC-174: BYOT and the Voice API path only).

Numbers inside headers are tried earliest first and the first one with a directory entry wins
(SC-071). The ingress number itself is never a candidate. A header with any syntax error is
ignored completely and resolution moves to the next priority; the router never tries to salvage
part of a damaged chain. A syntactically valid entry that simply is not a phone number (for
example ``sip:anonymous@...``) is skipped, and the entries after it still count.

Standards read on 2026-11-08: RFC 5806 sections 4 and 9.3.2 (Diversion grammar; "top=last,
bottom=first"), RFC 7044 sections 5, 9.3, 10.3 and 11 (History-Info grammar, indexing, gaps,
duplicate indexes), RFC 3966 section 3 (tel: URI), RFC 6044 section 6 (cause values to Diversion
reasons).

This module deliberately imports only the standard library. It runs on the call path and in the
fast test suite, with Redis and LiveKit reached through the small interfaces defined here.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
import time
import urllib.parse
from collections.abc import Awaitable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal, Protocol

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------------------------
# Limits. A header value comes from the network, so nothing about it is allowed to be unbounded.
# ---------------------------------------------------------------------------------------------
MAX_HEADER_VALUE_CHARS: Final = 4096
MAX_ENTRIES_PER_HEADER: Final = 16
# Directory lookups attempted per priority. Real forwarding chains are 1 to 3 hops long.
MAX_LOOKUP_CANDIDATES_PER_PRIORITY: Final = 5
_MAX_NUMBER_CHARS: Final = 64

INDIA_COUNTRY_CODE: Final = "91"
DIRECTORY_KEY_PREFIX: Final = "diversion:e164:"

# LiveKit participant attributes (protocol attrs.go, read 2026-11-08; confirmed by experiment E-01).
ATTR_TRUNK_ID: Final = "sip.trunkID"
ATTR_CALLED_NUMBER: Final = "sip.trunkPhoneNumber"
ATTR_CALLER_NUMBER: Final = "sip.phoneNumber"
ATTR_HEADER_PREFIX: Final = "sip.h."
# Filled through the trunk's explicit ``headers_to_attributes`` map. E-01 shows which line of a
# repeated header this keeps; see forwarding_headers_from_livekit.
ATTR_EXPLICIT_DIVERSION: Final = "arohha.sip.diversion.first"
ATTR_EXPLICIT_HISTORY_INFO: Final = "arohha.sip.history_info.first"

# Priority 3 header names (SC-174). Off by default: a trunk policy opts in explicitly.
CUSTOM_HEADER_ORIGINAL_CALLED: Final = "X-Original-Called-Number"
CUSTOM_HEADER_PLIVO_FORWARDED_FROM: Final = "X-PH-ForwardedFrom"

SOURCE_DIVERSION: Final = "DIVERSION"
SOURCE_HISTORY_INFO: Final = "HISTORY_INFO"
SOURCE_CPAAS_HEADER: Final = "CPAAS_HEADER"
SOURCE_DEDICATED_DID: Final = "DEDICATED_DID"
SOURCE_BYOT_TRUNK: Final = "BYOT_TRUNK"

RoutingSource = Literal["DIVERSION", "HISTORY_INFO", "CPAAS_HEADER", "DEDICATED_DID", "BYOT_TRUNK"]
DiversionReason = Literal["busy", "no-answer", "unconditional", "unavailable", "unknown"]
TrunkProvider = Literal["PLIVO", "AIRTEL_IQ", "TATA_TELE", "BYOT", "WEBRTC"]
NoRouteReason = Literal[
    "UNKNOWN_TRUNK",
    "SOURCE_NOT_ALLOWED",
    "NO_TENANT",
    "BYOT_NUMBER_NOT_OWNED",
    "BYOT_TENANT_MISMATCH",
    "LOOKUP_UNAVAILABLE",
]
BypassAction = Literal["BRIDGE_TO_HUMAN", "ANNOUNCE_AND_ALERT"]

# RFC 3966 visual separators plus plain spaces, which some national formats contain.
_VISUAL_SEPARATORS: Final = str.maketrans("", "", "-.() ")
_E164_PATTERN: Final = re.compile(r"\+[1-9][0-9]{7,14}")
_UUID_PATTERN: Final = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# RFC 7044 index-val: dot-separated numbers without leading zeros.
_INDEX_PATTERN: Final = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){0,31}")
_TOKEN_PATTERN: Final = re.compile(r"[A-Za-z0-9\-.!%*_+`'~]+")
_TEL_NUMBER_PATTERN: Final = re.compile(r"[+0-9A-Fa-f*#().\- ]+")
_CAUSE_PATTERN: Final = re.compile(r"(?:^|;)\s*cause\s*=\s*\"?([0-9]{3})\"?", re.IGNORECASE)

# Diversion ``reason`` tokens (RFC 5806 section 4) mapped to the contract's enum.
_DIVERSION_REASONS: Final[Mapping[str, DiversionReason]] = {
    "user-busy": "busy",
    "no-answer": "no-answer",
    "unconditional": "unconditional",
    "unavailable": "unavailable",
    "out-of-service": "unavailable",
    "unknown": "unknown",
}

# SIP cause codes mapped to the contract's enum. RFC 6044 section 6 gives 302, 486, 408 and 404
# and maps 480 and 487 to "deflection"; the contract has no deflection value and Doc 04 section 3
# treats 480 as no-answer, so 480 and 487 are recorded as no-answer.
_CAUSE_REASONS: Final[Mapping[str, DiversionReason]] = {
    "486": "busy",
    "600": "busy",
    "408": "no-answer",
    "480": "no-answer",
    "487": "no-answer",
    "302": "unconditional",
    "503": "unavailable",
    "404": "unknown",
}


def directory_key(e164: str) -> str:
    """The FR-18 Redis key for an E.164 number, for example ``diversion:e164:+919849022222``."""
    return f"{DIRECTORY_KEY_PREFIX}{e164}"


# ---------------------------------------------------------------------------------------------
# Number normalization
# ---------------------------------------------------------------------------------------------


def _india_e164(national: str) -> str | None:
    if len(national) == 10 and national[0] != "0":
        return f"+{INDIA_COUNTRY_CODE}{national}"
    return None


def _finish_international(digits: str) -> str | None:
    if digits.startswith(INDIA_COUNTRY_CODE):
        national = digits[len(INDIA_COUNTRY_CODE) :]
        if national.startswith("0"):
            # Some systems write +91 followed by the national trunk zero. An Indian national
            # number never starts with 0 after the country code, so this is unambiguous.
            national = national[1:]
        return _india_e164(national)
    candidate = f"+{digits}"
    return candidate if _E164_PATTERN.fullmatch(candidate) else None


def _finish_national(digits: str, phone_context: str | None) -> str | None:
    if phone_context is not None and phone_context.startswith("+"):
        context_digits = phone_context[1:].translate(_VISUAL_SEPARATORS)
        if not context_digits or not (context_digits.isascii() and context_digits.isdigit()):
            return None
        if digits.startswith("0"):
            # A trunk zero is only defined here for India. Under another country context the
            # number cannot be completed reliably.
            return _india_e164(digits[1:]) if context_digits == INDIA_COUNTRY_CODE else None
        return _finish_international(context_digits + digits)
    # No context, or a domain-name context such as an IMS domain: Indian national rules apply.
    if len(digits) == 12 and digits.startswith(INDIA_COUNTRY_CODE):
        return _india_e164(digits[2:])
    if len(digits) == 11 and digits.startswith("0"):
        return _india_e164(digits[1:])
    if len(digits) == 10:
        return _india_e164(digits)
    return None


def normalize_e164(raw: str | None, *, phone_context: str | None = None) -> str | None:
    """Return the E.164 form of a number, or ``None`` when it cannot be determined with certainty.

    Accepts ``+`` international numbers, ``00`` international numbers, and Indian national forms:
    ten digits, an eleven-digit form with the trunk zero, and twelve digits starting with 91.
    Only ASCII digits count, so look-alike digits from other scripts are rejected rather than
    converted. Nothing is guessed: an eleven-digit number without a leading zero is refused.
    """
    if raw is None or not raw or len(raw) > _MAX_NUMBER_CHARS or not raw.isascii():
        return None
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in raw):
        return None
    compact = raw.translate(_VISUAL_SEPARATORS)
    if compact.startswith("+"):
        digits = compact[1:]
        international = True
    elif compact.startswith("00"):
        digits = compact[2:]
        international = True
    else:
        digits = compact
        international = False
    if not digits or not digits.isdigit():
        return None
    if international:
        return _finish_international(digits)
    return _finish_national(digits, phone_context)


# ---------------------------------------------------------------------------------------------
# Low-level SIP header parsing
# ---------------------------------------------------------------------------------------------


def _has_control_characters(text: str) -> bool:
    return any(ord(char) < 0x20 or ord(char) == 0x7F for char in text)


def _usable_header_value(value: str) -> bool:
    return len(value) <= MAX_HEADER_VALUE_CHARS and value.isascii() and not _has_control_characters(value)


def _split_entries(value: str) -> list[str] | None:
    """Split a comma-separated header value. Commas in quotes or in <...> do not split."""
    entries: list[str] = []
    current: list[str] = []
    in_quotes = in_angle = escaped = False
    for char in value:
        if in_quotes:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_quotes = False
            continue
        if char == '"' and not in_angle:
            in_quotes = True
            current.append(char)
            continue
        if char == "<":
            if in_angle:
                return None
            in_angle = True
        elif char == ">":
            if not in_angle:
                return None
            in_angle = False
        elif char == "," and not in_angle:
            entries.append("".join(current).strip())
            current = []
            continue
        current.append(char)
    if in_quotes or in_angle:
        return None
    entries.append("".join(current).strip())
    if any(not entry for entry in entries):
        return None
    return entries


def _split_outside_quotes(text: str, separator: str) -> list[str] | None:
    pieces: list[str] = []
    current: list[str] = []
    in_quotes = escaped = False
    for char in text:
        if in_quotes:
            current.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_quotes = False
            continue
        if char == '"':
            in_quotes = True
            current.append(char)
        elif char == separator:
            pieces.append("".join(current))
            current = []
        else:
            current.append(char)
    if in_quotes:
        return None
    pieces.append("".join(current))
    return pieces


def _parse_params(text: str) -> dict[str, str] | None:
    """Parse ``name=value;name=value``. Names are lowercased; quoted values are unquoted."""
    pieces = _split_outside_quotes(text, ";")
    if pieces is None:
        return None
    params: dict[str, str] = {}
    for piece in pieces:
        stripped = piece.strip()
        if not stripped:
            continue
        name, separator, raw_value = stripped.partition("=")
        name = name.strip().lower()
        if not _TOKEN_PATTERN.fullmatch(name):
            return None
        value = raw_value.strip()
        if separator and len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            value = value[1:-1]
        elif separator and '"' in value:
            return None
        params.setdefault(name, value)
    return params


def _find_outside_quotes(text: str, target: str) -> int:
    in_quotes = escaped = False
    for position, char in enumerate(text):
        if in_quotes:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_quotes = False
            continue
        if char == '"':
            in_quotes = True
        elif char == target:
            return position
    return -1


def _valid_display_name(display: str) -> bool:
    if not display:
        return True
    if display.startswith('"'):
        return len(display) >= 2 and display.endswith('"') and '"' not in display[1:-1].replace('\\"', "")
    return '"' not in display


@dataclass(frozen=True, slots=True)
class _NameAddr:
    uri: str
    params: dict[str, str]


def _parse_name_addr(entry: str) -> _NameAddr | None:
    """Parse one entry: ``["Name"] <uri>;params``, or the bare URI form some carriers send."""
    langle = _find_outside_quotes(entry, "<")
    if langle >= 0:
        rangle = entry.find(">", langle + 1)
        if rangle == -1:
            return None
        if not _valid_display_name(entry[:langle].strip()):
            return None
        uri = entry[langle + 1 : rangle].strip()
        tail = entry[rangle + 1 :].strip()
        if tail and not tail.startswith(";"):
            return None
        params = _parse_params(tail[1:]) if tail else {}
    else:
        # Without angle brackets everything after the first ';' is a header parameter
        # (RFC 3261 section 20), so a phone-context there is read from the parameters.
        uri_text, separator, tail = entry.partition(";")
        uri = uri_text.strip()
        params = _parse_params(tail) if separator else {}
    if not uri or params is None or "<" in uri or ">" in uri:
        return None
    return _NameAddr(uri=uri, params=params)


@dataclass(frozen=True, slots=True)
class _ParsedUri:
    """A syntactically valid URI. ``number`` is None when it is not a usable phone number."""

    number: str | None
    reason_text: str | None = None
    cause_param: str | None = None


def _parse_uri_headers(text: str) -> str | None:
    """Return the decoded ``Reason`` value carried in a URI's ``?name=value&...`` part."""
    for piece in text.split("&"):
        name, _, value = piece.partition("=")
        if name.strip().lower() == "reason":
            return urllib.parse.unquote(value)
    return None


def _parse_tel_uri(rest: str, header_params: Mapping[str, str]) -> _ParsedUri | None:
    if "?" in rest:
        return None
    number_text, _, param_text = rest.partition(";")
    decoded = urllib.parse.unquote(number_text)
    if not decoded or not decoded.isascii() or not _TEL_NUMBER_PATTERN.fullmatch(decoded):
        return None
    params = _parse_params(param_text) if param_text else {}
    if params is None:
        return None
    if "ext" in params or "isub" in params:
        # A PBX extension or ISDN subaddress: a real identity, but not one number we can route.
        return _ParsedUri(number=None)
    phone_context = params.get("phone-context") or header_params.get("phone-context")
    return _ParsedUri(number=normalize_e164(decoded, phone_context=phone_context))


def _parse_sip_uri(rest: str) -> _ParsedUri | None:
    before_headers, question_mark, header_text = rest.partition("?")
    reason_text = _parse_uri_headers(header_text) if question_mark else None
    userinfo, at_sign, host_and_params = before_headers.rpartition("@")
    if not at_sign:
        # No user part: a valid URI that names a host, not a phone number.
        return _ParsedUri(number=None, reason_text=reason_text)
    if ":" in userinfo or not userinfo:
        return None
    host, _, uri_param_text = host_and_params.partition(";")
    if not host.strip():
        return None
    uri_params = _parse_params(uri_param_text) if uri_param_text else {}
    if uri_params is None:
        return None
    user_text, _, user_param_text = userinfo.partition(";")
    user_params = _parse_params(user_param_text) if user_param_text else {}
    if user_params is None:
        return None
    decoded_user = urllib.parse.unquote(user_text)
    number = normalize_e164(decoded_user, phone_context=user_params.get("phone-context"))
    return _ParsedUri(number=number, reason_text=reason_text, cause_param=uri_params.get("cause"))


def _parse_uri(uri: str, header_params: Mapping[str, str]) -> _ParsedUri | None:
    """Parse a ``tel:``, ``sip:`` or ``sips:`` URI. ``None`` means it is malformed."""
    scheme, colon, rest = uri.partition(":")
    if not colon:
        return None
    scheme_lower = scheme.lower()
    if scheme_lower == "tel":
        return _parse_tel_uri(rest, header_params)
    if scheme_lower in ("sip", "sips"):
        return _parse_sip_uri(rest)
    return None


def _reason_from_cause(cause_text: str | None) -> DiversionReason | None:
    if cause_text is None:
        return None
    return _CAUSE_REASONS.get(cause_text.strip(), "unknown")


def _reason_from_reason_header(reason_text: str | None) -> DiversionReason | None:
    if reason_text is None:
        return None
    match = _CAUSE_PATTERN.search(reason_text)
    return _reason_from_cause(match.group(1)) if match else "unknown"


# ---------------------------------------------------------------------------------------------
# Forwarding headers
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ForwardingHop:
    """One forwarding party found in a header."""

    number: str
    reason: DiversionReason | None = None


@dataclass(frozen=True, slots=True)
class ParsedForwarding:
    """Hops in resolution order, earliest first. ``malformed`` means ignore this priority."""

    hops: tuple[ForwardingHop, ...] = ()
    malformed: bool = False


_MALFORMED: Final = ParsedForwarding(hops=(), malformed=True)


def _split_lines_into_entries(lines: Sequence[str]) -> list[str] | None:
    """Flatten header lines into entries, top to bottom. ``None`` means malformed."""
    entries: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        if not _usable_header_value(line):
            return None
        split = _split_entries(line)
        if split is None:
            return None
        entries.extend(split)
    if len(entries) > MAX_ENTRIES_PER_HEADER:
        return None
    return entries


def parse_diversion(lines: Sequence[str]) -> ParsedForwarding:
    """Parse ``Diversion`` values given top to bottom (RFC 5806).

    The header order is "top=last, bottom=first" (section 9.3.2), so the bottom entry is the
    earliest diverting party and the hops come back earliest first.
    """
    entries = _split_lines_into_entries(lines)
    if entries is None:
        return _MALFORMED
    hops: list[ForwardingHop] = []
    for entry in entries:
        name_addr = _parse_name_addr(entry)
        if name_addr is None:
            return _MALFORMED
        uri = _parse_uri(name_addr.uri, name_addr.params)
        if uri is None:
            return _MALFORMED
        if uri.number is None:
            continue
        hops.append(
            ForwardingHop(number=uri.number, reason=_diversion_reason(name_addr.params.get("reason")))
        )
    hops.reverse()
    return ParsedForwarding(hops=tuple(hops))


def _diversion_reason(raw: str | None) -> DiversionReason | None:
    if raw is None:
        return None
    return _DIVERSION_REASONS.get(raw.strip().lower(), "unknown")


@dataclass(frozen=True, slots=True)
class _HistoryEntry:
    index: tuple[int, ...]
    number: str | None
    reason: DiversionReason | None
    cause_param: str | None


def _parse_history_entry(entry: str) -> _HistoryEntry | None:
    name_addr = _parse_name_addr(entry)
    if name_addr is None:
        return None
    uri = _parse_uri(name_addr.uri, name_addr.params)
    if uri is None:
        return None
    raw_index = name_addr.params.get("index")
    if raw_index is None or not _INDEX_PATTERN.fullmatch(raw_index):
        return None
    index = tuple(int(part) for part in raw_index.split("."))
    return _HistoryEntry(
        index=index,
        number=uri.number,
        reason=_reason_from_reason_header(uri.reason_text),
        cause_param=uri.cause_param,
    )


def parse_history_info(lines: Sequence[str]) -> ParsedForwarding:
    """Parse ``History-Info`` values given in header order (RFC 7044).

    Entries are ordered by numeric index, segment by segment, so 1.10 sorts after 1.9. Equal
    indexes keep the order received, which RFC 7044 section 9.3 prescribes for duplicates from
    forking proxies, and gaps are tolerated as section 11 requires. A reason is taken from the
    entry's own embedded ``Reason`` header, or from the next entry's ``cause`` URI parameter,
    which describes why the previous target was retargeted.
    """
    raw_entries = _split_lines_into_entries(lines)
    if raw_entries is None:
        return _MALFORMED
    parsed: list[_HistoryEntry] = []
    for raw_entry in raw_entries:
        entry = _parse_history_entry(raw_entry)
        if entry is None:
            return _MALFORMED
        parsed.append(entry)
    parsed.sort(key=lambda item: item.index)
    hops: list[ForwardingHop] = []
    for position, entry in enumerate(parsed):
        if entry.number is None:
            continue
        reason = entry.reason
        if reason is None and position + 1 < len(parsed):
            reason = _reason_from_cause(parsed[position + 1].cause_param)
        hops.append(ForwardingHop(number=entry.number, reason=reason))
    return ParsedForwarding(hops=tuple(hops))


def parse_custom_header(value: str) -> ParsedForwarding:
    """Parse a priority-3 header value: a bare number, or a single URI or name-addr."""
    if not value.strip():
        return ParsedForwarding()
    if not _usable_header_value(value):
        return _MALFORMED
    text = value.strip()
    if "<" in text or text.lower().startswith(("tel:", "sip:", "sips:")):
        entries = _split_entries(text)
        if entries is None or len(entries) != 1:
            return _MALFORMED
        name_addr = _parse_name_addr(entries[0])
        if name_addr is None:
            return _MALFORMED
        uri = _parse_uri(name_addr.uri, name_addr.params)
        if uri is None:
            return _MALFORMED
        return ParsedForwarding(hops=(ForwardingHop(number=uri.number),) if uri.number else ())
    number = normalize_e164(text)
    if number is None:
        return _MALFORMED
    return ParsedForwarding(hops=(ForwardingHop(number=number),))


@dataclass(frozen=True, slots=True)
class ForwardingHeaders:
    """Raw header values as delivered by the SIP bridge, each line top to bottom."""

    diversion: tuple[str, ...] = ()
    history_info: tuple[str, ...] = ()
    custom: Mapping[str, str] = field(default_factory=dict)


def _deduplicated(values: Iterable[str | None]) -> tuple[str, ...]:
    result: list[str] = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return tuple(result)


def forwarding_headers_from_livekit(
    rpc_headers: Mapping[str, str] | None,
    attributes: Mapping[str, str],
    custom_header_names: Iterable[str] = (CUSTOM_HEADER_ORIGINAL_CALLED, CUSTOM_HEADER_PLIVO_FORWARDED_FROM),
) -> ForwardingHeaders:
    """Build the router's input from what LiveKit exposes (SC-155).

    ``lk.sip.GetRemoteHeaders`` is read first and the ``sip.h.*`` attributes are the fallback.
    Experiment E-01 (local LiveKit SIP v1.23.0, 2026-11-09) showed that for a header repeated on
    several lines both of those return only the last line, while the trunk's explicit
    ``headers_to_attributes`` map returns only the first line, and that non-``X-`` names are
    accepted in that map despite the documentation. The two views are combined: the explicit-map
    value is the top line and the other value the bottom line, and both parsers read a line list
    in top-to-bottom order. That keeps the earliest party in both headers (the bottom ``Diversion``
    line, the first ``History-Info`` line). Middle lines of a header sent on three or more lines
    cannot be seen through LiveKit. Inbound trunks must set ``include_headers: SIP_ALL_HEADERS``
    and map ``Diversion`` and ``History-Info`` to the two attribute names defined in this module.
    """
    rpc = {name.lower(): value for name, value in (rpc_headers or {}).items()}
    attrs = {name.lower(): value for name, value in attributes.items()}

    def header_lines(header_name: str, explicit_attribute: str) -> tuple[str, ...]:
        bottom = rpc.get(header_name) or attrs.get(f"{ATTR_HEADER_PREFIX}{header_name}")
        return _deduplicated([attrs.get(explicit_attribute.lower()), bottom])

    custom: dict[str, str] = {}
    for name in custom_header_names:
        lowered = name.lower()
        value = rpc.get(lowered) or attrs.get(f"{ATTR_HEADER_PREFIX}{lowered}")
        if value:
            custom[lowered] = value
    return ForwardingHeaders(
        diversion=header_lines("diversion", ATTR_EXPLICIT_DIVERSION),
        history_info=header_lines("history-info", ATTR_EXPLICIT_HISTORY_INFO),
        custom=custom,
    )


def inbound_call_from_livekit(
    attributes: Mapping[str, str],
    rpc_headers: Mapping[str, str] | None,
    custom_header_names: Iterable[str] = (CUSTOM_HEADER_ORIGINAL_CALLED, CUSTOM_HEADER_PLIVO_FORWARDED_FROM),
) -> InboundCall:
    """Build the router input from a SIP participant's attributes and the RPC reply.

    ``sip.trunkID`` is set by LiveKit after its own trunk matching, so it is not caller-controlled.
    Header values can only reach the ``sip.h.*`` namespace or explicitly mapped attribute names.
    """
    return InboundCall(
        trunk_id=attributes.get(ATTR_TRUNK_ID),
        called_number=attributes.get(ATTR_CALLED_NUMBER),
        caller_number=attributes.get(ATTR_CALLER_NUMBER),
        headers=forwarding_headers_from_livekit(rpc_headers, attributes, custom_header_names),
    )


# ---------------------------------------------------------------------------------------------
# Trust policy
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TrunkPolicy:
    """What the router will accept from one LiveKit inbound trunk (SC-072).

    ``allowed_networks`` documents the addresses configured as the trunk's LiveKit
    ``allowed_addresses``. LiveKit does the enforcement at the SIP layer, and the worker does not
    normally learn the source address. If an address is supplied it must also be in this list.
    """

    trunk_id: str
    provider: TrunkProvider
    trust_forwarding_headers: bool
    allowed_networks: tuple[str, ...] = ()
    custom_header_names: tuple[str, ...] = ()
    byot_tenant_id: str | None = None
    byot_owned_numbers: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not self.trunk_id:
            raise ValueError("trunk_id must not be empty")
        for network in self.allowed_networks:
            ipaddress.ip_network(network, strict=False)
        if self.provider == "BYOT":
            if not self.byot_tenant_id or not self.byot_owned_numbers:
                raise ValueError("a BYOT trunk needs byot_tenant_id and byot_owned_numbers")
        elif self.byot_tenant_id or self.byot_owned_numbers:
            raise ValueError("only a BYOT trunk may name byot_tenant_id or byot_owned_numbers")
        object.__setattr__(
            self,
            "byot_owned_numbers",
            frozenset(_require_e164(number) for number in self.byot_owned_numbers),
        )

    def source_allowed(self, source_ip: str | None) -> bool:
        if source_ip is None or not self.allowed_networks:
            return True
        try:
            address = ipaddress.ip_address(source_ip)
        except ValueError:
            return False
        return any(
            address in ipaddress.ip_network(network, strict=False) for network in self.allowed_networks
        )


def _require_e164(number: str) -> str:
    normalized = normalize_e164(number)
    if normalized is None:
        raise ValueError("configured number is not a valid phone number")
    return normalized


class TrunkRegistry:
    """The allow-list of trunks the router will take calls from. Unknown trunks get nothing."""

    def __init__(self, policies: Iterable[TrunkPolicy]) -> None:
        self._policies: dict[str, TrunkPolicy] = {}
        for policy in policies:
            if policy.trunk_id in self._policies:
                raise ValueError("duplicate trunk_id in the allow-list")
            self._policies[policy.trunk_id] = policy

    def get(self, trunk_id: str | None) -> TrunkPolicy | None:
        if trunk_id is None:
            return None
        return self._policies.get(trunk_id)


# ---------------------------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InboundCall:
    """What the worker knows about an INVITE when it decides whether to answer."""

    trunk_id: str | None
    called_number: str | None
    headers: ForwardingHeaders = field(default_factory=ForwardingHeaders)
    caller_number: str | None = None
    source_ip: str | None = None


@dataclass(frozen=True, slots=True)
class TenantRoute:
    """The call belongs to this tenant, with the directory entry the worker needs next."""

    tenant_id: str
    active_fact_graph_id: str
    cache_name: str | None
    voice_model_id: str
    prosody: Mapping[str, object]
    source: RoutingSource
    trunk_provider: TrunkProvider
    trunk_id: str
    matched_number: str
    called_e164: str | None
    diverted_from_e164: str | None
    diversion_reason: DiversionReason | None
    trusted_source: bool
    # Every forwarding party seen in trusted headers, for the loop guard (Doc 08:30).
    forwarding_numbers: tuple[str, ...]
    anomalies: tuple[str, ...]
    lookups: int
    elapsed_ms: float

    def routing_context(self) -> dict[str, object]:
        """The ``routing`` object of ``sip-session-context.v1.json``."""
        return {
            "source": self.source,
            "diverted_from_e164": self.diverted_from_e164,
            "diversion_reason": self.diversion_reason,
            "trusted_source": self.trusted_source,
        }


@dataclass(frozen=True, slots=True)
class NoRoute:
    """The call must not be answered as any tenant (SC-155 ends it before answer)."""

    reason: NoRouteReason
    anomalies: tuple[str, ...]
    lookups: int
    elapsed_ms: float


@dataclass(frozen=True, slots=True)
class RouterConfig:
    """Time limits for the directory lookups on the call path (SC-005 targets the 1 to 2 ms range)."""

    lookup_timeout_seconds: float = 0.05
    total_budget_seconds: float = 0.25
    max_retries: int = 1

    def __post_init__(self) -> None:
        if self.lookup_timeout_seconds <= 0 or self.total_budget_seconds <= 0 or self.max_retries < 0:
            raise ValueError("timeouts must be positive and retries must not be negative")


class HashReader(Protocol):
    """The one Redis operation the router needs (FR-18: the directory entry is a hash)."""

    def hgetall(self, name: str) -> Awaitable[Mapping[str | bytes, str | bytes]]: ...


class _LookupUnavailableError(Exception):
    """The directory could not answer inside the budget."""


@dataclass(frozen=True, slots=True)
class _DirectoryEntry:
    tenant_id: str
    active_fact_graph_id: str
    cache_name: str | None
    voice_model_id: str
    prosody: Mapping[str, object]


def _text(value: str | bytes) -> str:
    return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value


def _decode_entry(raw: Mapping[str | bytes, str | bytes]) -> _DirectoryEntry | None:
    """Read a directory hash. Anything incomplete or not of the agreed shape is not a tenant."""
    fields = {_text(name): _text(value) for name, value in raw.items()}
    tenant_id = fields.get("tenant_id", "")
    fact_graph_id = fields.get("active_fact_graph_id", "")
    voice_model_id = fields.get("voice_model_id", "")
    prosody_text = fields.get("prosody")
    if not _UUID_PATTERN.fullmatch(tenant_id) or not _UUID_PATTERN.fullmatch(fact_graph_id):
        return None
    if not voice_model_id or prosody_text is None:
        return None
    try:
        prosody = json.loads(prosody_text)
    except json.JSONDecodeError:
        return None
    if not isinstance(prosody, dict):
        return None
    return _DirectoryEntry(
        tenant_id=tenant_id,
        active_fact_graph_id=fact_graph_id,
        cache_name=fields.get("cache_name") or None,
        voice_model_id=voice_model_id,
        prosody=prosody,
    )


def _mask(e164: str | None) -> str:
    """A phone number safe to put in a log line."""
    if not e164:
        return "-"
    return f"{e164[:3]}{'*' * max(len(e164) - 7, 1)}{e164[-4:]}"


@dataclass(slots=True)
class _Tally:
    started: float
    deadline: float
    lookups: int = 0
    anomalies: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _HeaderCandidates:
    forwarding_numbers: tuple[str, ...]
    earliest: ForwardingHop | None
    by_priority: tuple[tuple[RoutingSource, tuple[ForwardingHop, ...]], ...]


class SipDiversionRouter:
    """Decides which tenant, if any, an inbound call belongs to, before it is answered."""

    def __init__(
        self,
        directory: HashReader,
        trunks: TrunkRegistry,
        shared_ingress_numbers: Iterable[str] = (),
        config: RouterConfig | None = None,
    ) -> None:
        self._directory = directory
        self._trunks = trunks
        self._shared_ingress = frozenset(_require_e164(number) for number in shared_ingress_numbers)
        self._config = config or RouterConfig()

    async def resolve(self, call: InboundCall) -> TenantRoute | NoRoute:
        """Return the tenant route or the reason there is none. Never raises for bad input."""
        started = time.perf_counter()
        tally = _Tally(started=started, deadline=started + self._config.total_budget_seconds)
        policy = self._trunks.get(call.trunk_id)
        if policy is None:
            # SC-072: nothing about a trunk we do not know is read, and Redis is not touched.
            return self._no_route("UNKNOWN_TRUNK", tally)
        if not policy.source_allowed(call.source_ip):
            return self._no_route("SOURCE_NOT_ALLOWED", tally)
        called = normalize_e164(call.called_number)
        if call.called_number and called is None:
            tally.anomalies.append("called_number_unparseable")
        candidates = self._header_candidates(call, policy, called, tally)
        try:
            if policy.provider == "BYOT":
                return await self._resolve_byot(policy, called, candidates, tally)
            return await self._resolve_standard(policy, called, candidates, tally)
        except _LookupUnavailableError:
            logger.warning(
                "sip routing lookup unavailable: trunk=%s called=%s", policy.trunk_id, _mask(called)
            )
            return self._no_route("LOOKUP_UNAVAILABLE", tally)

    def _header_candidates(
        self,
        call: InboundCall,
        policy: TrunkPolicy,
        called: str | None,
        tally: _Tally,
    ) -> _HeaderCandidates:
        if not policy.trust_forwarding_headers:
            if call.headers.diversion or call.headers.history_info or call.headers.custom:
                tally.anomalies.append("forwarding_headers_ignored_untrusted_trunk")
            return _HeaderCandidates(forwarding_numbers=(), earliest=None, by_priority=())

        diversion = parse_diversion(call.headers.diversion)
        if diversion.malformed:
            tally.anomalies.append("diversion_malformed")
        history = parse_history_info(call.headers.history_info)
        if history.malformed:
            tally.anomalies.append("history_info_malformed")

        custom_hops: list[ForwardingHop] = []
        for name in policy.custom_header_names:
            value = call.headers.custom.get(name.lower())
            if value is None:
                continue
            parsed = parse_custom_header(value)
            if parsed.malformed:
                tally.anomalies.append("custom_header_malformed")
                continue
            custom_hops.extend(parsed.hops)

        by_priority: tuple[tuple[RoutingSource, tuple[ForwardingHop, ...]], ...] = (
            (SOURCE_DIVERSION, _without_called(diversion.hops, called)),
            (SOURCE_HISTORY_INFO, _without_called(history.hops, called)),
            (SOURCE_CPAAS_HEADER, _without_called(tuple(custom_hops), called)),
        )
        earliest = next((hops[0] for _, hops in by_priority if hops), None)
        return _HeaderCandidates(
            # The loop guard needs every party the trusted headers named, even the called number.
            forwarding_numbers=_deduplicated(
                hop.number for hop in (*diversion.hops, *history.hops, *custom_hops)
            ),
            earliest=earliest,
            by_priority=by_priority,
        )

    async def _resolve_standard(
        self,
        policy: TrunkPolicy,
        called: str | None,
        candidates: _HeaderCandidates,
        tally: _Tally,
    ) -> TenantRoute | NoRoute:
        if called is not None and called not in self._shared_ingress:
            entry = await self._fetch(called, tally)
            if entry is not None:
                earliest = candidates.earliest
                return self._route(
                    entry,
                    SOURCE_DEDICATED_DID,
                    policy,
                    matched=called,
                    called=called,
                    diverted_from=earliest.number if earliest else None,
                    reason=earliest.reason if earliest else None,
                    candidates=candidates,
                    tally=tally,
                )
        for source, hops in candidates.by_priority:
            for hop in hops[:MAX_LOOKUP_CANDIDATES_PER_PRIORITY]:
                entry = await self._fetch(hop.number, tally)
                if entry is not None:
                    return self._route(
                        entry,
                        source,
                        policy,
                        matched=hop.number,
                        called=called,
                        diverted_from=hop.number,
                        reason=hop.reason,
                        candidates=candidates,
                        tally=tally,
                    )
        return self._no_route("NO_TENANT", tally)

    async def _resolve_byot(
        self,
        policy: TrunkPolicy,
        called: str | None,
        candidates: _HeaderCandidates,
        tally: _Tally,
    ) -> TenantRoute | NoRoute:
        """BYOT tenants are limited to numbers they own (SC-072), whatever a header claims."""
        owned = policy.byot_owned_numbers
        attempts: list[tuple[str, ForwardingHop | None]] = []
        owned_hops: list[ForwardingHop] = []
        for _, hops in candidates.by_priority:
            for hop in hops[:MAX_LOOKUP_CANDIDATES_PER_PRIORITY]:
                if hop.number in owned:
                    owned_hops.append(hop)
                else:
                    tally.anomalies.append("byot_header_number_not_owned")
        if called is not None and called in owned:
            attempts.append((called, owned_hops[0] if owned_hops else None))
        attempts.extend((hop.number, hop) for hop in owned_hops)
        if not attempts:
            return self._no_route("BYOT_NUMBER_NOT_OWNED", tally)
        for number, source_hop in attempts:
            entry = await self._fetch(number, tally)
            if entry is None:
                continue
            if entry.tenant_id != policy.byot_tenant_id:
                # A number on this trunk's owned list maps to another tenant: configuration
                # drift or an attack. Never answer as the other tenant.
                return self._no_route("BYOT_TENANT_MISMATCH", tally)
            return self._route(
                entry,
                SOURCE_BYOT_TRUNK,
                policy,
                matched=number,
                called=called,
                diverted_from=source_hop.number if source_hop is not None else None,
                reason=source_hop.reason if source_hop is not None else None,
                candidates=candidates,
                tally=tally,
            )
        return self._no_route("NO_TENANT", tally)

    async def _fetch(self, number: str, tally: _Tally) -> _DirectoryEntry | None:
        """Read one directory entry, retrying once inside the budget. Fails closed on outage."""
        key = directory_key(number)
        for _attempt in range(self._config.max_retries + 1):
            remaining = tally.deadline - time.perf_counter()
            if remaining <= 0:
                raise _LookupUnavailableError
            timeout = min(self._config.lookup_timeout_seconds, remaining)
            tally.lookups += 1
            raw = await self._read_with_timeout(key, timeout)
            if raw is not None:
                if not raw:
                    return None
                entry = _decode_entry(raw)
                if entry is None:
                    tally.anomalies.append("corrupt_directory_entry")
                    logger.error("corrupt directory entry for %s", _mask(number))
                return entry
        raise _LookupUnavailableError

    async def _read_with_timeout(
        self, key: str, limit_seconds: float
    ) -> Mapping[str | bytes, str | bytes] | None:
        """One attempt. ``None`` means this attempt failed; an empty mapping means no such key."""
        try:
            async with asyncio.timeout(limit_seconds):
                return await self._directory.hgetall(key)
        except TimeoutError:
            logger.warning("directory lookup timed out after %.0f ms", limit_seconds * 1000)
        except Exception as error:
            # Any client failure means the same thing here: this attempt produced no answer.
            logger.warning("directory lookup failed: %s", type(error).__name__)
        return None

    @staticmethod
    def _route(
        entry: _DirectoryEntry,
        source: RoutingSource,
        policy: TrunkPolicy,
        *,
        matched: str,
        called: str | None,
        diverted_from: str | None,
        reason: DiversionReason | None,
        candidates: _HeaderCandidates,
        tally: _Tally,
    ) -> TenantRoute:
        elapsed_ms = (time.perf_counter() - tally.started) * 1000
        logger.info(
            "sip call routed: source=%s tenant=%s matched=%s lookups=%d elapsed_ms=%.3f",
            source,
            entry.tenant_id,
            _mask(matched),
            tally.lookups,
            elapsed_ms,
        )
        return TenantRoute(
            tenant_id=entry.tenant_id,
            active_fact_graph_id=entry.active_fact_graph_id,
            cache_name=entry.cache_name,
            voice_model_id=entry.voice_model_id,
            prosody=entry.prosody,
            source=source,
            trunk_provider=policy.provider,
            trunk_id=policy.trunk_id,
            matched_number=matched,
            called_e164=called,
            diverted_from_e164=diverted_from,
            diversion_reason=reason,
            trusted_source=policy.trust_forwarding_headers,
            forwarding_numbers=candidates.forwarding_numbers,
            anomalies=tuple(tally.anomalies),
            lookups=tally.lookups,
            elapsed_ms=elapsed_ms,
        )

    @staticmethod
    def _no_route(reason: NoRouteReason, tally: _Tally) -> NoRoute:
        elapsed_ms = (time.perf_counter() - tally.started) * 1000
        logger.info(
            "sip call not routed: reason=%s anomalies=%s lookups=%d elapsed_ms=%.3f",
            reason,
            ",".join(tally.anomalies) or "-",
            tally.lookups,
            elapsed_ms,
        )
        return NoRoute(
            reason=reason, anomalies=tuple(tally.anomalies), lookups=tally.lookups, elapsed_ms=elapsed_ms
        )


def _without_called(hops: tuple[ForwardingHop, ...], called: str | None) -> tuple[ForwardingHop, ...]:
    """Drop the ingress number itself and repeated numbers, keeping earliest-first order."""
    seen: set[str] = set()
    kept: list[ForwardingHop] = []
    for hop in hops:
        if hop.number == called or hop.number in seen:
            continue
        seen.add(hop.number)
        kept.append(hop)
    return tuple(kept)


# ---------------------------------------------------------------------------------------------
# Loop guard (Doc 08:30, SC-158)
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class HumanBypassDecision:
    """Whether a failed AI path may bridge to the human, or must announce and alert instead."""

    action: BypassAction
    target_e164: str | None
    reason: str


def plan_human_bypass(
    route: TenantRoute,
    fallback_human_e164: str,
    owner_forwarded_numbers: Iterable[str] = (),
) -> HumanBypassDecision:
    """Apply the loop guard before any transfer to ``fallback_human_e164`` (Doc 08:30).

    Never bridge back to a number that forwarded this call, because the carrier would forward it
    straight back to us. The forwarded-from headers only cover carriers that send them, and
    P0-V4 Q4 showed they cannot be relied on, so the tenant's stored forwarding numbers are
    compared too. The result is either a bridge target or an instruction to play the
    pre-cached announcement and alert the owner.
    """
    target = normalize_e164(fallback_human_e164)
    if target is None:
        return HumanBypassDecision(
            action="ANNOUNCE_AND_ALERT", target_e164=None, reason="FALLBACK_NUMBER_INVALID"
        )
    stored = {number for number in (normalize_e164(raw) for raw in owner_forwarded_numbers) if number}
    comparisons: tuple[tuple[str, str], ...] = (
        (route.called_e164 or "", "FALLBACK_IS_CALLED_NUMBER"),
        (route.matched_number, "FALLBACK_IS_FORWARDED_NUMBER"),
        (route.diverted_from_e164 or "", "FALLBACK_IS_FORWARDED_NUMBER"),
    )
    for number, reason in comparisons:
        if number and number == target:
            return HumanBypassDecision(action="ANNOUNCE_AND_ALERT", target_e164=None, reason=reason)
    if target in route.forwarding_numbers:
        return HumanBypassDecision(
            action="ANNOUNCE_AND_ALERT", target_e164=None, reason="FALLBACK_IN_FORWARDING_CHAIN"
        )
    if target in stored:
        return HumanBypassDecision(
            action="ANNOUNCE_AND_ALERT", target_e164=None, reason="FALLBACK_IS_STORED_OWNER_NUMBER"
        )
    return HumanBypassDecision(action="BRIDGE_TO_HUMAN", target_e164=target, reason="NO_LOOP_DETECTED")
