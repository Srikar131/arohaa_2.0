"""Phase 4 verification: Speed-to-Lead universal connectors, agent_id forwarding, and rich lead facts."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

import pytest
from crm_connectors import CRM_PROVIDERS, CrmWebhookService, normalize_crm_payload
from lead_store import LeadStore


def test_universal_speed_to_lead_normalizers() -> None:
    samples: dict[str, dict[str, Any]] = {
        "GENERIC_WEBHOOK": {
            "name": "Priya Sharma",
            "phone": "9876543210",
            "service": "Root Canal",
            "note": "Need urgent slot today",
            "language": "en-IN",
        },
        "GOOGLE_SHEETS": {
            "sheet_name": "October Leads",
            "row_number": 5,
            "values": {
                "name": "Kiran Reddy",
                "phone": "09876543211",
                "service": "2BHK Flat",
                "note": "Interested in Diwali offer",
                "language": "te-IN",
            },
        },
        "WEBSITE_WIDGET": {
            "name": "Ananya",
            "phone": "+91 98765 43212",
            "service": "Bridal Package",
            "message": "Call back with pricing",
            "page_url": "https://salon.example.in/bridal",
            "utm_source": "google",
        },
        "META_LEAD_ADS": {
            "campaign_name": "Hyderabad Implants",
            "leadgen_id": "lg_4455",
            "field_data": [
                {"name": "full_name", "values": ["Suresh Babu"]},
                {"name": "phone_number", "values": ["+919876543213"]},
                {"name": "service", "values": ["Dental Implant"]},
            ],
        },
        "INDIAMART": {
            "RESPONSE": {
                "UNIQUE_QUERY_ID": "IM-7788",
                "SENDER_NAME": "Rakesh Traders",
                "SENDER_MOBILE": "919876543214",
                "SENDER_CITY": "Vijayawada",
                "QUERY_PRODUCT_NAME": "5kW Solar Inverter",
                "QUERY_MESSAGE": "Need wholesale rate for 10 units",
            }
        },
    }

    assert set(samples).issubset(CRM_PROVIDERS)
    for provider, body in samples.items():
        lead = normalize_crm_payload(provider, body)
        assert lead.provider == provider
        assert lead.phone_e164.startswith("+91")
        assert len(lead.phone_e164) == 13
        assert lead.customer_name
        assert lead.call_objective
        assert lead.dynamic_session_facts["crm_provider"] == provider

    sheets_lead = normalize_crm_payload("GOOGLE_SHEETS", samples["GOOGLE_SHEETS"])
    assert sheets_lead.language_preference == "te-IN"
    assert "October Leads" in sheets_lead.call_objective

    meta_lead = normalize_crm_payload("META_LEAD_ADS", samples["META_LEAD_ADS"])
    assert meta_lead.customer_name == "Suresh Babu"
    assert "Hyderabad Implants" in meta_lead.call_objective


class _FakeConnCtx:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    async def __aenter__(self) -> Any:
        return self._conn

    async def __aexit__(self, *_args: object) -> bool:
        return False


class _FakeTxCtx:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> bool:
        return False


class _FakePool:
    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def acquire(self) -> _FakeConnCtx:
        return _FakeConnCtx(self._conn)


@pytest.mark.asyncio
async def test_crm_webhook_service_forwards_agent_id_and_facts() -> None:
    agent_id = str(uuid.uuid4())
    tenant_id = uuid.uuid4()
    dispatched: list[tuple[uuid.UUID, dict[str, Any]]] = []

    class _CrmConn:
        async def fetchrow(self, _sql: str, *_args: object) -> dict[str, Any]:
            return {
                "integration_id": uuid.uuid4(),
                "status": "CONNECTED",
                "credentials_encrypted": None,
                "config": json.dumps({"agent_id": agent_id, "default_language": "te-IN"}),
            }

    async def _fake_dispatch(tid: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
        dispatched.append((tid, payload))
        return {"lead_id": str(uuid.uuid4()), "status": "PENDING"}

    svc = CrmWebhookService(platform_database_url=None, lead_dispatch_fn=_fake_dispatch)

    async def _get_fake_pool() -> _FakePool:
        return _FakePool(_CrmConn())

    svc._get_pool = _get_fake_pool  # type: ignore[method-assign]

    body = json.dumps(
        {
            "campaign_name": "Summer Clinic Camp",
            "field_data": [
                {"name": "full_name", "values": ["Lakshmi"]},
                {"name": "phone_number", "values": ["9876543219"]},
                {"name": "service", "values": ["Dental Checkup"]},
            ],
        }
    ).encode("utf-8")

    result = await svc.ingest_webhook(
        tenant_id=tenant_id,
        provider="META_LEAD_ADS",
        raw_body=body,
        headers={},
        lead_store=None,
        authenticated_via_api_key=True,
    )
    assert result["accepted"] is True
    assert result["provider"] == "META_LEAD_ADS"
    assert len(dispatched) == 1
    tid, lead_payload = dispatched[0]
    assert tid == tenant_id
    assert lead_payload["agent_id"] == agent_id
    assert lead_payload["language_preference"] == "te-IN"
    assert lead_payload["dynamic_session_facts"]["crm_provider"] == "META_LEAD_ADS"


@pytest.mark.asyncio
async def test_lead_store_preserves_dynamic_facts_and_language() -> None:
    tenant_id = uuid.uuid4()
    inbox_id = uuid.uuid4()
    lead_id = uuid.uuid4()
    captured_facts: list[dict[str, Any]] = []
    notified: list[tuple[str, uuid.UUID]] = []

    class _LeadConn:
        def transaction(self) -> _FakeTxCtx:
            return _FakeTxCtx()

        async def execute(self, *_args: object) -> str:
            return "OK"

        async def fetchval(self, sql: str, *_args: object) -> Any:
            if "tenant_agents" in sql:
                return 1
            return inbox_id

        async def fetchrow(self, _sql: str, *args: object) -> dict[str, Any]:
            # $5 is the dynamic_session_facts JSON string.
            captured_facts.append(json.loads(str(args[4])))
            return {
                "lead_id": lead_id,
                "status": "PENDING",
                "next_attempt_at": dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.UTC),
                "created": True,
            }

    store = LeadStore("postgresql://u:p@127.0.0.1:5432/db")

    async def _get_fake_pool() -> _FakePool:
        return _FakePool(_LeadConn())

    async def _fake_notify(lid: str, tid: uuid.UUID) -> None:
        notified.append((lid, tid))

    store._get_pool = _get_fake_pool  # type: ignore[method-assign]
    store._notify_dialer = _fake_notify  # type: ignore[method-assign]

    res = await store.add_lead(
        tenant_id,
        {
            "phone": "9876543210",
            "name": "Ravi",
            "source": "meta_lead_ads",
            "note": "Interested in dental implants",
            "agent_id": str(uuid.uuid4()),
            "language_preference": "te-IN",
            "dynamic_session_facts": {
                "crm_provider": "META_LEAD_ADS",
                "campaign_name": "Hyderabad Dental",
            },
        },
    )
    assert res["lead_id"] == str(lead_id)
    assert notified == [(str(lead_id), tenant_id)]
    assert len(captured_facts) == 1
    saved = captured_facts[0]
    assert saved["note"] == "Interested in dental implants"
    assert saved["language_preference"] == "te-IN"
    assert saved["crm_provider"] == "META_LEAD_ADS"
    assert saved["campaign_name"] == "Hyderabad Dental"
