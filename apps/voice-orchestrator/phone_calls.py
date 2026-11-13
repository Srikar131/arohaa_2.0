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
from datetime import timedelta
from pathlib import Path
from typing import Final

from aiohttp import web
from call_log import CallLog, ensure_voice_model
from call_session import AGENT_IDENTITY, CallSession, CallSettings, EngineOptions
from livekit import api as livekit_api
from settings import Settings
from tenant_facts import TenantFactsError, load_tenant_facts

from arohha_contracts.provider_gate import ResolvedProviders

logger = logging.getLogger("phone")

ROOM_PREFIX: Final = "call-"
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


class PhoneCalls:
    """Answers calls that arrive on the phone number."""

    def __init__(self, settings: Settings, providers: ResolvedProviders) -> None:
        self._settings = settings
        self._providers = providers
        self._receiver = livekit_api.WebhookReceiver(
            livekit_api.TokenVerifier(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
        )
        self._calls: dict[str, asyncio.Task[None]] = {}
        self._voice_model_ready = False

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

    async def _answer(self, room: str, caller: str | None) -> None:
        settings = self._settings
        number = settings.phone_number_e164
        assert number is not None
        assert settings.database_url is not None
        assert settings.billing_database_url is not None
        try:
            facts = await load_tenant_facts(
                settings.phone_tenant_slug,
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
            session = CallSession(
                CallSettings(
                    livekit_url=settings.livekit_url,
                    token=self._agent_token(room, facts.persona),
                    room_name=room,
                    # The server's own India-hosted engines, always.
                    engine=EngineOptions(llm_model=settings.gemini_primary_model),
                    max_seconds=settings.max_call_seconds,
                    direction="INBOUND",
                    route="INBOUND_DEDICATED_DID",
                    line=number,
                ),
                facts,
                self._providers.llm_streaming,
                self._providers.streaming_asr,
                self._providers.streaming_tts,
                log,
            )
            await session.run()
        except (TenantFactsError, OSError):
            logger.exception("the phone call in room %s could not be answered", room)
        except Exception:
            logger.exception("the phone call in room %s failed", room)
        finally:
            await self._hang_up(room)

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
