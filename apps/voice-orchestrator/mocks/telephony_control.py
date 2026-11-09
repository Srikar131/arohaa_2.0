"""Local stand-in for LiveKit SIP control over Plivo Zentrunk. MOCK_PROVIDER_NOT_FOR_PROD.

Facts carried over from the vendor checks (P0-V3 Q1, Q2.4; P0-V4 Q4, Q5): remote SIP headers come
through ``lk.sip.GetRemoteHeaders`` with one value per name, transfers are SIP REFER to
``sip:+E164@<trunk>.zt.plivo.com`` only (Plivo blocks other domains and private addresses), and
there is no 302. Simulated calls are registered by the test. No network connection is opened.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import ClassVar, Self

from arohha_contracts.providers import (
    DataResidency,
    OutboundCallRequest,
    ProviderRejectedError,
    SipParticipant,
    SipRemoteHeaders,
    SipTransferRequest,
    SipTransferResult,
)
from mocks.chaos import ChaosProfile

_PLIVO_TRANSFER_TARGET = re.compile(r"^sip:\+[1-9][0-9]{7,14}@[A-Za-z0-9-]+\.zt\.plivo\.com$")
_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")


class LiveKitPlivoTelephonyMock:
    """Tracks simulated SIP participants and enforces the Plivo transfer rule."""

    MOCK_PROVIDER_NOT_FOR_PROD: ClassVar[bool] = True
    adapter_name: ClassVar[str] = "livekit_plivo_telephony_mock"
    residency: ClassVar[DataResidency] = DataResidency.INDIA

    def __init__(self, *, chaos: ChaosProfile | None = None) -> None:
        self._chaos = chaos or ChaosProfile()
        self._participants: dict[tuple[str, str], SipParticipant] = {}
        self._headers: dict[tuple[str, str], Mapping[str, str]] = {}
        self.transfers: list[SipTransferResult] = []
        self.outbound_calls: list[OutboundCallRequest] = []
        self.closed = False

    @classmethod
    def from_environ(cls, environ: Mapping[str, str]) -> Self:
        return cls()

    def register_inbound_call(
        self,
        room_name: str,
        participant_identity: str,
        *,
        headers: Mapping[str, str] | None = None,
        attributes: Mapping[str, str] | None = None,
    ) -> SipParticipant:
        """Simulate a SIP participant joining a room, with headers lower-cased as LiveKit reports them."""
        key = (room_name, participant_identity)
        lowered = {name.lower(): value for name, value in (headers or {}).items()}
        participant_attributes = {f"sip.h.{name}": value for name, value in lowered.items()}
        participant_attributes.update(attributes or {})
        participant = SipParticipant(
            room_name=room_name,
            participant_identity=participant_identity,
            state="ringing",
            attributes=participant_attributes,
        )
        self._participants[key] = participant
        self._headers[key] = lowered
        return participant

    def _participant(self, room_name: str, participant_identity: str) -> SipParticipant:
        participant = self._participants.get((room_name, participant_identity))
        if participant is None:
            raise ProviderRejectedError(
                f"participant {participant_identity!r} is not in room {room_name!r}", vendor_code=404
            )
        return participant

    async def get_remote_headers(self, room_name: str, participant_identity: str) -> SipRemoteHeaders:
        await self._chaos.before_call("get_remote_headers")
        self._participant(room_name, participant_identity)
        headers = self._headers.get((room_name, participant_identity), {})
        return SipRemoteHeaders(headers=dict(headers))

    async def transfer_participant(self, request: SipTransferRequest) -> SipTransferResult:
        await self._chaos.before_call("transfer_participant")
        participant = self._participant(request.room_name, request.participant_identity)
        if not _PLIVO_TRANSFER_TARGET.match(request.transfer_to):
            # P0-V3 Q2.4: "Transfers to external SIP domains and private IP addresses" are blocked.
            raise ProviderRejectedError("transfer_to must be sip:+E164@<trunk>.zt.plivo.com", vendor_code=403)
        self._chaos.after_effect("transfer_participant")
        result = SipTransferResult(
            room_name=request.room_name,
            participant_identity=request.participant_identity,
            transfer_to=request.transfer_to,
            accepted=True,
            sip_status_code=202,
        )
        self.transfers.append(result)
        self._participants[(request.room_name, request.participant_identity)] = SipParticipant(
            room_name=participant.room_name,
            participant_identity=participant.participant_identity,
            state="transferred",
            attributes=participant.attributes,
        )
        return result

    async def create_sip_participant(self, request: OutboundCallRequest) -> SipParticipant:
        await self._chaos.before_call("create_sip_participant")
        if not _E164.match(request.to_e164) or not _E164.match(request.from_cli_e164):
            raise ProviderRejectedError("to_e164 and from_cli_e164 must be E.164 numbers", vendor_code=400)
        if not request.sip_trunk_id:
            raise ProviderRejectedError("sip_trunk_id is required", vendor_code=400)
        participant = SipParticipant(
            room_name=request.room_name,
            participant_identity=request.participant_identity,
            state="dialing",
            attributes={"sip.trunkID": request.sip_trunk_id, "sip.phoneNumber": request.to_e164},
        )
        self._participants[(request.room_name, request.participant_identity)] = participant
        self.outbound_calls.append(request)
        self._chaos.after_effect("create_sip_participant")
        return participant

    async def remove_participant(self, room_name: str, participant_identity: str) -> None:
        await self._chaos.before_call("remove_participant")
        self._participant(room_name, participant_identity)
        del self._participants[(room_name, participant_identity)]
        self._headers.pop((room_name, participant_identity), None)

    async def aclose(self) -> None:
        self.closed = True
