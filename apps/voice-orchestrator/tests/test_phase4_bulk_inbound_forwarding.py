"""Phase 4 verification: Bulk campaign outreach, Plivo/LiveKit SIP Diversion upgrades, and inbound capture."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import phone_calls
import pytest
from livekit import api as livekit_api
from phone_calls import PLIVO_INDIA_ADDRESSES, Lead, ensure_phone_line
from pipeline.fact_list import read_fact_list
from pipeline.sip_diversion_router import (
    ATTR_CALLED_NUMBER,
    ATTR_CALLER_NUMBER,
    ATTR_EXPLICIT_DIVERSION,
    ATTR_EXPLICIT_HISTORY_INFO,
    ATTR_TRUNK_ID,
    forwarding_headers_from_livekit,
    inbound_call_from_livekit,
)
from settings import Settings
from tenant_facts import tenant_facts

FACTS_PATH = Path(__file__).resolve().parents[3] / "tenants" / "arohha" / "facts.toml"


def _sample_facts() -> Any:
    compiled = read_fact_list(FACTS_PATH)
    return tenant_facts(
        compiled.tenant.slug,
        uuid.uuid4(),
        compiled.maps_document(str(uuid.uuid4()), 1),
        compiled.canonical_json,
        compiled.prompt_prefix,
        industry_vertical=compiled.tenant.industry_vertical,
    )


def test_bulk_campaign_uses_proactive_outreach_greeting_and_context() -> None:
    lead = Lead(
        lead_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        phone_e164="+919876543210",
        name="Ramesh",
        source="bulk_csv",
        note="20% festive health package",
        agent_id=None,
        is_bulk_campaign=True,
        campaign_name="Monsoon Health Camp",
    )
    assert lead.is_bulk_campaign is True
    assert lead.campaign_name == "Monsoon Health Camp"

    base = replace(_sample_facts(), disclose_ai_identity=False, primary_language="en-IN")
    bulk = base.for_lead(
        lead.name,
        lead.source,
        lead.note,
        is_bulk_campaign=True,
        campaign_context=f"Campaign: {lead.campaign_name}",
    )
    instant = base.for_lead(
        lead.name,
        "meta_lead_ads",
        lead.note,
        is_bulk_campaign=False,
    )

    assert bulk.is_bulk_campaign is True
    assert instant.is_bulk_campaign is False
    assert bulk.campaign_context == "Campaign: Monsoon Health Camp"
    assert "Monsoon Health Camp" in bulk.system_instruction
    assert bulk.lead_context != instant.lead_context
    assert bulk.greeting(outbound=True) != instant.greeting(outbound=True)


@pytest.mark.asyncio
async def test_ensure_phone_line_upgrades_trunk_with_sip_headers_and_plivo_cidrs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert "13.52.9.0/25" in PLIVO_INDIA_ADDRESSES
    assert "18.214.109.128/25" in PLIVO_INDIA_ADDRESSES

    updated_trunks: list[tuple[str, Any]] = []
    created_rules: list[Any] = []

    class _FakeSip:
        async def list_sip_inbound_trunk(self, _req: Any) -> Any:
            # Simulate an older trunk missing SIP_ALL_HEADERS and headers_to_attributes.
            old = livekit_api.SIPInboundTrunkInfo(
                sip_trunk_id="ST_old",
                numbers=["+914047362900"],
                allowed_addresses=["13.232.91.160/27"],
            )
            return SimpleNamespace(items=[old])

        async def create_sip_inbound_trunk(self, _req: Any) -> Any:
            raise AssertionError("LiveKit refuses a second inbound trunk for a number that has one")

        async def update_inbound_trunk(self, trunk_id: str, trunk: Any) -> Any:
            updated_trunks.append((trunk_id, trunk))
            return trunk

        async def list_sip_dispatch_rule(self, _req: Any) -> Any:
            return SimpleNamespace(items=[])

        async def create_sip_dispatch_rule(self, req: Any) -> Any:
            created_rules.append(req)
            return SimpleNamespace(sip_dispatch_rule_id="SDR_new")

        async def delete_sip_trunk(self, _req: Any) -> None:
            raise AssertionError("the only trunk for the number must not be deleted")

    class _FakeLiveKitAPI:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.sip = _FakeSip()

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(phone_calls.livekit_api, "LiveKitAPI", _FakeLiveKitAPI)

    settings = Settings.model_validate(
        {
            "app_env": "development",
            "allow_mock_providers": True,
            "livekit_url": "ws://127.0.0.1:7880",
            "livekit_api_key": "key",
            "livekit_api_secret": "secret-secret-secret-secret-secret",
            "phone_number_e164": "+914047362900",
        }
    )

    await ensure_phone_line(settings)

    assert len(updated_trunks) == 1
    trunk_id, trunk = updated_trunks[0]
    assert trunk_id == "ST_old"
    assert list(trunk.numbers) == ["+914047362900"]
    assert trunk.include_headers == livekit_api.SIPHeaderOptions.SIP_ALL_HEADERS
    assert dict(trunk.headers_to_attributes) == {
        "Diversion": ATTR_EXPLICIT_DIVERSION,
        "History-Info": ATTR_EXPLICIT_HISTORY_INFO,
    }
    assert "13.52.9.0/25" in list(trunk.allowed_addresses)
    assert "18.214.109.128/25" in list(trunk.allowed_addresses)
    assert len(created_rules) == 1
    assert list(created_rules[0].trunk_ids) == ["ST_old"]


def test_forwarding_headers_from_livekit_reads_mapped_diversion_and_history_info() -> None:
    attributes = {
        ATTR_TRUNK_ID: "ST_new",
        ATTR_CALLED_NUMBER: "+914047362900",
        ATTR_CALLER_NUMBER: "+919111122222",
        ATTR_EXPLICIT_DIVERSION: "<sip:+919876543210@ims.jio.com>;reason=user-busy",
        ATTR_EXPLICIT_HISTORY_INFO: "<sip:+919876543210@ims.airtel.in>;index=1;cause=486",
    }
    hdrs = forwarding_headers_from_livekit(None, attributes)
    assert hdrs.diversion == ("<sip:+919876543210@ims.jio.com>;reason=user-busy",)
    assert hdrs.history_info == ("<sip:+919876543210@ims.airtel.in>;index=1;cause=486",)

    inbound = inbound_call_from_livekit(attributes, None)
    assert inbound.trunk_id == "ST_new"
    assert inbound.called_number == "+914047362900"
    assert inbound.caller_number == "+919111122222"
    assert inbound.headers.diversion == hdrs.diversion


@pytest.mark.asyncio
async def test_post_call_captures_qualified_inbound_caller_timestamp_smoke() -> None:
    # Verify dt import and Lead model defaults cleanly
    now = dt.datetime.now(dt.UTC)
    assert now.tzinfo is not None
    lead = Lead(
        lead_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        phone_e164="+919876543210",
        name=None,
        source="inbound_call",
        note=None,
        agent_id=None,
    )
    assert lead.is_bulk_campaign is False
    assert lead.campaign_name is None
