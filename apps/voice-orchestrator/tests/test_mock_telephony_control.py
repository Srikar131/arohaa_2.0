"""The LiveKit SIP and Plivo mock (P0-V3 Q1, Q2.4; P0-V4 Q4, Q5; SC-155)."""

from __future__ import annotations

import pytest
from mocks.chaos import ChaosProfile
from mocks.telephony_control import LiveKitPlivoTelephonyMock

from arohha_contracts.providers import (
    OutboundCallRequest,
    ProviderRejectedError,
    ProviderTimeoutError,
    SipTransferRequest,
    TelephonyControlProvider,
)

TRUNK_TARGET = "sip:+919876543210@trunk123.zt.plivo.com"


def test_mock_conforms_to_the_port() -> None:
    adapter: TelephonyControlProvider = LiveKitPlivoTelephonyMock()
    assert isinstance(adapter, TelephonyControlProvider)


async def test_remote_headers_are_lower_cased_with_one_value_per_name() -> None:
    mock = LiveKitPlivoTelephonyMock()
    mock.register_inbound_call(
        "room-1",
        "sip-caller",
        headers={"Diversion": "<sip:+914000000000@carrier>", "History-Info": "<sip:x>"},
    )
    headers = await mock.get_remote_headers("room-1", "sip-caller")
    assert headers.diversion == "<sip:+914000000000@carrier>"
    assert headers.history_info == "<sip:x>"


async def test_unknown_participant_is_refused() -> None:
    mock = LiveKitPlivoTelephonyMock()
    with pytest.raises(ProviderRejectedError) as rejected:
        await mock.get_remote_headers("room-1", "nobody")
    assert rejected.value.vendor_code == 404


async def test_transfer_to_a_plivo_trunk_target_succeeds() -> None:
    mock = LiveKitPlivoTelephonyMock()
    mock.register_inbound_call("room-1", "sip-caller")
    result = await mock.transfer_participant(
        SipTransferRequest("room-1", "sip-caller", TRUNK_TARGET, play_dialtone=True)
    )
    assert result.accepted is True
    assert result.sip_status_code == 202
    assert len(mock.transfers) == 1


@pytest.mark.parametrize(
    "target",
    [
        "sip:+919876543210@sip.example.com",
        "sip:+919876543210@10.0.0.5",
        "+919876543210",
        "sip:+919876543210@trunk123.zt.plivo.com.evil.example",
    ],
)
async def test_transfer_to_anything_else_is_blocked(target: str) -> None:
    mock = LiveKitPlivoTelephonyMock()
    mock.register_inbound_call("room-1", "sip-caller")
    with pytest.raises(ProviderRejectedError):
        await mock.transfer_participant(SipTransferRequest("room-1", "sip-caller", target))
    assert mock.transfers == []


async def test_lost_acknowledgement_on_transfer_is_surfaced() -> None:
    mock = LiveKitPlivoTelephonyMock(chaos=ChaosProfile(lose_ack_next=1))
    mock.register_inbound_call("room-1", "sip-caller")
    with pytest.raises(ProviderTimeoutError):
        await mock.transfer_participant(SipTransferRequest("room-1", "sip-caller", TRUNK_TARGET))


async def test_outbound_call_requires_e164_numbers_and_a_trunk() -> None:
    mock = LiveKitPlivoTelephonyMock()
    participant = await mock.create_sip_participant(
        OutboundCallRequest("room-2", "callee", "trunk-1", "+919812345678", "+914047362900")
    )
    assert participant.state == "dialing"
    with pytest.raises(ProviderRejectedError):
        await mock.create_sip_participant(
            OutboundCallRequest("room-3", "callee", "trunk-1", "9812345678", "+914047362900")
        )
    with pytest.raises(ProviderRejectedError):
        await mock.create_sip_participant(
            OutboundCallRequest("room-4", "callee", "", "+919812345678", "+914047362900")
        )


async def test_participant_can_be_removed() -> None:
    mock = LiveKitPlivoTelephonyMock()
    mock.register_inbound_call("room-1", "sip-caller")
    await mock.remove_participant("room-1", "sip-caller")
    with pytest.raises(ProviderRejectedError):
        await mock.get_remote_headers("room-1", "sip-caller")
