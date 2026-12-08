"""Calls from the phone number: Plivo sends the call to LiveKit SIP, which puts the caller in a
room of their own and tells this worker, and the worker joins as the agent.

``ensure_phone_line`` registers the number with LiveKit SIP once: an inbound trunk that accepts
the number only from Plivo's India addresses, and a rule that gives each caller a room named
``call-...``. ``PhoneCalls.webhook`` is the address LiveKit calls when someone joins a room; a
SIP caller joining a ``call-`` room starts a call.

A phone call speaks with the voice settings of its plan and agent; nothing the caller says
chooses another. Speech recognition and the model stay India-hosted (FR-02). The voice may be
Cartesia or ElevenLabs when the agent is set to one: the founder allowed that on 2026-12-06,
relaxing FR-46. The default engines the worker starts with stay India-hosted.
"""

from __future__ import annotations

import asyncio
import contextlib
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
from engines import Engines, EngineUnavailableError
from livekit import api as livekit_api
from pipeline.sip_diversion_router import (
    ATTR_CALLED_NUMBER,
    ATTR_EXPLICIT_DIVERSION,
    ATTR_EXPLICIT_HISTORY_INFO,
    forwarding_headers_from_livekit,
    normalize_e164,
    parse_diversion,
    parse_history_info,
)
from settings import Settings
from tenant_facts import TenantFactsError, load_plan_voice_profile, load_tenant_facts
from trunk_manager import TrunkManager, TrunkSpec
from voice_loop import TenantFacts

from arohha_contracts.provider_gate import ResolvedProviders
from arohha_contracts.providers import DataResidency, LlmStreamingProvider, StreamingTtsProvider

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
# Plivo inbound signaling and media ranges (India + global Plivo ingress blocks). LiveKit
# SIP refuses the number from anywhere else, and the cloud firewall admits only these.
PLIVO_INDIA_ADDRESSES: Final = (
    "15.207.90.192/31",
    "204.89.151.128/27",
    "204.89.151.160/27",
    "13.52.9.0/25",
    "18.214.109.128/25",
)
_INBOUND_HEADER_MAP: Final[dict[str, str]] = {
    "Diversion": ATTR_EXPLICIT_DIVERSION,
    "History-Info": ATTR_EXPLICIT_HISTORY_INFO,
}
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
    allowed_cidrs = (
        [c.strip() for c in settings.sip_inbound_allowed_cidrs.split(",") if c.strip()]
        if settings.sip_inbound_allowed_cidrs
        else list(PLIVO_INDIA_ADDRESSES)
    )
    client = livekit_api.LiveKitAPI(
        _http_url(settings.livekit_url),
        settings.livekit_api_key.get_secret_value(),
        settings.livekit_api_secret.get_secret_value(),
    )
    try:
        trunks = await client.sip.list_sip_inbound_trunk(livekit_api.ListSIPInboundTrunkRequest())
        old_trunk = next((item for item in trunks.items if number in item.numbers), None)
        trunk = old_trunk
        if old_trunk is not None:
            old_headers = dict(getattr(old_trunk, "headers_to_attributes", {}) or {})
            old_inc = getattr(old_trunk, "include_headers", 0)
            needs_upgrade = (
                set(getattr(old_trunk, "allowed_addresses", ())) != set(allowed_cidrs)
                or old_inc != livekit_api.SIPHeaderOptions.SIP_ALL_HEADERS
                or any(old_headers.get(k) != v for k, v in _INBOUND_HEADER_MAP.items())
            )
        else:
            needs_upgrade = False
        if old_trunk is not None and needs_upgrade:
            # Change the trunk in place. LiveKit refuses a second inbound trunk for a number that
            # already has one ("Conflicting inbound SIP Trunks"), so creating the new trunk before
            # deleting the old one never succeeds. In place, the trunk keeps its ID, so the dispatch
            # rule that points at it keeps working, and every setting not named here is kept.
            upgraded = livekit_api.SIPInboundTrunkInfo()
            upgraded.CopyFrom(old_trunk)
            if not upgraded.name:
                upgraded.name = TRUNK_NAME
            preserved_numbers = list(dict.fromkeys([*list(old_trunk.numbers), number]))
            del upgraded.numbers[:]
            upgraded.numbers.extend(preserved_numbers)
            del upgraded.allowed_addresses[:]
            upgraded.allowed_addresses.extend(allowed_cidrs)
            upgraded.include_headers = livekit_api.SIPHeaderOptions.SIP_ALL_HEADERS
            upgraded.headers_to_attributes.update(_INBOUND_HEADER_MAP)
            trunk = await client.sip.update_inbound_trunk(old_trunk.sip_trunk_id, upgraded)
            logger.info("updated the inbound SIP trunk in place with the current addresses and headers")
        if trunk is None:
            trunk = await client.sip.create_sip_inbound_trunk(
                livekit_api.CreateSIPInboundTrunkRequest(
                    trunk=livekit_api.SIPInboundTrunkInfo(
                        name=TRUNK_NAME,
                        numbers=[number],
                        allowed_addresses=allowed_cidrs,
                        include_headers=livekit_api.SIPHeaderOptions.SIP_ALL_HEADERS,
                        headers_to_attributes=dict(_INBOUND_HEADER_MAP),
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
    agent_id: uuid.UUID | None = None
    is_bulk_campaign: bool = False
    campaign_name: str | None = None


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
        self._engines = Engines(providers) if providers is not None else None
        self._services = services or CallServices()
        self._trunks = TrunkManager(settings)
        self._receiver = livekit_api.WebhookReceiver(
            livekit_api.TokenVerifier(
                settings.livekit_api_key.get_secret_value(), settings.livekit_api_secret.get_secret_value()
            )
        )
        self._calls: dict[str, asyncio.Task[Any]] = {}
        self._voice_model_ready = False
        self._outbound_trunk_ids: dict[str, str] = {}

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
            and (
                (
                    settings.plivo_outbound_address
                    and settings.plivo_outbound_username
                    and settings.plivo_outbound_password
                )
                or self._trunks.candidates_for_outbound()
            )
        )

    async def _ensure_livekit_outbound_trunk(self, client: livekit_api.LiveKitAPI, spec: TrunkSpec) -> str:
        """Return or create the LiveKit SIP outbound trunk id for ``spec``."""
        if spec.livekit_trunk_id:
            return spec.livekit_trunk_id
        cached = self._outbound_trunk_ids.get(spec.trunk_id)
        if cached is not None:
            return cached
        assert self._settings.phone_number_e164 is not None
        trunks = await client.sip.list_sip_outbound_trunk(livekit_api.ListSIPOutboundTrunkRequest())
        trunk = next((item for item in trunks.items if item.name == spec.name), None)
        if trunk is None:
            trunk = await client.sip.create_sip_outbound_trunk(
                livekit_api.CreateSIPOutboundTrunkRequest(
                    trunk=livekit_api.SIPOutboundTrunkInfo(
                        name=spec.name,
                        address=spec.sip_address,
                        numbers=[self._settings.phone_number_e164],
                        auth_username=spec.auth_username or "",
                        auth_password=spec.auth_password or "",
                    )
                )
            )
        self._outbound_trunk_ids[spec.trunk_id] = trunk.sip_trunk_id
        return trunk.sip_trunk_id

    async def transfer_to_human(self, room: str, participant_identity: str, target_e164: str) -> bool:
        """Warm/blind SIP REFER transfer of the caller participant to a human fallback number."""
        normalized = normalize_e164(target_e164)
        if normalized is None:
            return False
        client = self._client()
        try:
            await client.sip.transfer_sip_participant(
                livekit_api.TransferSIPParticipantRequest(
                    room_name=room,
                    participant_identity=participant_identity,
                    transfer_to=f"tel:{normalized}",
                    play_dialtone=True,
                )
            )
            return True
        except Exception as error:
            logger.warning("transfer in room %s failed: %s", room, type(error).__name__)
            return False
        finally:
            await client.aclose()

    async def _owner_and_declaration(self, slug: str) -> tuple[uuid.UUID, str | None, str | None]:
        """The tenant id, owner's mobile, and declaration its outbound AI calls are placed under."""
        settings = self._settings
        assert settings.billing_database_url is not None
        connection = await asyncpg.connect(settings.billing_database_url.get_secret_value(), timeout=10)
        try:
            row = await connection.fetchrow(
                "SELECT tenant_id, owner_mobile_e164, a2p_declaration_ref FROM tenants "
                "WHERE slug = $1 AND pii_erased_at IS NULL",
                slug,
            )
        finally:
            await connection.close()
        if row is None:
            raise DialRefusedError(f"There is no business {slug!r}.")
        return uuid.UUID(str(row["tenant_id"])), row["owner_mobile_e164"], row["a2p_declaration_ref"]

    async def call_owner(
        self,
        engine: EngineOptions | None,
        llm: LlmStreamingProvider | None,
        tts: StreamingTtsProvider | None,
        *,
        tenant_slug: str | None = None,
        agent_id: uuid.UUID | None = None,
        meter_billing: bool = False,
        ring_timeout_seconds: int | None = None,
    ) -> dict[str, str | None]:
        """Ring the business owner's own mobile and, once they answer, run the call.

        This is the owner self-test line: it rings the registered owner mobile on record with
        ``PURPOSE_TEST`` consent (without requiring external lead A2P clearance), and meters
        starter/prepaid credits when ``meter_billing`` is enabled. With no ``engine``, the call
        uses the plan's voice settings and the agent's own voice, like every other phone call.
        """
        settings = self._settings
        if not self.can_dial:
            raise DialRefusedError("Outbound calling is not set up on this server yet.")
        if settings.database_url is None or settings.billing_database_url is None:
            raise DialRefusedError("The worker has no database settings.")
        if len(self._calls) >= settings.max_concurrent_calls:
            raise DialRefusedError("Other calls are in progress. Try again shortly.")
        target_slug = (tenant_slug or settings.phone_tenant_slug).strip()
        tenant_id, owner, declaration = await self._owner_and_declaration(target_slug)
        if owner is None:
            raise DialRefusedError("This business has no owner mobile on record.")
        if meter_billing:
            await self._check_outbound_balance(tenant_id)
        effective_declaration = declaration or "OWNER_SELF_TEST"
        bounded_ring = max(5, min(_RING_SECONDS, int(ring_timeout_seconds or 18)))
        room, trunk = await self._ring(owner, max_ring_seconds=bounded_ring)
        task = asyncio.create_task(
            self._answer(
                room,
                owner,
                outbound_declaration=effective_declaration,
                engine=engine,
                llm=llm,
                tts=tts,
                slug=target_slug,
                telco_route_key=f"{trunk.provider}_OUTBOUND",
                agent_id=agent_id,
                meter_billing=meter_billing,
                include_paused=True,
            )
        )
        self._calls[room] = task
        task.add_done_callback(lambda _: self._calls.pop(room, None))
        return {"room": room, "to_last4": owner[-4:]}

    async def call_sandbox_phone(
        self,
        phone_e164: str,
        facts: TenantFacts,
        engine: EngineOptions,
        llm: LlmStreamingProvider,
        tts: StreamingTtsProvider,
    ) -> dict[str, str | None]:
        """Dial a test mobile number from the internal Product Playground (unmetered, no DB log)."""
        if not self.can_dial:
            raise DialRefusedError("Outbound calling is not set up on this server yet.")
        if len(self._calls) >= self._settings.max_concurrent_calls:
            raise DialRefusedError("Other calls are in progress. Try again shortly.")
        clean_phone = normalize_e164(phone_e164)
        if not clean_phone:
            raise DialRefusedError("Enter a valid Indian mobile number (e.g. +919876543210).")
        number = self._settings.phone_number_e164
        if not number:
            raise DialRefusedError("Phone line caller-ID number is not configured.")
        room, trunk = await self._ring(clean_phone)

        async def _run_sandbox() -> None:
            try:
                session = CallSession(
                    CallSettings(
                        livekit_url=self._settings.livekit_url,
                        token=self._agent_token(room, facts.persona),
                        room_name=room,
                        engine=engine,
                        max_seconds=self._settings.max_call_seconds,
                        direction="OUTBOUND",
                        route="A2P_DECLARED_NUMBER",
                        line=number,
                        consent_purpose=PURPOSE_TEST,
                        telco_route_key=f"{trunk.provider}_OUTBOUND",
                    ),
                    facts,
                    llm,
                    self._providers.streaming_asr,
                    tts,
                    None,
                    None,
                    None,
                    self._services.cogs,
                    None,
                    None,
                    fallback_tts=self._providers.streaming_tts,
                )
                await session.run()
            except Exception:
                logger.exception("sandbox phone call in room %s failed", room)
            finally:
                await self._hang_up(room)

        task = asyncio.create_task(_run_sandbox())
        self._calls[room] = task
        task.add_done_callback(lambda _: self._calls.pop(room, None))
        return {"room": room, "to_last4": clean_phone[-4:]}

    async def _ring(
        self, number: str, *, tenant_id: uuid.UUID | None = None, max_ring_seconds: int | None = None
    ) -> tuple[str, TrunkSpec]:
        """Ring a number through the lowest-cost healthy outbound trunk, with automatic failover."""
        await self._trunks.load_trunks()
        candidates = self._trunks.candidates_for_outbound(tenant_id)
        if not candidates:
            raise DialRefusedError("No healthy outbound SIP trunk is available right now.")
        last_detail = "No trunk answered"
        started = asyncio.get_running_loop().time()
        ring_cap = max(5, min(_RING_SECONDS, int(max_ring_seconds))) if max_ring_seconds else _RING_SECONDS
        for trunk in candidates:
            elapsed = asyncio.get_running_loop().time() - started
            remaining = ring_cap - elapsed
            if remaining < 2.0:
                break
            per_attempt_s = max(2, int(remaining))
            room = f"{OUTBOUND_ROOM_PREFIX}{secrets.token_hex(6)}"
            client = self._client()
            acquired = False
            try:
                await self._trunks.acquire_outbound(trunk)
                acquired = True
                trunk_id = await self._ensure_livekit_outbound_trunk(client, trunk)
                async with asyncio.timeout(per_attempt_s + 1.0):
                    await client.sip.create_sip_participant(
                        livekit_api.CreateSIPParticipantRequest(
                            sip_trunk_id=trunk_id,
                            sip_call_to=number,
                            room_name=room,
                            participant_identity=f"callee-{uuid.uuid4().hex[:8]}",
                            participant_name="Callee",
                            wait_until_answered=True,
                            ringing_timeout={"seconds": per_attempt_s},
                        )
                    )
                return room, trunk
            except TimeoutError:
                await self._hang_up(room)
                last_detail = "No answer within ring window"
                break
            except Exception as error:
                await self._hang_up(room)
                last_detail = getattr(error, "message", None) or type(error).__name__
                # Only mark trunk degraded on transport/carrier errors rather than normal busy/no-answer.
                lowered = last_detail.lower()
                if "timeout" in lowered or "unavailable" in lowered or "503" in lowered:
                    self._trunks.mark_failed(trunk)
                else:
                    raise DialRefusedError(f"The call was not answered: {last_detail}") from None
            finally:
                if acquired:
                    self._trunks.release_outbound(trunk)
                await client.aclose()
        raise DialRefusedError(f"The call was not answered: {last_detail}")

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

    async def _check_outbound_balance(self, tenant_id: uuid.UUID) -> None:
        """Refuse to ring a lead when the tenant's wallet cannot cover the first 30s pulse."""
        settings = self._settings
        assert settings.billing_database_url is not None
        conn = await asyncpg.connect(settings.billing_database_url.get_secret_value(), timeout=10)
        try:
            acct = await conn.fetchrow(
                "SELECT billing_mode, pulse_cost_paise, credit_limit_paise "
                "FROM billing_accounts WHERE tenant_id = $1",
                tenant_id,
            )
            if acct is None:
                raise DialRefusedError("This business has no billing account yet.")
            pulse_cost = int(acct["pulse_cost_paise"])
            credit_limit = int(acct["credit_limit_paise"])
            balance = int(
                await conn.fetchval(
                    "SELECT COALESCE(SUM(CASE WHEN credit_account = 'CUSTOMER_WALLET' "
                    "THEN amount_paise ELSE 0 END), 0)::bigint "
                    "- COALESCE(SUM(CASE WHEN debit_account = 'CUSTOMER_WALLET' "
                    "THEN amount_paise ELSE 0 END), 0)::bigint "
                    "FROM ledger_journal_entries WHERE tenant_id = $1",
                    tenant_id,
                )
                or 0
            )
        finally:
            await conn.close()
        if acct["billing_mode"] == "PREPAID_WALLET":
            if balance < pulse_cost:
                raise DialRefusedError("Insufficient wallet balance to place this call.")
        elif balance + credit_limit < pulse_cost:
            raise DialRefusedError("Credit limit exceeded for this business.")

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
        await self._check_outbound_balance(lead.tenant_id)
        # The room is counted as a call from the moment the phone starts ringing.
        ringing = f"ringing-{lead.lead_id}"
        current = asyncio.current_task()
        assert current is not None
        self._calls[ringing] = current
        try:
            room, trunk = await self._ring(lead.phone_e164, tenant_id=lead.tenant_id)
            return await self._answer(
                room,
                lead.phone_e164,
                outbound_declaration=declaration,
                slug=slug,
                lead=lead,
                telco_route_key=f"{trunk.provider}_OUTBOUND",
            )
        finally:
            self._calls.pop(ringing, None)

    async def _resolve_inbound_route(
        self, attributes: dict[str, str]
    ) -> tuple[str, str, str, str | None, uuid.UUID | None]:
        """Resolve an inbound SIP call to slug, route, key, diversion, agent_id."""
        settings = self._settings
        called = normalize_e164(attributes.get(ATTR_CALLED_NUMBER))
        headers = forwarding_headers_from_livekit(None, attributes)
        diversion_hops = parse_diversion(headers.diversion).hops if headers.diversion else ()
        history_hops = parse_history_info(headers.history_info).hops if headers.history_info else ()
        diverted_from = (
            diversion_hops[0].number if diversion_hops else history_hops[0].number if history_hops else None
        )

        raw_candidates = (called, *(h.number for h in diversion_hops), *(h.number for h in history_hops))
        candidates = [n for n in raw_candidates if n]
        if settings.billing_database_url is not None and candidates:
            try:
                conn = await asyncpg.connect(settings.billing_database_url.get_secret_value(), timeout=5)
                try:
                    rows = await conn.fetch(
                        """
                        SELECT n.e164_number, n.number_type, n.provider, t.slug, n.assigned_agent_id
                        FROM telecom_number_inventory AS n
                        JOIN tenants AS t ON t.tenant_id = n.assigned_tenant_id
                        WHERE n.e164_number = ANY($1::text[])
                          AND n.status = 'ACTIVE'
                          AND t.account_status = 'ACTIVE'
                          AND t.pii_erased_at IS NULL
                        """,
                        candidates,
                    )
                    fwd_rows = await conn.fetch(
                        """
                        SELECT owner_mobile_e164, slug, forwarding_agent_id
                        FROM tenants
                        WHERE owner_mobile_e164 = ANY($1::text[])
                          AND forwarding_setup_method IS NOT NULL
                          AND account_status = 'ACTIVE'
                          AND pii_erased_at IS NULL
                        """,
                        candidates,
                    )
                    by_number = {str(r["e164_number"]): r for r in rows}
                    if (
                        called
                        and called in by_number
                        and by_number[called]["number_type"] != "SHARED_INGRESS_DID"
                    ):
                        hit = by_number[called]
                        raw_aid = hit.get("assigned_agent_id")
                        agent_id = uuid.UUID(str(raw_aid)) if raw_aid else None
                        return (
                            str(hit["slug"]),
                            "INBOUND_DEDICATED_DID",
                            f"{hit['provider']}_INBOUND",
                            diverted_from,
                            agent_id,
                        )
                    for hop_num in candidates:
                        if hop_num in by_number:
                            hit = by_number[hop_num]
                            raw_aid = hit.get("assigned_agent_id")
                            agent_id = uuid.UUID(str(raw_aid)) if raw_aid else None
                            return (
                                str(hit["slug"]),
                                "INBOUND_DIVERSION",
                                f"{hit['provider']}_INBOUND",
                                hop_num,
                                agent_id,
                            )
                    by_fwd = {str(r["owner_mobile_e164"]): r for r in fwd_rows}
                    for hop_num in candidates:
                        if hop_num in by_fwd:
                            hit = by_fwd[hop_num]
                            raw_fid = hit.get("forwarding_agent_id")
                            agent_id = uuid.UUID(str(raw_fid)) if raw_fid else None
                            await conn.execute(
                                "UPDATE tenants SET forwarding_verified = TRUE, "
                                "forwarding_verified_at = COALESCE(forwarding_verified_at, NOW()) "
                                "WHERE slug = $1 AND NOT COALESCE(forwarding_verified, FALSE)",
                                str(hit["slug"]),
                            )
                            return (
                                str(hit["slug"]),
                                "INBOUND_DIVERSION",
                                "PLIVO_INBOUND",
                                hop_num,
                                agent_id,
                            )
                finally:
                    await conn.close()
            except (asyncpg.PostgresError, OSError, TimeoutError) as error:
                logger.warning("inbound number lookup failed; falling back: %s", type(error).__name__)

        return (
            settings.phone_tenant_slug,
            "INBOUND_DIVERSION" if diverted_from else "INBOUND_DEDICATED_DID",
            "PLIVO_INBOUND",
            diverted_from,
            None,
        )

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
        inbound_route: str | None = None,
        telco_route_key: str | None = None,
        agent_id: uuid.UUID | None = None,
        meter_billing: bool = True,
        include_paused: bool = False,
    ) -> uuid.UUID | None:
        """Run one phone call to its end. Returns the id of its call row, when it has one.

        ``include_paused`` is for the owner's test call: it runs the employee it names even while
        that employee is paused. Every other call goes only to an active employee.
        """
        settings = self._settings
        number = settings.phone_number_e164
        assert number is not None
        assert settings.database_url is not None
        assert settings.billing_database_url is not None
        outbound = outbound_declaration is not None
        call_id: uuid.UUID | None = None
        target_slug = slug or settings.phone_tenant_slug
        resolved_agent = agent_id or (lead.agent_id if lead is not None else None)
        prefer_role = (
            None if resolved_agent is not None else ("INBOUND_RECEPTIONIST" if not outbound else None)
        )
        try:
            facts = await load_tenant_facts(
                target_slug,
                settings.database_url.get_secret_value(),
                settings.billing_database_url.get_secret_value(),
                agent_id=resolved_agent,
                prefer_role=prefer_role,
                include_paused=include_paused,
            )
            resolved_engine = engine or await load_plan_voice_profile(
                target_slug,
                settings.billing_database_url.get_secret_value(),
                default_llm_model=settings.gemini_primary_model,
                default_asr_model=settings.default_asr_model,
                voice_overrides=facts.agent_voices,
                primary_language=facts.primary_language,
                supported_languages=facts.supported_languages,
                language_mode=facts.language_mode,
                agent_pace=facts.agent_pace,
                agent_emotion=facts.agent_emotion,
                agent_barge_in=facts.agent_barge_in,
                agent_silence_ms=facts.agent_silence_ms,
                agent_tts_engine=facts.agent_tts_engine,
                agent_unified_voice=facts.agent_unified_voice,
                agent_ambient_sound=facts.agent_ambient_sound,
                agent_ambient_volume=facts.agent_ambient_volume,
                agent_call_mode=facts.agent_call_mode,
                agent_gemini_live_voice=facts.agent_gemini_live_voice,
            )
            resolved_llm = llm or self._providers.llm_streaming
            resolved_tts = tts or self._providers.streaming_tts
            if llm is None and self._engines is not None:
                try:
                    candidate_llm = self._engines.llm(resolved_engine.llm_model)
                    if getattr(candidate_llm, "residency", None) is DataResidency.INDIA:
                        resolved_llm = candidate_llm
                except EngineUnavailableError:
                    pass
            if tts is None and self._engines is not None:
                with contextlib.suppress(EngineUnavailableError):
                    resolved_tts = self._engines.tts(resolved_engine.tts_engine)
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
                    agent_id=facts.agent_id,
                )
                call_id = log.call_id
            if lead is not None:
                camp_ctx = (
                    f"Campaign: {lead.campaign_name}"
                    if lead.is_bulk_campaign and lead.campaign_name
                    else None
                )
                facts = facts.for_lead(
                    lead.name,
                    lead.source,
                    lead.note,
                    is_bulk_campaign=lead.is_bulk_campaign,
                    campaign_context=camp_ctx,
                )
            session = CallSession(
                CallSettings(
                    livekit_url=settings.livekit_url,
                    token=self._agent_token(room, facts.persona),
                    room_name=room,
                    engine=resolved_engine,
                    max_seconds=settings.max_call_seconds,
                    direction="OUTBOUND" if outbound else "INBOUND",
                    route="A2P_DECLARED_NUMBER" if outbound else (inbound_route or "INBOUND_DEDICATED_DID"),
                    line=number,
                    a2p_declaration_ref=outbound_declaration,
                    # An outbound call is either to a lead, or the owner ringing their own
                    # phone from the Control Room to try the line.
                    consent_purpose=None if not outbound else PURPOSE_LEAD if lead else PURPOSE_TEST,
                    telco_route_key=telco_route_key or ("PLIVO_OUTBOUND" if outbound else "PLIVO_INBOUND"),
                ),
                facts,
                resolved_llm,
                self._providers.streaming_asr,
                resolved_tts,
                log,
                self._services.meter(log) if meter_billing else None,
                self._services.consent,
                self._services.cogs,
                self._services.memory,
                self._services.post_call,
                fallback_tts=self._providers.streaming_tts,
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
        attributes = dict(participant.attributes)
        tenant_slug, inbound_route, telco_route_key, _, agent_id = await self._resolve_inbound_route(
            attributes
        )
        task = asyncio.create_task(
            self._answer(
                room,
                caller_number(attributes),
                slug=tenant_slug,
                inbound_route=inbound_route,
                telco_route_key=telco_route_key,
                agent_id=agent_id,
            )
        )
        self._calls[room] = task
        task.add_done_callback(lambda _: self._calls.pop(room, None))
        logger.info("answering a phone call in room %s for tenant %s (%s)", room, tenant_slug, inbound_route)
        return web.json_response({"status": "answering", "tenant": tenant_slug})

    async def aclose(self) -> None:
        for task in list(self._calls.values()):
            task.cancel()
        await asyncio.gather(*self._calls.values(), return_exceptions=True)
        await self._trunks.aclose()
        if self._engines is not None:
            await self._engines.aclose()


def add_phone_routes(app: web.Application, calls: PhoneCalls) -> None:
    app.router.add_post("/livekit/webhook", calls.webhook)
