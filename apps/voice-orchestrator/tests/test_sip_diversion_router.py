"""Tests for the SIP tenant router (brief P0-S4, Doc 04 section 2.1, SC-071, SC-072, SC-155, SC-173)."""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Mapping
from typing import Any, cast

import pytest
from pipeline.sip_diversion_router import (
    CUSTOM_HEADER_ORIGINAL_CALLED,
    ForwardingHeaders,
    ForwardingHop,
    HashReader,
    InboundCall,
    NoRoute,
    RouterConfig,
    SipDiversionRouter,
    TenantRoute,
    TrunkPolicy,
    TrunkRegistry,
    directory_key,
    forwarding_headers_from_livekit,
    inbound_call_from_livekit,
    normalize_e164,
    parse_custom_header,
    parse_diversion,
    parse_history_info,
    plan_human_bypass,
)

from arohha_contracts.generated.sip_session_context_v1 import Routing

TENANT_A = "11111111-1111-4111-8111-111111111111"
TENANT_B = "22222222-2222-4222-8222-222222222222"
FACT_GRAPH_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
FACT_GRAPH_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

OWNER_A = "+919849022222"
OWNER_B = "+919701100002"
UNREGISTERED = "+919000033333"
SHARED_DID = "+914047362900"
DEDICATED_DID_B = "+918065585149"
CALLER = "+919000011111"

PLIVO_TRUNK = "ST_plivo_shared"
HEADERLESS_TRUNK = "ST_plivo_no_headers"
BYOT_TRUNK = "ST_byot_tenant_a"

PROSODY_JSON = json.dumps(
    {
        "speed": 1.04,
        "warmth_pitch": 78,
        "code_switch_ratio": 65,
        "backchannel_enabled": True,
        "breathing_pauses": True,
    }
)


def entry(tenant_id: str, fact_graph_id: str) -> dict[str, str]:
    return {
        "tenant_id": tenant_id,
        "active_fact_graph_id": fact_graph_id,
        "cache_name": "projects/p/locations/asia-south1/cachedContents/1",
        "voice_model_id": "vm_ananya_v4",
        "prosody": PROSODY_JSON,
    }


class FakeDirectory:
    """A stand-in for the Redis client. Records every key it was asked for."""

    def __init__(self, entries: Mapping[str, Mapping[str, str]] | None = None) -> None:
        self.entries = dict(entries or {})
        self.keys_read: list[str] = []
        self.raise_next = 0
        self.delay_seconds = 0.0

    async def hgetall(self, name: str) -> dict[str | bytes, str | bytes]:
        self.keys_read.append(name)
        if self.raise_next > 0:
            self.raise_next -= 1
            raise ConnectionError("synthetic connection failure")
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        return cast("dict[str | bytes, str | bytes]", dict(self.entries.get(name, {})))


def standard_directory() -> FakeDirectory:
    return FakeDirectory(
        {
            directory_key(OWNER_A): entry(TENANT_A, FACT_GRAPH_A),
            directory_key(OWNER_B): entry(TENANT_B, FACT_GRAPH_B),
            directory_key(DEDICATED_DID_B): entry(TENANT_B, FACT_GRAPH_B),
        }
    )


def registry() -> TrunkRegistry:
    return TrunkRegistry(
        [
            TrunkPolicy(
                trunk_id=PLIVO_TRUNK,
                provider="PLIVO",
                trust_forwarding_headers=True,
                allowed_networks=("15.207.90.192/31", "204.89.151.128/27"),
            ),
            TrunkPolicy(trunk_id=HEADERLESS_TRUNK, provider="PLIVO", trust_forwarding_headers=False),
            TrunkPolicy(
                trunk_id=BYOT_TRUNK,
                provider="BYOT",
                trust_forwarding_headers=True,
                custom_header_names=(CUSTOM_HEADER_ORIGINAL_CALLED,),
                byot_tenant_id=TENANT_A,
                byot_owned_numbers=frozenset({OWNER_A, "+914049990000"}),
            ),
        ]
    )


def router(
    directory: HashReader,
    *,
    shared: tuple[str, ...] = (SHARED_DID,),
    config: RouterConfig | None = None,
) -> SipDiversionRouter:
    return SipDiversionRouter(directory, registry(), shared_ingress_numbers=shared, config=config)


def forwarding(headers: Mapping[str, object]) -> ForwardingHeaders:
    return ForwardingHeaders(**cast("dict[str, Any]", headers))


def shared_call(**headers: object) -> InboundCall:
    return InboundCall(trunk_id=PLIVO_TRUNK, called_number=SHARED_DID, headers=forwarding(headers))


# ---------------------------------------------------------------------------------------------
# Number normalization (SC-071)
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+919849022222", "+919849022222"),
        ("919849022222", "+919849022222"),
        ("09849022222", "+919849022222"),
        ("9849022222", "+919849022222"),
        ("+91 98490 22222", "+919849022222"),
        ("+91-98490-22222", "+919849022222"),
        ("(+91) 98490.22222", "+919849022222"),
        ("00919849022222", "+919849022222"),
        ("+9109849022222", "+919849022222"),
        ("04047362900", "+914047362900"),
        ("914047362900", "+914047362900"),
        ("040 4736 2900", "+914047362900"),
        ("4047362900", "+914047362900"),
        ("+14155552671", "+14155552671"),
    ],
)
def test_numbers_are_normalized_to_e164(raw: str, expected: str) -> None:
    assert normalize_e164(raw) == expected


@pytest.mark.parametrize(
    ("raw", "context", "expected"),
    [
        ("04047362900", "+91", "+914047362900"),
        ("47362900", "+9140", "+914047362900"),
        ("9849022222", "+91", "+919849022222"),
        ("9849022222", "ims.mnc045.mcc404.3gppnetwork.org", "+919849022222"),
        ("2025550123", "+1", "+12025550123"),
        ("02025550123", "+1", None),
        ("9849022222", "+abc", None),
    ],
)
def test_phone_context_is_applied(raw: str, context: str, expected: str | None) -> None:
    assert normalize_e164(raw, phone_context=context) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "anonymous",
        "+",
        "+abc",
        "12345",
        "14155552671",  # eleven digits without a trunk zero could be anything
        "+91984902222",  # one digit short
        "+9198490222222",  # one digit long
        "0000000000",  # ten digits starting with zero is not a national number
        "+919849022222\r\nX-Injected: 1",
        "+919849022222\x00",
        "+९१९८४९०२२२२२",  # Devanagari digits must not be converted
        "٩٨٤٩٠٢٢٢٢٢",  # Arabic-Indic digits
        "９８４９０２２２２２",  # noqa: RUF001 - full-width digits must be refused, that is the test
        "+" + "9" * 70,
    ],
)
def test_unusable_numbers_are_refused(raw: str | None) -> None:
    assert normalize_e164(raw) is None


# ---------------------------------------------------------------------------------------------
# Diversion (RFC 5806)
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "number", "reason"),
    [
        ("<tel:+919849022222>;reason=no-answer", OWNER_A, "no-answer"),
        ("<sip:+919849022222@10.50.1.12>;reason=no-answer;counter=1", OWNER_A, "no-answer"),
        ('"Sri Sai, Dental" <sip:+919849022222@host>;reason=user-busy', OWNER_A, "busy"),
        ("tel:+919849022222;reason=unconditional", OWNER_A, "unconditional"),
        ("sip:+919849022222@host;reason=no-answer", OWNER_A, "no-answer"),
        ("<sip:09849022222@ims.jio.com;user=phone>", OWNER_A, None),
        ("<sip:9849022222@ims.jio.com>;reason=unavailable", OWNER_A, "unavailable"),
        ("<sip:%2B919849022222@host>", OWNER_A, None),
        ("<sip:+919849022222;npdi;rn=+919849000000@host;user=phone>", OWNER_A, None),
        ("<tel:+91-98-490-22222>", OWNER_A, None),
        ("<tel:04047362900;phone-context=+91>", "+914047362900", None),
        ("tel:04047362900;phone-context=+91", "+914047362900", None),
        ('<tel:+919849022222>;reason="user-busy"', OWNER_A, "busy"),
        ("<tel:+919849022222>;reason=time-of-day", OWNER_A, "unknown"),
        ("<tel:+919849022222>;reason=deflection", OWNER_A, "unknown"),
        ("<tel:+919849022222>;reason=out-of-service", OWNER_A, "unavailable"),
        ("<sips:+919849022222@host>;reason=no-answer", OWNER_A, "no-answer"),
    ],
)
def test_diversion_forms_are_parsed(header: str, number: str, reason: str | None) -> None:
    parsed = parse_diversion([header])
    assert not parsed.malformed
    assert parsed.hops == (ForwardingHop(number=number, reason=reason),)  # type: ignore[arg-type]


def test_diversion_comma_list_is_earliest_first() -> None:
    # RFC 5806 section 9.3.2: top=last, bottom=first. The original called number is the bottom one.
    parsed = parse_diversion(["<tel:+919701100002>;reason=user-busy, <tel:+919849022222>;reason=no-answer"])
    assert [hop.number for hop in parsed.hops] == [OWNER_A, OWNER_B]
    assert parsed.hops[0].reason == "no-answer"


def test_diversion_repeated_lines_are_earliest_first() -> None:
    parsed = parse_diversion(["<tel:+919701100002>;reason=user-busy", "<tel:+919849022222>;reason=no-answer"])
    assert [hop.number for hop in parsed.hops] == [OWNER_A, OWNER_B]


def test_diversion_entries_that_are_not_phone_numbers_are_skipped() -> None:
    parsed = parse_diversion(
        ["<sip:anonymous@anonymous.invalid>;privacy=full, <tel:+919849022222>;reason=busy"]
    )
    assert not parsed.malformed
    assert [hop.number for hop in parsed.hops] == [OWNER_A]


def test_extension_identities_are_skipped_not_routed() -> None:
    parsed = parse_diversion(["<tel:+919849022222;ext=12>;reason=no-answer"])
    assert not parsed.malformed
    assert parsed.hops == ()


MALFORMED_DIVERSION_HEADERS = [
    "<tel:+919849022222",
    '"unterminated <tel:+919849022222>',
    "tel:+919849022222>",
    "<tel:+919849022222> junk",
    "<http://example.com/+919849022222>",
    "<tel:>",
    "<sip:+919849022222:secret@host>",
    "<sip:@host>",
    "<tel:+919849022222>;=broken",
    '<tel:+919849022222>;reason=a b=c;"x',
    "<<tel:+919849022222>>",
    "<tel:+919849022222>,,<tel:+919701100002>",
    "<tel:+919849022222>,",
    "<tel:+919849022222>\r\nDiversion: <tel:+919701100002>",
    "<tel:+919849022222>\x00",
    "<tel:+९१९८४९०२२२२२>",
    "<tel:+919849022222>;reason=no-answer" + ", <tel:+919701100002>" * 16,
    "<sip:+919849022222@host;bad\x7f=1>",
    "tel:+919849022222?Reason=x",
]


@pytest.mark.parametrize("header", MALFORMED_DIVERSION_HEADERS)
def test_malformed_diversion_is_flagged(header: str) -> None:
    parsed = parse_diversion([header])
    assert parsed.malformed
    assert parsed.hops == ()


def test_one_damaged_line_voids_the_whole_diversion_header() -> None:
    parsed = parse_diversion(["<tel:+919849022222>;reason=no-answer", "<tel:+919701100002"])
    assert parsed.malformed
    assert parsed.hops == ()


def test_oversized_header_value_is_malformed() -> None:
    assert parse_diversion(["<tel:+919849022222>;x=" + "a" * 5000]).malformed


def test_blank_header_lines_are_ignored_not_malformed() -> None:
    parsed = parse_diversion(["", "   "])
    assert not parsed.malformed
    assert parsed.hops == ()


# ---------------------------------------------------------------------------------------------
# History-Info (RFC 7044)
# ---------------------------------------------------------------------------------------------


def test_history_info_doc04_example() -> None:
    parsed = parse_history_info(["<sip:+919849022222@ims.airtel.in?Reason=SIP%3Bcause%3D486>;index=1"])
    assert not parsed.malformed
    assert parsed.hops == (ForwardingHop(number=OWNER_A, reason="busy"),)


def test_history_info_lowest_index_is_earliest_even_when_out_of_order() -> None:
    parsed = parse_history_info(
        [
            "<sip:+914047362900@gw;user=phone>;index=1.1.1,"
            "<sip:+919849022222@ims>;index=1,"
            "<sip:+919701100002@ims>;index=1.1"
        ]
    )
    assert [hop.number for hop in parsed.hops] == [OWNER_A, OWNER_B, SHARED_DID]


def test_history_info_indexes_sort_numerically_not_as_text() -> None:
    parsed = parse_history_info(
        ["<sip:+919701100002@b>;index=1.10,<sip:+919849022222@a>;index=1.9,<sip:+919000033333@c>;index=1"]
    )
    assert [hop.number for hop in parsed.hops] == [UNREGISTERED, OWNER_A, OWNER_B]


def test_history_info_repeated_lines_are_merged_by_index() -> None:
    parsed = parse_history_info(["<sip:+919701100002@b>;index=1.1", "<sip:+919849022222@a>;index=1"])
    assert [hop.number for hop in parsed.hops] == [OWNER_A, OWNER_B]


def test_history_info_duplicate_indexes_keep_received_order() -> None:
    parsed = parse_history_info(["<sip:+919849022222@a>;index=1.1,<sip:+919701100002@b>;index=1.1"])
    assert [hop.number for hop in parsed.hops] == [OWNER_A, OWNER_B]


def test_history_info_gap_index_is_tolerated() -> None:
    parsed = parse_history_info(["<sip:+919849022222@a>;index=1,<sip:+914047362900@b>;index=1.0.1"])
    assert not parsed.malformed
    assert parsed.hops[0].number == OWNER_A


def test_history_info_cause_param_on_next_entry_gives_the_reason() -> None:
    parsed = parse_history_info(
        ["<sip:+919849022222@a>;index=1,<sip:+914047362900@b;cause=408>;index=1.1;mp=1"]
    )
    assert parsed.hops[0] == ForwardingHop(number=OWNER_A, reason="no-answer")


def test_history_info_non_number_entries_are_skipped() -> None:
    parsed = parse_history_info(["<sip:alice@a>;index=1,<sip:+919849022222@b>;index=1.1"])
    assert not parsed.malformed
    assert [hop.number for hop in parsed.hops] == [OWNER_A]


@pytest.mark.parametrize(
    "header",
    [
        "<sip:+919849022222@a>",  # no index
        "<sip:+919849022222@a>;index=",
        "<sip:+919849022222@a>;index=01",
        "<sip:+919849022222@a>;index=1.",
        "<sip:+919849022222@a>;index=.1",
        "<sip:+919849022222@a>;index=a.b",
        "<sip:+919849022222@a>;index=1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1.1",
        "<sip:+919849022222@a;index=1",
        "garbage;index=1",
    ],
)
def test_malformed_history_info_is_flagged(header: str) -> None:
    parsed = parse_history_info([header])
    assert parsed.malformed
    assert parsed.hops == ()


def test_one_bad_entry_voids_the_whole_history_info_header() -> None:
    parsed = parse_history_info(["<sip:+919849022222@a>;index=1,<sip:+914047362900@b>"])
    assert parsed.malformed


# ---------------------------------------------------------------------------------------------
# Custom header and LiveKit wiring
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["+919849022222", "09849022222", "<tel:+919849022222>", "<sip:+919849022222@host>", "tel:+919849022222"],
)
def test_custom_header_forms(value: str) -> None:
    assert parse_custom_header(value).hops == (ForwardingHop(number=OWNER_A),)


@pytest.mark.parametrize(
    "value", ["not-a-number", "<tel:+919849022222", "<tel:+919849022222>,<tel:+919701100002>"]
)
def test_custom_header_malformed(value: str) -> None:
    assert parse_custom_header(value).malformed


def test_livekit_rpc_value_is_preferred_over_the_attribute() -> None:
    headers = forwarding_headers_from_livekit(
        {"Diversion": "<tel:+919849022222>"},
        {"sip.h.diversion": "<tel:+919701100002>"},
    )
    assert headers.diversion == ("<tel:+919849022222>",)


def test_livekit_attribute_is_used_when_the_rpc_has_nothing() -> None:
    headers = forwarding_headers_from_livekit(None, {"sip.h.history-info": "<sip:+919849022222@a>;index=1"})
    assert headers.history_info == ("<sip:+919849022222@a>;index=1",)


def test_livekit_header_names_match_case_insensitively() -> None:
    headers = forwarding_headers_from_livekit(
        {"HISTORY-INFO": "x", "x-original-called-number": "+919849022222"}, {}
    )
    assert headers.history_info == ("x",)
    assert headers.custom == {"x-original-called-number": "+919849022222"}


def test_explicit_map_value_is_the_top_line_and_rpc_the_bottom() -> None:
    headers = forwarding_headers_from_livekit(
        {"Diversion": "<tel:+919849022222>"},
        {"arohha.sip.diversion.first": "<tel:+919701100002>", "sip.h.diversion": "<tel:+919849022222>"},
    )
    assert headers.diversion == ("<tel:+919701100002>", "<tel:+919849022222>")
    assert [hop.number for hop in parse_diversion(headers.diversion).hops] == [OWNER_A, OWNER_B]


def test_identical_views_collapse_to_one_line() -> None:
    headers = forwarding_headers_from_livekit(
        {"Diversion": "<tel:+919849022222>"},
        {"arohha.sip.diversion.first": "<tel:+919849022222>"},
    )
    assert headers.diversion == ("<tel:+919849022222>",)


def test_inbound_call_is_built_from_livekit_attributes() -> None:
    call = inbound_call_from_livekit(
        {
            "sip.trunkID": PLIVO_TRUNK,
            "sip.trunkPhoneNumber": SHARED_DID,
            "sip.phoneNumber": CALLER,
            "sip.h.diversion": "<tel:+919849022222>;reason=no-answer",
        },
        None,
    )
    assert call.trunk_id == PLIVO_TRUNK
    assert call.called_number == SHARED_DID
    assert call.caller_number == CALLER
    assert call.headers.diversion == ("<tel:+919849022222>;reason=no-answer",)


# ---------------------------------------------------------------------------------------------
# Trust: forged headers from untrusted sources (SC-072). The rejection trigger for this role.
# ---------------------------------------------------------------------------------------------

FORGED_HEADER_SETS = [
    {"diversion": ("<tel:+919849022222>;reason=no-answer",)},
    {"history_info": ("<sip:+919849022222@evil>;index=1",)},
    {"custom": {"x-original-called-number": "+919849022222"}},
]


@pytest.mark.parametrize("headers", FORGED_HEADER_SETS)
async def test_forged_header_from_unknown_trunk_cannot_route(headers: dict[str, object]) -> None:
    directory = standard_directory()
    call = InboundCall(trunk_id="ST_attacker", called_number=SHARED_DID, headers=forwarding(headers))
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "UNKNOWN_TRUNK"
    # Nothing about the attacker's call may even reach the directory.
    assert directory.keys_read == []


async def test_call_with_no_trunk_id_is_refused() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(InboundCall(trunk_id=None, called_number=OWNER_A))
    assert isinstance(decision, NoRoute)
    assert decision.reason == "UNKNOWN_TRUNK"
    assert directory.keys_read == []


@pytest.mark.parametrize("headers", FORGED_HEADER_SETS)
async def test_headers_from_a_trunk_not_trusted_for_headers_are_ignored(headers: dict[str, object]) -> None:
    directory = standard_directory()
    call = InboundCall(trunk_id=HEADERLESS_TRUNK, called_number=SHARED_DID, headers=forwarding(headers))
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"
    assert "forwarding_headers_ignored_untrusted_trunk" in decision.anomalies
    assert directory_key(OWNER_A) not in directory.keys_read


async def test_forged_diversion_cannot_move_a_dedicated_did_on_an_untrusted_trunk() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=HEADERLESS_TRUNK,
        called_number=DEDICATED_DID_B,
        headers=ForwardingHeaders(diversion=("<tel:+919849022222>",)),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "DEDICATED_DID"
    assert decision.diverted_from_e164 is None
    assert decision.forwarding_numbers == ()
    assert decision.trusted_source is False


async def test_source_address_outside_the_trunk_allow_list_is_refused() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=PLIVO_TRUNK,
        called_number=SHARED_DID,
        headers=ForwardingHeaders(diversion=("<tel:+919849022222>",)),
        source_ip="203.0.113.50",
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "SOURCE_NOT_ALLOWED"
    assert directory.keys_read == []


async def test_unparseable_source_address_is_refused() -> None:
    directory = standard_directory()
    call = InboundCall(trunk_id=PLIVO_TRUNK, called_number=SHARED_DID, source_ip="not-an-ip")
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "SOURCE_NOT_ALLOWED"


async def test_source_address_inside_the_allow_list_is_accepted() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=PLIVO_TRUNK,
        called_number=SHARED_DID,
        headers=ForwardingHeaders(diversion=("<tel:+919849022222>",)),
        source_ip="204.89.151.130",
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A


async def test_custom_header_is_ignored_unless_the_trunk_policy_names_it() -> None:
    # SC-174: Zentrunk trunks do not rely on any custom header. A caller-supplied X- header on the
    # shared trunk must not route, even though the trunk is trusted for Diversion.
    directory = standard_directory()
    call = shared_call(custom={"x-original-called-number": OWNER_A})
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"
    assert directory_key(OWNER_A) not in directory.keys_read


# ---------------------------------------------------------------------------------------------
# Priority order on a trusted shared-ingress trunk (Doc 04 section 2.1)
# ---------------------------------------------------------------------------------------------


async def test_diversion_wins_over_history_info() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(
        shared_call(
            diversion=("<tel:+919849022222>;reason=no-answer",),
            history_info=("<sip:+919701100002@a>;index=1",),
        )
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.source == "DIVERSION"
    assert decision.diverted_from_e164 == OWNER_A
    assert decision.diversion_reason == "no-answer"
    assert decision.trusted_source is True
    # The shared number has no directory entry and is not looked up, so one read is enough.
    assert directory.keys_read == [directory_key(OWNER_A)]


async def test_history_info_is_used_when_diversion_is_absent() -> None:
    decision = await router(standard_directory()).resolve(
        shared_call(history_info=("<sip:+919701100002@a;user=phone?Reason=SIP%3Bcause%3D486>;index=1",))
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "HISTORY_INFO"
    assert decision.diversion_reason == "busy"


async def test_malformed_diversion_falls_to_history_info() -> None:
    decision = await router(standard_directory()).resolve(
        shared_call(
            diversion=("<tel:+919849022222",),
            history_info=("<sip:+919701100002@a>;index=1",),
        )
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "HISTORY_INFO"
    assert "diversion_malformed" in decision.anomalies


async def test_malformed_diversion_and_history_info_end_with_no_tenant() -> None:
    decision = await router(standard_directory()).resolve(
        shared_call(diversion=("<tel:+919849022222",), history_info=("garbage;index=1",))
    )
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"
    assert set(decision.anomalies) == {"diversion_malformed", "history_info_malformed"}


async def test_earliest_diversion_is_chosen_from_multiple() -> None:
    # Bottom entry is the earliest: tenant A, not tenant B.
    decision = await router(standard_directory()).resolve(
        shared_call(diversion=("<tel:+919701100002>;reason=busy, <tel:+919849022222>;reason=no-answer",))
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.matched_number == OWNER_A
    assert decision.diversion_reason == "no-answer"
    assert set(decision.forwarding_numbers) == {OWNER_A, OWNER_B}


async def test_unmapped_earliest_number_falls_to_the_next_hop() -> None:
    # A published landline forwards to the owner's registered mobile, which forwards to us.
    directory = standard_directory()
    decision = await router(directory).resolve(
        shared_call(
            diversion=("<tel:+919849022222>;reason=no-answer, <tel:+919000033333>;reason=unconditional",)
        )
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert directory.keys_read == [directory_key(UNREGISTERED), directory_key(OWNER_A)]


async def test_national_format_in_the_header_resolves_to_the_same_key() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(
        shared_call(diversion=("<sip:09849022222@ims.jio.com;user=phone>",))
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert directory.keys_read == [directory_key(OWNER_A)]


async def test_ingress_number_in_the_header_is_never_a_candidate() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(
        shared_call(history_info=("<sip:+919849022222@a>;index=1,<sip:+914047362900@b>;index=1.1",))
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert directory.keys_read == [directory_key(OWNER_A)]


async def test_call_with_only_the_ingress_number_in_headers_has_no_tenant() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(shared_call(diversion=("<tel:+914047362900>",)))
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"
    assert directory.keys_read == []


async def test_no_headers_on_a_shared_number_has_no_tenant() -> None:
    decision = await router(standard_directory()).resolve(shared_call())
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"


async def test_diversion_number_without_a_tenant_falls_through_to_history_info() -> None:
    decision = await router(standard_directory()).resolve(
        shared_call(
            diversion=("<tel:+919000033333>",),
            history_info=("<sip:+919701100002@a>;index=1",),
        )
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "HISTORY_INFO"


# ---------------------------------------------------------------------------------------------
# Dedicated DID (SC-173)
# ---------------------------------------------------------------------------------------------


async def test_dedicated_did_routes_without_any_header() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(
        InboundCall(trunk_id=PLIVO_TRUNK, called_number="918065585149")
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "DEDICATED_DID"
    assert decision.called_e164 == DEDICATED_DID_B
    assert directory.keys_read == [directory_key(DEDICATED_DID_B)]


async def test_header_cannot_move_a_dedicated_did_call_to_another_tenant() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=PLIVO_TRUNK,
        called_number=DEDICATED_DID_B,
        headers=ForwardingHeaders(diversion=("<tel:+919849022222>;reason=no-answer",)),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_B
    assert decision.source == "DEDICATED_DID"
    # The number stays visible for the call log and the loop guard, but it does not route.
    assert decision.diverted_from_e164 == OWNER_A
    assert directory.keys_read == [directory_key(DEDICATED_DID_B)]


async def test_trusted_header_routes_a_called_number_with_no_entry_of_its_own() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=PLIVO_TRUNK,
        called_number="+914049990000",
        headers=ForwardingHeaders(diversion=("<tel:+919849022222>",)),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.source == "DIVERSION"


async def test_unknown_called_number_with_no_headers_has_no_tenant() -> None:
    decision = await router(standard_directory()).resolve(
        InboundCall(trunk_id=PLIVO_TRUNK, called_number="+914049990001")
    )
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"


async def test_unparseable_called_number_is_recorded_and_headers_still_apply() -> None:
    decision = await router(standard_directory()).resolve(
        InboundCall(
            trunk_id=PLIVO_TRUNK,
            called_number="abcdef",
            headers=ForwardingHeaders(diversion=("<tel:+919849022222>",)),
        )
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert "called_number_unparseable" in decision.anomalies


# ---------------------------------------------------------------------------------------------
# BYOT limits (SC-072)
# ---------------------------------------------------------------------------------------------


async def test_byot_call_to_an_owned_number_routes_to_the_trunk_tenant() -> None:
    directory = standard_directory()
    directory.entries[directory_key("+914049990000")] = entry(TENANT_A, FACT_GRAPH_A)
    decision = await router(directory).resolve(
        InboundCall(trunk_id=BYOT_TRUNK, called_number="+914049990000")
    )
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.source == "BYOT_TRUNK"
    assert decision.trunk_provider == "BYOT"


async def test_byot_forged_diversion_to_another_tenant_is_ignored() -> None:
    directory = standard_directory()
    directory.entries[directory_key("+914049990000")] = entry(TENANT_A, FACT_GRAPH_A)
    call = InboundCall(
        trunk_id=BYOT_TRUNK,
        called_number="+914049990000",
        headers=ForwardingHeaders(diversion=(f"<tel:{OWNER_B}>",)),  # tenant B's number
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.diverted_from_e164 is None
    assert "byot_header_number_not_owned" in decision.anomalies
    assert directory_key(OWNER_B) not in directory.keys_read


async def test_byot_header_cannot_claim_a_number_it_does_not_own_even_with_no_called_match() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=BYOT_TRUNK,
        called_number=SHARED_DID,
        headers=ForwardingHeaders(diversion=(f"<tel:{OWNER_B}>",)),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, NoRoute)
    assert decision.reason == "BYOT_NUMBER_NOT_OWNED"
    assert directory.keys_read == []


async def test_byot_owned_number_in_a_header_resolves_with_byot_source() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=BYOT_TRUNK,
        called_number="+914049990001",
        headers=ForwardingHeaders(diversion=(f"<tel:{OWNER_A}>;reason=no-answer",)),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.source == "BYOT_TRUNK"
    assert decision.diverted_from_e164 == OWNER_A
    assert decision.diversion_reason == "no-answer"


async def test_byot_custom_header_is_honoured_only_when_the_policy_names_it() -> None:
    directory = standard_directory()
    call = InboundCall(
        trunk_id=BYOT_TRUNK,
        called_number="+914049990001",
        headers=ForwardingHeaders(custom={"x-original-called-number": OWNER_A}),
    )
    decision = await router(directory).resolve(call)
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.source == "BYOT_TRUNK"


async def test_byot_number_mapped_to_another_tenant_is_refused() -> None:
    directory = standard_directory()
    directory.entries[directory_key("+914049990000")] = entry(TENANT_B, FACT_GRAPH_B)
    decision = await router(directory).resolve(
        InboundCall(trunk_id=BYOT_TRUNK, called_number="+914049990000")
    )
    assert isinstance(decision, NoRoute)
    assert decision.reason == "BYOT_TENANT_MISMATCH"


# ---------------------------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------------------------


async def test_one_failed_read_is_retried_and_succeeds() -> None:
    directory = standard_directory()
    directory.raise_next = 1
    decision = await router(directory).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.lookups == 2


async def test_directory_outage_fails_closed_after_one_retry() -> None:
    directory = standard_directory()
    directory.raise_next = 10
    decision = await router(directory).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, NoRoute)
    assert decision.reason == "LOOKUP_UNAVAILABLE"
    assert decision.lookups == 2


async def test_slow_directory_times_out_within_budget() -> None:
    directory = standard_directory()
    directory.delay_seconds = 1.0
    config = RouterConfig(lookup_timeout_seconds=0.01, total_budget_seconds=0.05, max_retries=1)
    decision = await router(directory, config=config).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, NoRoute)
    assert decision.reason == "LOOKUP_UNAVAILABLE"
    assert decision.elapsed_ms < 500


async def test_exhausted_budget_stops_further_lookups() -> None:
    directory = standard_directory()
    directory.delay_seconds = 0.02
    config = RouterConfig(lookup_timeout_seconds=0.5, total_budget_seconds=0.03, max_retries=0)
    decision = await router(directory, config=config).resolve(
        shared_call(diversion=("<tel:+919000033333>, <tel:+919000033334>, <tel:+919000033335>",))
    )
    assert isinstance(decision, NoRoute)
    assert decision.reason == "LOOKUP_UNAVAILABLE"
    assert len(directory.keys_read) <= 3


async def test_cancellation_is_not_swallowed() -> None:
    directory = standard_directory()
    directory.delay_seconds = 10.0
    config = RouterConfig(lookup_timeout_seconds=9.0, total_budget_seconds=9.5, max_retries=0)
    task = asyncio.create_task(
        router(directory, config=config).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    )
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize(
    "corrupt",
    [
        {"tenant_id": TENANT_A},
        {
            "tenant_id": "not-a-uuid",
            "active_fact_graph_id": FACT_GRAPH_A,
            "voice_model_id": "v",
            "prosody": "{}",
        },
        {"tenant_id": TENANT_A, "active_fact_graph_id": FACT_GRAPH_A, "voice_model_id": "", "prosody": "{}"},
        {
            "tenant_id": TENANT_A,
            "active_fact_graph_id": FACT_GRAPH_A,
            "voice_model_id": "v",
            "prosody": "{not json",
        },
        {
            "tenant_id": TENANT_A,
            "active_fact_graph_id": FACT_GRAPH_A,
            "voice_model_id": "v",
            "prosody": "[1,2]",
        },
    ],
)
async def test_corrupt_directory_entry_is_not_a_tenant(corrupt: dict[str, str]) -> None:
    directory = standard_directory()
    directory.entries[directory_key(OWNER_A)] = corrupt
    decision = await router(directory).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, NoRoute)
    assert decision.reason == "NO_TENANT"
    assert "corrupt_directory_entry" in decision.anomalies


async def test_bytes_responses_from_the_client_are_decoded() -> None:
    class BytesDirectory:
        async def hgetall(self, name: str) -> dict[str | bytes, str | bytes]:
            assert name == directory_key(OWNER_A)
            return {key.encode(): value.encode() for key, value in entry(TENANT_A, FACT_GRAPH_A).items()}

    decision = await router(BytesDirectory()).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, TenantRoute)
    assert decision.tenant_id == TENANT_A
    assert decision.prosody["warmth_pitch"] == 78
    assert decision.cache_name == "projects/p/locations/asia-south1/cachedContents/1"


async def test_empty_cache_name_becomes_none() -> None:
    directory = standard_directory()
    directory.entries[directory_key(OWNER_A)] = {**entry(TENANT_A, FACT_GRAPH_A), "cache_name": ""}
    decision = await router(directory).resolve(shared_call(diversion=("<tel:+919849022222>",)))
    assert isinstance(decision, TenantRoute)
    assert decision.cache_name is None


# ---------------------------------------------------------------------------------------------
# Contract and configuration
# ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected_source"),
    [
        ({"diversion": ("<tel:+919849022222>;reason=user-busy",)}, "DIVERSION"),
        ({"history_info": ("<sip:+919849022222@a>;index=1",)}, "HISTORY_INFO"),
    ],
)
async def test_routing_context_satisfies_the_contract(
    kwargs: dict[str, object], expected_source: str
) -> None:
    decision = await router(standard_directory()).resolve(shared_call(**kwargs))
    assert isinstance(decision, TenantRoute)
    routing = Routing.model_validate(decision.routing_context())
    assert routing.source == expected_source
    assert routing.trusted_source is True
    assert routing.diverted_from_e164 == OWNER_A


async def test_dedicated_did_context_satisfies_the_contract() -> None:
    decision = await router(standard_directory()).resolve(
        InboundCall(trunk_id=PLIVO_TRUNK, called_number=DEDICATED_DID_B)
    )
    assert isinstance(decision, TenantRoute)
    routing = Routing.model_validate(decision.routing_context())
    assert routing.source == "DEDICATED_DID"
    assert routing.diverted_from_e164 is None


def test_byot_policy_requires_a_tenant_and_numbers() -> None:
    with pytest.raises(ValueError, match="BYOT"):
        TrunkPolicy(trunk_id="t", provider="BYOT", trust_forwarding_headers=True)
    with pytest.raises(ValueError, match="BYOT"):
        TrunkPolicy(trunk_id="t", provider="PLIVO", trust_forwarding_headers=True, byot_tenant_id=TENANT_A)


def test_policy_rejects_invalid_network_and_invalid_owned_number() -> None:
    with pytest.raises(ValueError, match="does not appear"):
        TrunkPolicy(
            trunk_id="t", provider="PLIVO", trust_forwarding_headers=True, allowed_networks=("not-a-cidr",)
        )
    with pytest.raises(ValueError, match="valid phone number"):
        TrunkPolicy(
            trunk_id="t",
            provider="BYOT",
            trust_forwarding_headers=True,
            byot_tenant_id=TENANT_A,
            byot_owned_numbers=frozenset({"abc"}),
        )


def test_registry_rejects_duplicate_trunks() -> None:
    policy = TrunkPolicy(trunk_id="t", provider="PLIVO", trust_forwarding_headers=True)
    with pytest.raises(ValueError, match="duplicate"):
        TrunkRegistry([policy, policy])


def test_router_rejects_invalid_shared_ingress_number() -> None:
    with pytest.raises(ValueError, match="valid phone number"):
        SipDiversionRouter(standard_directory(), registry(), shared_ingress_numbers=("oops",))


def test_router_config_rejects_bad_timeouts() -> None:
    with pytest.raises(ValueError, match="timeouts must be positive"):
        RouterConfig(lookup_timeout_seconds=0)
    with pytest.raises(ValueError, match="timeouts must be positive"):
        RouterConfig(max_retries=-1)


def test_directory_key_matches_fr18() -> None:
    assert directory_key("+919849022222") == "diversion:e164:+919849022222"


# ---------------------------------------------------------------------------------------------
# Loop guard (Doc 08:30, SC-158)
# ---------------------------------------------------------------------------------------------


async def route_for(*diversion: str) -> TenantRoute:
    decision = await router(standard_directory()).resolve(shared_call(diversion=diversion))
    assert isinstance(decision, TenantRoute)
    return decision


async def test_loop_guard_blocks_the_forwarded_number() -> None:
    route = await route_for("<tel:+919849022222>;reason=no-answer")
    decision = plan_human_bypass(route, OWNER_A)
    assert decision.action == "ANNOUNCE_AND_ALERT"
    assert decision.reason == "FALLBACK_IS_FORWARDED_NUMBER"
    assert decision.target_e164 is None


async def test_loop_guard_compares_after_normalizing() -> None:
    route = await route_for("<tel:+919849022222>;reason=no-answer")
    decision = plan_human_bypass(route, "09849022222")
    assert decision.action == "ANNOUNCE_AND_ALERT"


async def test_loop_guard_blocks_any_party_in_the_forwarding_chain() -> None:
    route = await route_for("<tel:+919701100002>;reason=busy, <tel:+919849022222>;reason=no-answer")
    decision = plan_human_bypass(route, OWNER_B)
    assert decision.action == "ANNOUNCE_AND_ALERT"
    assert decision.reason == "FALLBACK_IN_FORWARDING_CHAIN"


async def test_loop_guard_blocks_the_stored_owner_number_when_headers_are_stripped() -> None:
    # The carrier stripped the header, so only the stored number can reveal the loop (P0-V4 Q4).
    directory = standard_directory()
    decision = await router(directory).resolve(
        InboundCall(trunk_id=PLIVO_TRUNK, called_number=DEDICATED_DID_B)
    )
    assert isinstance(decision, TenantRoute)
    bypass = plan_human_bypass(decision, OWNER_B, owner_forwarded_numbers=[OWNER_B])
    assert bypass.action == "ANNOUNCE_AND_ALERT"
    assert bypass.reason == "FALLBACK_IS_STORED_OWNER_NUMBER"


async def test_loop_guard_blocks_the_called_number_itself() -> None:
    directory = standard_directory()
    decision = await router(directory).resolve(
        InboundCall(trunk_id=PLIVO_TRUNK, called_number=DEDICATED_DID_B)
    )
    assert isinstance(decision, TenantRoute)
    bypass = plan_human_bypass(decision, DEDICATED_DID_B)
    assert bypass.action == "ANNOUNCE_AND_ALERT"
    assert bypass.reason == "FALLBACK_IS_CALLED_NUMBER"


async def test_loop_guard_refuses_an_invalid_fallback_number() -> None:
    route = await route_for("<tel:+919849022222>")
    bypass = plan_human_bypass(route, "not-a-number")
    assert bypass.action == "ANNOUNCE_AND_ALERT"
    assert bypass.reason == "FALLBACK_NUMBER_INVALID"


async def test_loop_guard_allows_a_separate_human_number() -> None:
    route = await route_for("<tel:+919849022222>;reason=no-answer")
    bypass = plan_human_bypass(route, "+919555566666", owner_forwarded_numbers=[OWNER_A])
    assert bypass.action == "BRIDGE_TO_HUMAN"
    assert bypass.target_e164 == "+919555566666"


# ---------------------------------------------------------------------------------------------
# Fuzz: arbitrary header bytes never raise, and never route on an untrusted trunk
# ---------------------------------------------------------------------------------------------

_FUZZ_ALPHABET = list('<>";,=.@:+-_%/ ?&telsip0123456789index=reason=\\' + "\t\r\n\x00\x7f")


def _fuzz_strings(count: int, seed: int) -> list[str]:
    generator = random.Random(seed)  # noqa: S311 - deterministic test data, not cryptography
    strings = [
        "".join(generator.choice(_FUZZ_ALPHABET) for _ in range(generator.randint(0, 120)))
        for _ in range(count)
    ]
    # Add structured strings that are close to valid, where parser bugs tend to live.
    for _ in range(count // 4):
        cut = generator.randint(0, 40)
        strings.append(
            f"<tel:+919849022222>;reason=no-answer,<sip:{generator.randint(0, 10**12)}@h>;index=1.1"[:cut]
        )
    return strings


def test_fuzzed_header_values_never_raise() -> None:
    for text in _fuzz_strings(4000, seed=20261108):
        parse_diversion([text])
        parse_history_info([text])
        parse_custom_header(text)
        normalize_e164(text)


async def test_fuzzed_headers_never_route_on_an_unknown_trunk() -> None:
    directory = standard_directory()
    resolver = router(directory)
    for text in _fuzz_strings(600, seed=7):
        call = InboundCall(
            trunk_id="ST_attacker",
            called_number=text,
            headers=ForwardingHeaders(
                diversion=(text,), history_info=(text,), custom={"x-original-called-number": text}
            ),
        )
        decision = await resolver.resolve(call)
        assert isinstance(decision, NoRoute)
        assert decision.reason == "UNKNOWN_TRUNK"
    assert directory.keys_read == []


async def test_fuzzed_headers_on_a_trusted_trunk_only_reach_known_tenants() -> None:
    directory = standard_directory()
    resolver = router(directory)
    for text in _fuzz_strings(600, seed=11):
        call = InboundCall(
            trunk_id=PLIVO_TRUNK,
            called_number=SHARED_DID,
            headers=ForwardingHeaders(diversion=(text,), history_info=(text,)),
        )
        decision = await resolver.resolve(call)
        if isinstance(decision, TenantRoute):
            assert decision.tenant_id in {TENANT_A, TENANT_B}
