"""Calls from the phone number: Plivo sends the call to LiveKit SIP, which puts the caller in a
room of their own and tells this worker, and the worker joins as the agent.

``ensure_phone_line`` registers the number with LiveKit SIP once: an inbound trunk that accepts
the number only from Plivo's India addresses, and a rule that gives each caller a room named
``call-...``. ``PhoneCalls.webhook`` is the address LiveKit calls when someone joins a room; a
SIP caller joining a ``call-`` room starts a call.

A phone call always runs on the server's own engines, the India-hosted ones the worker started
with. Nothing the caller or the request can say chooses another (FR-02, FR-46).
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Final

import asyncpg
from aiohttp import web
from call_log import CallLog, ensure_voice_model
from call_services import CallServices
from call_session import AGENT_IDENTITY, CallSession, CallSettings, EngineOptions
from consent_record import PURPOSE_LEAD, PURPOSE_TEST
from livekit import api as livekit_api
from settings import Settings
from tenant_facts import TenantFactsError, load_tenant_facts

from arohha_contracts.provider_gate import ResolvedProviders
from arohha_contracts.providers import LlmStreamingProvider, StreamingTtsProvider

logger = logging.getLogger("phone")

ROOM_PREFIX: Final = "call-"
OUTBOUND_ROOM_PREFIX: Final = "out-"
OUTBOUND_TRUNK_NAME: Final = "arohha-plivo-outbound"
# Calls the agent places are kept to these hours, India time.
CALLING_HOURS: Final = (9, 21)
_RING_SECONDS: Final = 30
_IST: Final = timezone(timedelta(hours=5, minutes=30))
TRUNK_NAME: Final = "arohha-plivo-inbound"
RULE_NAME: Final = "arohha-one-room-per-caller"
# Plivo's India signalling and media ranges (engineering/vendor-check/04-telecom.md, Q2). LiveKit
# SIP refuses the number from anywhere else, and the cloud firewall admits only these.
PLIVO_INDIA_ADDRESSES: Final = ("15.207.90.192/31", "204.89.151.128/27", "204.89.151.160/27")
_E164: Final = re.compile(r"^\+[1-9]\d{6,14}$")
_TOKEN_MARGIN: Final = timedelta(minutes=5)


def _http_url(livekit_url: str) -> str:
    return livekit_url.replace("ws://", "http://", 1).replace("wss://", "https://", 1)


def caller_number(attributes: dict[str, str]) -> str | None:
    """The caller's number as LiveKit SIP reports it, or None when it is withheld or malformed."""
    number = attributes.get("sip.phoneNumber", "").strip()
    if number and not number.startswith("+") and number.isdigit():
        # Indian carriers often pass the national form.
        number = f"+91{number[-10:]}" if len(number) >= 10 else number
    return number if _E164.match(number) else None


async def ensure_phone_line(settings: Settings) -> None:
    """Register the phone number with LiveKit SIP if it is not registered yet."""
    number = settings.phone_number_e164
    if number is None:
        return
    client = livekit_api.LiveKitAPI(
        _http_url(settings.livekit_url),
        settings.livekit_api_key.get_secret_value(),
        settings.livekit_api_secret.get_secret_value(),
    )
    try:
        trunks = await client.sip.list_sip_inbound_trunk(livekit_api.ListSIPInboundTrunkRequest())
        trunk = next((item for item in trunks.items if number in item.numbers), None)
        if trunk is None:
            trunk = await client.sip.create_sip_inbound_trunk(
                livekit_api.CreateSIPInboundTrunkRequest(
                    trunk=livekit_api.SIPInboundTrunkInfo(
                        name=TRUNK_NAME,
                        numbers=[number],
                        allowed_addresses=list(PLIVO_INDIA_ADDRESSES),
                    )
                )
            )
            logger.info("registered the phone number with LiveKit SIP")
        rules = await client.sip.list_sip_dispatch_rule(livekit_api.ListSIPDispatchRuleRequest())
        if not any(trunk.sip_trunk_id in rule.trunk_ids for rule in rules.items):
            await client.sip.create_sip_dispatch_rule(
                livekit_api.CreateSIPDispatchRuleRequest(
                    name=RULE_NAME,
                    trunk_ids=[trunk.sip_trunk_id],
                    rule=livekit_api.SIPDispatchRule(
                        dispatch_rule_individual=livekit_api.SIPDispatchRuleIndividual(
                            room_prefix=ROOM_PREFIX
                        )
                    ),
                )
            )
            logger.info("each caller now gets a room of their own")
    finally:
        await client.aclose()


class DialRefusedError(RuntimeError):
    """The call was not placed, with the reason in plain words."""


@dataclass(frozen=True)
class Lead:
    """One person who enquired with a business and is due a call (lead_calls.py)."""

    lead_id: uuid.UUID
    tenant_id: uuid.UUID
    phone_e164: str
    name: str | None
    source: str | None
    note: str | None


def within_calling_hours(now: datetime) -> bool:
    start, end = CALLING_HOURS
    return start <= now.astimezone(_IST).hour < end


class PhoneCalls:
    """Answers calls that arrive on the phone number, and places calls through it."""

    def __init__(
        self, settings: Settings, providers: ResolvedProviders, services: CallServices | None = None
    ) -> None:
        self._settings = settings
        self._providers = providers
        self._services = services or CallServices()
        self._receiver = livekit_api.WebhookReceiver(
            livekit_api.TokenVerifier(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
        )
        self._calls: dict[str, asyncio.Task[Any]] = {}
        self._voice_model_ready = False
        self._outbound_trunk_id: str | None = None

    def _agent_token(self, room: str, name: str) -> str:
        settings = self._settings
        grants = livekit_api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True)
        return (
            livekit_api.AccessToken(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
            .with_identity(AGENT_IDENTITY)
            .with_name(name)
            .with_grants(grants)
            .with_ttl(timedelta(seconds=settings.max_call_seconds) + _TOKEN_MARGIN)
            .to_jwt()
        )

    async def _hang_up(self, room: str) -> None:
        """Close the room, which ends the phone call if the caller is still on it."""
        settings = self._settings
        client = livekit_api.LiveKitAPI(
            _http_url(settings.livekit_url),
            settings.livekit_api_key.get_secret_value(),
            settings.livekit_api_secret.get_secret_value(),
        )
        try:
            await client.room.delete_room(livekit_api.DeleteRoomRequest(room=room))
        except Exception as error:
            # The room is usually gone already because the caller hung up first.
            logger.info("room %s was not closed: %s", room, type(error).__name__)
        finally:
            await client.aclose()

    def _client(self) -> livekit_api.LiveKitAPI:
        settings = self._settings
        return livekit_api.LiveKitAPI(
            _http_url(settings.livekit_url),
            settings.livekit_api_key.get_secret_value(),
            settings.livekit_api_secret.get_secret_value(),
        )

    @property
    def can_dial(self) -> bool:
        settings = self._settings
        return bool(
            settings.phone_number_e164
            and settings.plivo_outbound_address
            and settings.plivo_outbound_username
            and settings.plivo_outbound_password
        )

    async def _outbound_trunk(self, client: livekit_api.LiveKitAPI) -> str:
        """The LiveKit SIP trunk that sends calls out through Plivo, created on first use."""
        if self._outbound_trunk_id is not None:
            return self._outbound_trunk_id
        settings = self._settings
        assert settings.phone_number_e164 is not None
        assert settings.plivo_outbound_address is not None
        assert settings.plivo_outbound_username is not None
        assert settings.plivo_outbound_password is not None
        trunks = await client.sip.list_sip_outbound_trunk(livekit_api.ListSIPOutboundTrunkRequest())
        trunk = next((item for item in trunks.items if item.name == OUTBOUND_TRUNK_NAME), None)
        if trunk is None:
            trunk = await client.sip.create_sip_outbound_trunk(
                livekit_api.CreateSIPOutboundTrunkRequest(
                    trunk=livekit_api.SIPOutboundTrunkInfo(
                        name=OUTBOUND_TRUNK_NAME,
                        address=settings.plivo_outbound_address,
                        numbers=[settings.phone_number_e164],
                        auth_username=settings.plivo_outbound_username,
                        auth_password=settings.plivo_outbound_password.get_secret_value(),
                    )
                )
            )
        self._outbound_trunk_id = trunk.sip_trunk_id
        return trunk.sip_trunk_id

    async def _owner_and_declaration(self, slug: str) -> tuple[str | None, str | None]:
        """The tenant owner's mobile and the declaration its outbound AI calls are placed under."""
        settings = self._settings
        assert settings.billing_database_url is not None
        connection = await asyncpg.connect(settings.billing_database_url.get_secret_value(), timeout=10)
        try:
            row = await connection.fetchrow(
                "SELECT owner_mobile_e164, a2p_declaration_ref FROM tenants WHERE slug = $1", slug
            )
        finally:
            await connection.close()
        if row is None:
            raise DialRefusedError(f"There is no business {slug!r}.")
        return row["owner_mobile_e164"], row["a2p_declaration_ref"]

    async def call_owner(
        self, engine: EngineOptions, llm: LlmStreamingProvider, tts: StreamingTtsProvider
    ) -> dict[str, str | None]:
        """Ring the business owner's own mobile and, once they answer, run the call.

        This is the only number the worker dials today: a test of the outbound path from the
        Control Room, on the engines the owner chose there. It has no calling-hours limit,
        because the owner is ringing their own phone. Calls to leads arrive with their own
        consent and calling-hours checks (``within_calling_hours``). Returns once the owner has
        answered; the conversation then runs in the background.
        """
        settings = self._settings
        if not self.can_dial:
            raise DialRefusedError("Outbound calling is not set up on this server yet.")
        if settings.database_url is None or settings.billing_database_url is None:
            raise DialRefusedError("The worker has no database settings.")
        if len(self._calls) >= settings.max_concurrent_calls:
            raise DialRefusedError("Other calls are in progress. Try again shortly.")
        owner, declaration = await self._owner_and_declaration(settings.phone_tenant_slug)
        if owner is None:
            raise DialRefusedError("This business has no owner mobile on record.")
        if not declaration:
            raise DialRefusedError(
                "This business has no declaration on file for outbound AI calls. "
                "The database refuses an outbound call without one."
            )
        room = await self._ring(owner)
        task = asyncio.create_task(
            self._answer(room, owner, outbound_declaration=declaration, engine=engine, llm=llm, tts=tts)
        )
        self._calls[room] = task
        task.add_done_callback(lambda _: self._calls.pop(room, None))
        return {"room": room, "to_last4": owner[-4:]}

    async def _ring(self, number: str) -> str:
        """Ring a number through Plivo and return the room once the person has answered."""
        room = f"{OUTBOUND_ROOM_PREFIX}{secrets.token_hex(6)}"
        client = self._client()
        try:
            trunk_id = await self._outbound_trunk(client)
            await client.sip.create_sip_participant(
                livekit_api.CreateSIPParticipantRequest(
                    sip_trunk_id=trunk_id,
                    sip_call_to=number,
                    room_name=room,
                    participant_identity=f"callee-{uuid.uuid4().hex[:8]}",
                    participant_name="Callee",
                    wait_until_answered=True,
                    ringing_timeout={"seconds": _RING_SECONDS},
                )
            )
        except Exception as error:
            await self._hang_up(room)
            # The vendor's own words say why: busy, declined, no answer, or a trunk problem.
            detail = getattr(error, "message", None) or type(error).__name__
            raise DialRefusedError(f"The call was not answered: {detail}") from None
        finally:
            await client.aclose()
        return room

    @property
    def busy(self) -> bool:
        """The worker is already on as many calls as it takes at once."""
        return len(self._calls) >= self._settings.max_concurrent_calls

    async def _slug_and_declaration(self, tenant_id: uuid.UUID) -> tuple[str, str | None]:
        settings = self._settings
        assert settings.billing_database_url is not None
        connection = await asyncpg.connect(settings.billing_database_url.get_secret_value(), timeout=10)
        try:
            row = await connection.fetchrow(
                "SELECT slug, a2p_declaration_ref FROM tenants "
                "WHERE tenant_id = $1 AND pii_erased_at IS NULL",
                tenant_id,
            )
        finally:
            await connection.close()
        if row is None:
            raise DialRefusedError("The business of this lead no longer exists.")
        return row["slug"], row["a2p_declaration_ref"]

    async def call_lead(self, lead: Lead) -> uuid.UUID | None:
        """Ring one lead and hold the conversation. Returns the call's id once it is over.

        Raises ``DialRefusedError`` when the person did not answer or the call could not be
        placed. The caller (``lead_calls``) has already checked the calling hours and records
        the outcome on the lead.
        """
        settings = self._settings
        if not self.can_dial:
            raise DialRefusedError("Outbound calling is not set up on this server yet.")
        if settings.database_url is None or settings.billing_database_url is None:
            raise DialRefusedError("The worker has no database settings.")
        slug, declaration = await self._slug_and_declaration(lead.tenant_id)
        if not declaration:
            raise DialRefusedError("This business has no declaration on file for outbound AI calls.")
        # The room is counted as a call from the moment the phone starts ringing.
        ringing = f"ringing-{lead.lead_id}"
        current = asyncio.current_task()
        assert current is not None
        self._calls[ringing] = current
        try:
            room = await self._ring(lead.phone_e164)
            return await self._answer(
                room, lead.phone_e164, outbound_declaration=declaration, slug=slug, lead=lead
            )
        finally:
            self._calls.pop(ringing, None)

    async def _answer(
        self,
        room: str,
        caller: str | None,
        outbound_declaration: str | None = None,
        engine: EngineOptions | None = None,
        llm: LlmStreamingProvider | None = None,
        tts: StreamingTtsProvider | None = None,
        slug: str | None = None,
        lead: Lead | None = None,
    ) -> uuid.UUID | None:
        """Run one phone call to its end. Returns the id of its call row, when it has one."""
        settings = self._settings
        number = settings.phone_number_e164
        assert number is not None
        assert settings.database_url is not None
        assert settings.billing_database_url is not None
        outbound = outbound_declaration is not None
        call_id: uuid.UUID | None = None
        try:
            facts = await load_tenant_facts(
                slug or settings.phone_tenant_slug,
                settings.database_url.get_secret_value(),
                settings.billing_database_url.get_secret_value(),
            )
            log: CallLog | None = None
            if facts.tenant_id is not None and facts.fact_graph_id is not None:
                if not self._voice_model_ready:
                    await ensure_voice_model(settings.billing_database_url.get_secret_value())
                    self._voice_model_ready = True
                recordings = Path(settings.recordings_dir) if settings.recordings_dir else None
                log = CallLog(
                    settings.database_url.get_secret_value(),
                    facts.tenant_id,
                    facts.fact_graph_id,
                    recordings,
                    caller_e164=caller,
                )
                call_id = log.call_id
            if lead is not None:
                facts = facts.for_lead(lead.name, lead.source, lead.note)
            session = CallSession(
                CallSettings(
                    livekit_url=settings.livekit_url,
                    token=self._agent_token(room, facts.persona),
                    room_name=room,
                    # The server's own India-hosted engines. Only the owner's own test call
                    # from the Control Room arrives with a choice of its own (FR-46).
                    engine=engine or EngineOptions(llm_model=settings.gemini_primary_model),
                    max_seconds=settings.max_call_seconds,
                    direction="OUTBOUND" if outbound else "INBOUND",
                    route="A2P_DECLARED_NUMBER" if outbound else "INBOUND_DEDICATED_DID",
                    line=number,
                    a2p_declaration_ref=outbound_declaration,
                    # An outbound call is either to a lead, or the owner ringing their own
                    # phone from the Control Room to try the line.
                    consent_purpose=None if not outbound else PURPOSE_LEAD if lead else PURPOSE_TEST,
                ),
                facts,
                llm or self._providers.llm_streaming,
                self._providers.streaming_asr,
                tts or self._providers.streaming_tts,
                log,
                self._services.meter(log),
                self._services.consent,
            )
            await session.run()
        except (TenantFactsError, OSError):
            logger.exception("the phone call in room %s could not be answered", room)
        except Exception:
            logger.exception("the phone call in room %s failed", room)
        finally:
            await self._hang_up(room)
        return call_id

    async def webhook(self, request: web.Request) -> web.Response:
        """LiveKit's notice that someone joined a room. Only LiveKit, holding the key, can send it."""
        try:
            event = self._receiver.receive(await request.text(), request.headers.get("Authorization", ""))
        except Exception:
            return web.json_response({"error": "not a LiveKit webhook"}, status=401)
        participant = event.participant
        room = event.room.name
        is_caller = (
            event.event == "participant_joined"
            and room.startswith(ROOM_PREFIX)
            and participant.kind == livekit_api.ParticipantInfo.Kind.SIP
        )
        if not is_caller or room in self._calls:
            return web.json_response({"status": "ignored"})
        if self._settings.database_url is None or self._settings.billing_database_url is None:
            logger.error("a phone call arrived but the worker has no database settings")
            await self._hang_up(room)
            return web.json_response({"status": "refused"})
        if len(self._calls) >= self._settings.max_concurrent_calls:
            logger.warning("a phone call arrived while %d calls were in progress", len(self._calls))
            await self._hang_up(room)
            return web.json_response({"status": "busy"})
        task = asyncio.create_task(self._answer(room, caller_number(dict(participant.attributes))))
        self._calls[room] = task
        task.add_done_callback(lambda _: self._calls.pop(room, None))
        logger.info("answering a phone call in room %s", room)
        return web.json_response({"status": "answering"})

    async def aclose(self) -> None:
        for task in list(self._calls.values()):
            task.cancel()
        await asyncio.gather(*self._calls.values(), return_exceptions=True)


def add_phone_routes(app: web.Application, calls: PhoneCalls) -> None:
    app.router.add_post("/livekit/webhook", calls.webhook)
