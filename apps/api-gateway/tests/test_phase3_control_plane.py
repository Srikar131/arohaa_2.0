"""Phase 3 end-to-end tests: real India-resident adapters, CRM webhooks, Customer SaaS & FinOps API."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import uuid
from collections.abc import Mapping
from typing import Any

import pytest
from auth import (
    CustomerAuthError,
    hash_password,
    issue_customer_token,
    verify_customer_token,
    verify_password,
)
from crm_connectors import (
    CRM_PROVIDERS,
    CrmWebhookService,
    normalize_crm_payload,
    verify_crm_hmac,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fact_builder import build_manual_fact_graph, build_website_fact_graph
from fastapi.testclient import TestClient
from lead_store import LEADS_SCOPE, PORTAL_SESSION_SCOPE, ApiKeyOwner
from main import create_app
from outbox_relay import UnsafeWebhookTargetError, sign_outbox_payload, validate_webhook_url_safe
from providers.dlt_dnd import IndiaDltDndLookupProvider
from providers.gcp_auth import GcpTokenSource, HttpJsonResponse
from providers.gcp_kms import GcpKmsProvider
from providers.gcp_storage import GcsObjectStorageProvider
from providers.razorpay import RazorpayPaymentsProvider
from providers.whatsapp_cloud import (
    InMemoryCloudWhatsappStore,
    MetaWhatsappCloudProvider,
)
from pydantic import SecretStr
from settings import Settings
from website_ingestor import UnsafeIngestUrlError, ingest_website_url, parse_html_to_fact_draft

from arohha_contracts.generated.whatsapp_cards_v1 import (
    MissedCallCard,
    NeedsYouOwnerCard,
    OwnerReply,
    QuickReply,
)
from arohha_contracts.provider_gate import (
    API_GATEWAY_APP,
    get_provider,
    provider_variable,
)
from arohha_contracts.providers import (
    PORT_PROTOCOLS,
    DataResidency,
    KmsInvalidCiphertextError,
    MandateDebitRequest,
    PaymentOrderRequest,
    PreferenceQuery,
    ProviderDataResidencyError,
    ProviderPort,
    PutObjectRequest,
    UpiMandateRequest,
    WhatsappStatusUpdate,
)


def _rsa_private_key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


def _fake_sa_env(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    sa = json.dumps(
        {
            "type": "service_account",
            "project_id": "arohha-india-prod",
            "client_email": "arohha@arohha-india-prod.iam.gserviceaccount.com",
            "private_key": _rsa_private_key_pem(),
        }
    )
    env = {
        "APP_ENV": "production",
        "ALLOW_MOCK_PROVIDERS": "false",
        "DATABASE_URL": "postgresql://arohha_app:pw@127.0.0.1:5432/arohha",
        "GCP_REGION": "asia-south1",
        "GCP_SERVICE_ACCOUNT_JSON": sa,
        "RAZORPAY_KEY_ID": "rzp_live_123456",
        "RAZORPAY_KEY_SECRET": "sec_123456",
        "RAZORPAY_WEBHOOK_SECRET": "whsec_123456",
        "WHATSAPP_PHONE_NUMBER_ID": "10987654321",
        "WHATSAPP_ACCESS_TOKEN": "EAAB_live_token",
        "WHATSAPP_APP_SECRET": "meta_app_secret",
        "WHATSAPP_VERIFY_TOKEN": "arohha_verify_token",
        "DLT_SCRUB_API_URL": "https://dlt.example.in",
        "DLT_SCRUB_API_KEY": "dlt_key_123",
    }
    if extra:
        env.update(extra)
    return env


def test_provider_gate_loads_all_five_real_adapters_in_production() -> None:
    env = _fake_sa_env(
        {
            provider_variable(ProviderPort.WHATSAPP): "meta_cloud",
            provider_variable(ProviderPort.PAYMENTS): "razorpay",
            provider_variable(ProviderPort.DLT_DND_LOOKUP): "india_dlt",
            provider_variable(ProviderPort.OBJECT_STORAGE): "gcp_gcs",
            provider_variable(ProviderPort.KEY_MANAGEMENT): "gcp_kms",
        }
    )
    assert API_GATEWAY_APP == "api-gateway"
    for port in (
        ProviderPort.WHATSAPP,
        ProviderPort.PAYMENTS,
        ProviderPort.DLT_DND_LOOKUP,
        ProviderPort.OBJECT_STORAGE,
        ProviderPort.KEY_MANAGEMENT,
    ):
        adapter = get_provider(port, environ=env)
        assert isinstance(adapter, PORT_PROTOCOLS[port])
        assert adapter.residency is DataResidency.INDIA
        assert not getattr(adapter, "MOCK_PROVIDER_NOT_FOR_PROD", False)


@pytest.mark.asyncio
async def test_razorpay_provider_orders_mandates_and_webhook_hmac() -> None:
    async def transport(
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout_seconds: float = 15.0,
    ) -> HttpJsonResponse:
        payload = json.loads(body.decode("utf-8")) if body else None
        if url.endswith("/orders"):
            amt = payload["amount"] if payload else 50000
            return HttpJsonResponse(
                status=200,
                body=json.dumps(
                    {
                        "id": "order_Rzp001",
                        "amount": amt,
                        "amount_paid": 0,
                        "amount_due": amt,
                        "currency": "INR",
                        "receipt": (payload or {}).get("receipt", "rcpt_1"),
                        "status": "created",
                        "attempts": 0,
                        "created_at": 1760000000,
                        "notes": (payload or {}).get("notes", {}),
                    }
                ).encode(),
                headers={},
            )
        if url.endswith("/customers"):
            return HttpJsonResponse(200, b'{"id":"cust_123"}', {})
        if url.endswith("/payments/create/recurring"):
            return HttpJsonResponse(200, b'{"razorpay_payment_id":"pay_rec1","status":"captured"}', {})
        if url.endswith("/cancel"):
            return HttpJsonResponse(200, b'{"id":"tok_1","customer_id":"cust_123","max_amount":50000}', {})
        return HttpJsonResponse(404, b"{}", {})

    rzp = RazorpayPaymentsProvider(
        key_id="rzp_live_x",
        key_secret="sec_y",
        webhook_secret="wh_secret",
        transport=transport,
    )
    order = await rzp.create_order(
        PaymentOrderRequest(amount_paise=120000, receipt="rcpt_test_1", notes={"tenant_id": "t1"})
    )
    assert order.order_id == "order_Rzp001"
    assert order.amount_paise == 120000

    mandate = await rzp.create_upi_mandate(
        UpiMandateRequest(customer_reference="Tenant A", max_amount_paise=2000000, receipt="m_1")
    )
    assert mandate.customer_id == "cust_123"

    debit_hi = await rzp.charge_upi_mandate(
        MandateDebitRequest(token_id="tok_1", amount_paise=1600000, receipt="deb_1")
    )
    assert debit_hi.requires_customer_approval is True
    assert debit_hi.status == "pending_customer_approval"

    cancelled = await rzp.cancel_upi_mandate("tok_1")
    assert cancelled.status == "cancelled"

    raw_wh = b'{"event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_1","amount":120000}}}}'
    sig = hmac.new(b"wh_secret", raw_wh, hashlib.sha256).hexdigest()
    assert rzp.verify_webhook_signature(raw_wh, sig) is True
    assert rzp.verify_webhook_signature(raw_wh, "deadbeef") is False
    ev = rzp.parse_webhook(raw_wh, "evt_001")
    assert ev.event == "payment.captured"


@pytest.mark.asyncio
async def test_meta_whatsapp_cloud_provider_send_dedup_and_status() -> None:
    store = InMemoryCloudWhatsappStore()
    sent_count = 0

    async def transport(
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout_seconds: float = 15.0,
    ) -> HttpJsonResponse:
        nonlocal sent_count
        sent_count += 1
        return HttpJsonResponse(200, f'{{"messages":[{{"id":"wamid.live-{sent_count}"}}]}}'.encode(), {})

    wa = MetaWhatsappCloudProvider(
        phone_number_id="1001",
        access_token="tok",
        app_secret="app_sec",
        verify_token="verify_123",
        store=store,
        transport=transport,
    )
    tenant_id = uuid.uuid4()
    esc_id = uuid.uuid4()
    card = NeedsYouOwnerCard(
        card_type="NEEDS_YOU_OWNER",
        tenant_id=tenant_id,
        call_id=uuid.uuid4(),
        escalation_id=esc_id,
        to_e164="+919876543210",
        summary_line="Caller asked about Sunday morning dental cleanings",
        caller_masked="+91 XXXXX XXX10",
        caller_language="en-IN",
        quick_replies=[
            QuickReply(id="reply_yes", title="Yes available"),
            QuickReply(id="reply_promote", title="Save to FAQ"),
        ],
        detail_url="https://app.arohha.in/escalations/1",
    )
    res1 = await wa.send_card(card, idempotency_key="idem-1")
    res2 = await wa.send_card(card, idempotency_key="idem-1")
    assert sent_count == 1
    assert res1.provider_message_id == "wamid.live-1"
    assert res2.duplicate is True

    missed = MissedCallCard(
        card_type="MISSED_SERVICE_CALL",
        tenant_id=tenant_id,
        call_id=uuid.uuid4(),
        to_e164="+919876543211",
        template_name="missed_call_followup",
        business_name="Smile Clinic",
        context_line="Sorry we missed your call.",
        buttons=[
            QuickReply(id="cb_now", title="Call me back"),
            QuickReply(id="cb_later", title="Call tomorrow"),
        ],
    )
    await wa.send_card(missed)
    updated = await wa.apply_status_update(
        tenant_id, WhatsappStatusUpdate(provider_message_id="wamid.live-1", status="DELIVERED")
    )
    assert updated is not None
    assert updated.status == "DELIVERED"

    inbound = await wa.record_owner_reply(
        OwnerReply(
            tenant_id=tenant_id,
            escalation_id=esc_id,
            reply_text="Yes, 9am to 1pm on Sundays",
            save_to_fact_graph=True,
            source="WHATSAPP",
        ),
        from_e164="+919876543210",
    )
    assert inbound.direction == "INBOUND"
    assert wa.verify_subscription_challenge("subscribe", "verify_123", "ch_ok") == "ch_ok"
    assert wa.verify_subscription_challenge("subscribe", "wrong", "ch_ok") is None

    payload = b'{"entry":[]}'
    sig = f"sha256={hmac.new(b'app_sec', payload, hashlib.sha256).hexdigest()}"
    assert wa.verify_webhook_signature(payload, sig) is True


@pytest.mark.asyncio
async def test_gcp_storage_and_kms_enforce_asia_south1_and_crypto_envelope() -> None:
    sa_pem = _rsa_private_key_pem()
    tokens = GcpTokenSource(
        client_email="arohha@arohha-india-prod.iam.gserviceaccount.com",
        private_key_pem=sa_pem,
        static_token="ya29.test-token",
    )
    with pytest.raises(ProviderDataResidencyError):
        GcsObjectStorageProvider(token_source=tokens, location="us-central1")
    with pytest.raises(ProviderDataResidencyError):
        GcpKmsProvider(token_source=tokens, location="europe-west1")

    objects: dict[str, bytes] = {}

    async def gcs_transport(
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout_seconds: float = 15.0,
    ) -> HttpJsonResponse:
        if method == "POST" and "upload/storage/v1" in url:
            objects["k"] = body or b""
            return HttpJsonResponse(
                200,
                b'{"name":"calls/c1.wav","bucket":"arohha-audio-in","etag":"e1","generation":"42","size":"5"}',
                {},
            )
        if method == "GET" and "alt=media" in url:
            return HttpJsonResponse(200, objects["k"], {})
        if method == "GET":
            return HttpJsonResponse(
                200,
                (
                    b'{"name":"calls/c1.wav","bucket":"arohha-audio-in","etag":"e1",'
                    b'"generation":"42","size":"5","contentType":"audio/wav"}'
                ),
                {},
            )
        return HttpJsonResponse(200, b"{}", {})

    gcs = GcsObjectStorageProvider(token_source=tokens, transport=gcs_transport)
    india_key = "projects/p/locations/asia-south1/keyRings/r/cryptoKeys/k"
    put_res = await gcs.put_object(
        PutObjectRequest(bucket="arohha-audio-in", key="calls/c1.wav", body=b"hello", kms_key_id=india_key)
    )
    assert put_res.version_id == "42"
    got = await gcs.get_object("arohha-audio-in", "calls/c1.wav")
    assert got.body == b"hello"
    signed = gcs.presign_get_url("arohha-audio-in", "calls/c1.wav", 600)
    assert "X-Goog-Algorithm=GOOG4-RSA-SHA256" in signed
    assert "X-Goog-Signature=" in signed

    stored_aad: dict[bytes, str] = {}

    async def kms_transport(
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout_seconds: float = 15.0,
    ) -> HttpJsonResponse:
        data = json.loads(body.decode()) if body else {}
        if url.endswith(":encrypt"):
            ct = base64.b64decode(data["plaintext"])[::-1]
            stored_aad[ct] = str(data["additionalAuthenticatedData"])
            return HttpJsonResponse(
                200, json.dumps({"ciphertext": base64.b64encode(ct).decode()}).encode(), {}
            )
        if url.endswith(":decrypt"):
            ct = base64.b64decode(data["ciphertext"])
            if stored_aad.get(ct) != data["additionalAuthenticatedData"]:
                return HttpJsonResponse(400, b'{"error":"INVALID_ARGUMENT"}', {})
            return HttpJsonResponse(
                200, json.dumps({"plaintext": base64.b64encode(ct[::-1]).decode()}).encode(), {}
            )
        if url.endswith("/cryptoKeyVersions"):
            ver = {"name": f"{india_key}/cryptoKeyVersions/1", "state": "ENABLED"}
            return HttpJsonResponse(200, json.dumps({"cryptoKeyVersions": [ver]}).encode(), {})
        if url.endswith(":destroy"):
            return HttpJsonResponse(200, b'{"destroyTime":"2026-12-25T00:00:00Z"}', {})
        return HttpJsonResponse(404, b"{}", {})

    kms = GcpKmsProvider(token_source=tokens, transport=kms_transport)
    dek = await kms.generate_data_key(india_key, encryption_context={"tenant": "t1", "principal": "p1"})
    plain = await kms.decrypt(dek.ciphertext_blob, encryption_context={"tenant": "t1", "principal": "p1"})
    assert plain == dek.plaintext
    with pytest.raises(KmsInvalidCiphertextError):
        await kms.decrypt(dek.ciphertext_blob, encryption_context={"tenant": "t1", "principal": "WRONG"})
    deleted = await kms.schedule_key_deletion(india_key, pending_window_days=14)
    assert deleted.state == "PendingDeletion"


@pytest.mark.asyncio
async def test_india_dlt_provider_promotional_block_and_fail_closed_unknown() -> None:
    async def transport(
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout_seconds: float = 15.0,
    ) -> HttpJsonResponse:
        if url.endswith("/v1/dnd/check"):
            req = json.loads((body or b"{}").decode())
            if req["recipient_e164"] == "+919999900001":
                return HttpJsonResponse(
                    200,
                    b'{"outcome":"BLOCKED","blocked_categories":["REAL_ESTATE"],"block_all_promotional":false}',
                    {},
                )
            return HttpJsonResponse(404, b"{}", {})
        return HttpJsonResponse(
            200,
            (
                b'{"status":"REGISTERED","telemarketer_id":"TM_1",'
                b'"header_clis":["+914012345678"],"consent_template_ids":["C1"]}'
            ),
            {},
        )

    dlt = IndiaDltDndLookupProvider(api_base_url="https://dlt.in", api_key="k", transport=transport)
    blocked = await dlt.check_recipient_preference(
        PreferenceQuery(
            recipient_e164="+919999900001",
            category="REAL_ESTATE",
            call_kind="PROMOTIONAL",
            at=dt.datetime.now(dt.UTC),
        )
    )
    assert blocked.outcome == "BLOCKED"
    unknown = await dlt.check_recipient_preference(
        PreferenceQuery(
            recipient_e164="+919999900002",
            category="REAL_ESTATE",
            call_kind="PROMOTIONAL",
            at=dt.datetime.now(dt.UTC),
        )
    )
    assert unknown.outcome == "UNKNOWN"
    reg = await dlt.lookup_sender_registration("PE_999")
    assert reg.status == "REGISTERED"
    assert reg.telemarketer_id == "TM_1"


def test_all_seven_crm_payload_normalizers_and_hmac() -> None:
    samples: dict[str, dict[str, Any]] = {
        "SHOPIFY": {
            "id": 991,
            "name": "#1042",
            "total_price": "2499.00",
            "customer": {"first_name": "Kiran", "last_name": "Rao", "phone": "9876543210"},
        },
        "WOOCOMMERCE": {
            "id": 55,
            "number": "WC-55",
            "total": "1499",
            "billing": {"first_name": "Priya", "last_name": "Nair", "phone": "09876543211"},
        },
        "ZOHO_CRM": {
            "data": [
                {
                    "id": "z1",
                    "Full_Name": "Suresh Kumar",
                    "Mobile": "+91 98765-43212",
                    "Lead_Source": "Website",
                }
            ]
        },
        "LEADSQUARED": {
            "ProspectID": "ls_7",
            "FirstName": "Asha",
            "LastName": "Verma",
            "Phone": "919876543213",
            "mx_Course_Interested": "NEET Crash Course",
        },
        "FRESHDESK": {
            "freshdesk_webhook": {
                "ticket_id": 88,
                "ticket_requester_name": "Vikram",
                "ticket_requester_phone": "+919876543214",
                "ticket_subject": "Installation delay",
            }
        },
        "PRACTO": {
            "patient": {"name": "Meena", "mobile": "9876543215"},
            "appointment": {"id": "ap1", "doctor_name": "Dr. Reddy", "slot_time": "11:00 AM"},
        },
        "HEALTHPLIX": {
            "visit_id": "hp1",
            "patient_name": "Ramesh",
            "mobile": "9876543216",
            "clinic_name": "Care Dental",
            "followup_date": "Tomorrow 5 PM",
        },
    }
    assert set(samples) <= CRM_PROVIDERS
    for provider, body in samples.items():
        lead = normalize_crm_payload(provider, body)
        assert lead.provider == provider
        assert lead.phone_e164.startswith("+91")
        assert len(lead.phone_e164) == 13
        assert lead.customer_name

    raw = b'{"hello":"world"}'
    b64_sig = base64.b64encode(hmac.new(b"s3cr3t", raw, hashlib.sha256).digest()).decode()
    assert verify_crm_hmac(raw, b64_sig, "s3cr3t", "SHOPIFY") is True
    assert verify_crm_hmac(raw, "bad", "s3cr3t", "SHOPIFY") is False


@pytest.mark.asyncio
async def test_customer_auth_website_ingestor_and_ssrf_guards() -> None:
    tid = uuid.uuid4()
    tok = issue_customer_token(secret="cust_secret", tenant_id=tid, user_id=tid, ttl_seconds=600)
    sess = verify_customer_token(tok, secret="cust_secret")
    assert sess.tenant_id == tid
    with pytest.raises(CustomerAuthError):
        verify_customer_token(tok, secret="wrong_secret")

    with pytest.raises(UnsafeIngestUrlError):
        await ingest_website_url("http://127.0.0.1:8080/internal", business_name="X")
    with pytest.raises(UnsafeWebhookTargetError):
        await validate_webhook_url_safe("https://169.254.169.254/latest/meta-data")

    draft = parse_html_to_fact_draft(
        source_url="https://smileclinic.in",
        html="""
        <html><head><title>Smile Dental Clinic Hyderabad</title></head>
        <body>
          <h1>Root Canal Treatment</h1>
          <p>Root Canal Specialist - Rs 3,500</p>
          <p>Dental Scaling & Polishing - INR 999</p>
          <p>Open Mon-Sat 9:00 AM to 8:00 PM</p>
          <script>alert('ignore me')</script>
        </body></html>
        """,
        business_name="Smile Dental",
        rendered_with="test",
    )
    assert any("3,500" in v for v in draft.entity_price_map.values())
    assert "business_hours" in draft.hours_map
    assert "ignore me" not in draft.compiled_prompt_prefix
    sig = sign_outbox_payload("wh_sec", 1700000000, b"{}")
    assert sig.startswith("v1=")


def test_phase3_http_routes_crm_customer_and_finops() -> None:
    class StubLeadStore:
        def __init__(self, tid: uuid.UUID) -> None:
            self.tid = tid
            self.dispatched: list[tuple[uuid.UUID, dict[str, Any]]] = []

        async def key_owner(self, api_key: str) -> ApiKeyOwner | None:
            if api_key == "arohha_live_test_key":
                return ApiKeyOwner(self.tid, uuid.uuid4(), (LEADS_SCOPE, PORTAL_SESSION_SCOPE))
            if api_key == "arohha_live_leads_only":
                return ApiKeyOwner(self.tid, uuid.uuid4(), (LEADS_SCOPE,))
            return None

        async def add_lead(self, tenant_id: uuid.UUID, payload: dict[str, Any]) -> dict[str, Any]:
            self.dispatched.append((tenant_id, payload))
            return {"lead_id": str(uuid.uuid4()), "status": "PENDING"}

        async def aclose(self) -> None:
            return None

    class StubCustomerStore:
        def __init__(self, tid: uuid.UUID) -> None:
            self.tid = tid

        async def get_roi_report(self, tenant_id: uuid.UUID, *, days: int = 30) -> dict[str, Any]:
            assert tenant_id == self.tid
            return {
                "tenant_id": str(tenant_id),
                "kpis": {"total_calls": 42, "converted_outcomes": 11, "total_spend_paise": 25200},
            }

        async def create_preset_agent(self, tenant_id: uuid.UUID, vertical: str) -> dict[str, Any]:
            return {
                "agent_id": str(uuid.uuid4()),
                "vertical": vertical.upper(),
                "role": "SPEED_TO_LEAD",
            }

        async def ingest_website_fact_graph(self, tenant_id: uuid.UUID, url: str) -> dict[str, Any]:
            raise UnsafeIngestUrlError("blocked localhost")

        async def aclose(self) -> None:
            return None

    class StubFinOpsStore:
        async def get_pnl_summary(self, *, days: int = 30) -> dict[str, Any]:
            return {
                "window_days": days,
                "summary": {
                    "total_calls": 42,
                    "total_revenue_paise": 25200,
                    "total_cogs_subpaise": 62000000,
                    "gross_margin_pct": 75.4,
                },
            }

        async def upsert_sip_trunk(self, body: dict[str, Any]) -> dict[str, Any]:
            return {"trunk_id": str(uuid.uuid4()), **body}

        async def aclose(self) -> None:
            return None

    tid = uuid.uuid4()
    admin_token = "admin_tok_" + "x" * 32
    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        admin_api_token=SecretStr(admin_token),
        customer_session_secret=SecretStr("cust_secret_" + "x" * 32),
    )
    app = create_app(settings=settings, probes=())
    stub_leads = StubLeadStore(tid)
    app.state.lead_store = stub_leads
    app.state.customer_store = StubCustomerStore(tid)
    app.state.finops_store = StubFinOpsStore()
    app.state.crm_service = CrmWebhookService(None)

    with TestClient(app) as client:
        # A key that only sends leads, as every key a business creates is, never becomes a login.
        leads_only = client.post("/customer/v1/auth/session", json={"api_key": "arohha_live_leads_only"})
        assert leads_only.status_code == 403
        assert "access_token" not in leads_only.text

        auth_res = client.post("/customer/v1/auth/session", json={"api_key": "arohha_live_test_key"})
        assert auth_res.status_code == 200
        bearer = auth_res.json()["access_token"]

        roi = client.get("/customer/v1/roi", headers={"Authorization": f"Bearer {bearer}"})
        assert roi.status_code == 200
        assert roi.json()["kpis"]["total_calls"] == 42
        assert "total_cogs_subpaise" not in roi.text

        preset = client.post(
            "/customer/v1/agents/preset",
            headers={"Authorization": f"Bearer {bearer}"},
            json={"vertical": "REAL_ESTATE"},
        )
        assert preset.status_code == 201
        assert preset.json()["vertical"] == "REAL_ESTATE"

        bad_url = client.post(
            "/customer/v1/fact-graphs/ingest-url",
            headers={"Authorization": f"Bearer {bearer}"},
            json={"url": "http://127.0.0.1/secret"},
        )
        assert bad_url.status_code == 422

        crm_res = client.post(
            "/v1/crm/ZOHO_CRM/webhook",
            headers={"Authorization": "Bearer arohha_live_test_key"},
            json={"Full_Name": "Anitha Rao", "Phone": "9876501234", "Lead_Source": "Meta Ads"},
        )
        assert crm_res.status_code == 202
        body = crm_res.json()
        assert body["accepted"] is True
        assert body["sla_target_seconds"] == 30
        assert len(stub_leads.dispatched) == 1
        assert stub_leads.dispatched[0][1]["phone"] == "+919876501234"

        assert client.get("/admin/v1/finops/pnl").status_code == 401
        pnl = client.get("/admin/v1/finops/pnl", headers={"Authorization": f"Bearer {admin_token}"})
        assert pnl.status_code == 200
        assert pnl.json()["summary"]["gross_margin_pct"] == 75.4

        trunk = client.post(
            "/admin/v1/fleet/trunks",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "name": "plivo-mumbai-01",
                "provider": "PLIVO",
                "direction": "BOTH",
                "sip_address": "12345.zt.plivo.com",
                "max_concurrent_channels": 200,
                "max_cps": 25,
                "cost_per_minute_subpaise": 420000,
            },
        )
        assert trunk.status_code == 201
        assert trunk.json()["provider"] == "PLIVO"


def test_production_boot_with_gateway_vendor_ports_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ALLOW_MOCK_PROVIDERS", "false")
    monkeypatch.setenv("GATEWAY_VENDOR_PORTS", "none")
    monkeypatch.setenv("DATABASE_URL", "postgresql://arohha_app:pw@127.0.0.1:1/db")
    monkeypatch.setenv("REDIS_CLUSTER_URL", "redis://127.0.0.1:6379")
    monkeypatch.setenv("CUSTOMER_SESSION_SECRET", "cust_prod_" + "x" * 32)

    app = create_app(probes=())
    tok = issue_customer_token(
        secret="cust_prod_" + "x" * 32,
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        ttl_seconds=300,
    )
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        assert client.post("/v1/webhooks/razorpay").status_code == 503
        assert client.get("/v1/webhooks/whatsapp").status_code == 503
        topup = client.post(
            "/customer/v1/billing/topup-order",
            headers={"Authorization": f"Bearer {tok}"},
            json={"amount_paise": 50000},
        )
        assert topup.status_code == 503


def test_v1_auth_fact_builder_leads_and_admin_controls() -> None:
    pw_hash = hash_password("StrongPass123!")
    assert verify_password("StrongPass123!", pw_hash) is True
    assert verify_password("WrongPass!", pw_hash) is False

    bundle = build_manual_fact_graph(
        {
            "brand_name": "Care Dental",
            "legal_name": "Care Dental Pvt Ltd",
            "persona_name": "Kavya",
            "primary_language": "te-IN",
            "business_phone": "9876543210",
            "address": {
                "line1": "Road No 12, Banjara Hills",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500034",
            },
            "items": [
                {"name": "Consultation", "price_inr": 500, "duration_mins": 30, "synonyms": ["checkup"]},
                {"name": "Dental Scaling", "price_inr": 1200},
            ],
            "policies": [
                {"key": "parking_available", "value": True},
                {"key": "home_visit", "value": False},
            ],
            "about_lines": ["We offer specialist dental care in Hyderabad."],
        }
    )
    assert bundle.canonical_json["business_identity"]["spoken_brand_name"] == "Care Dental"
    assert bundle.entity_price_map["CONSULTATION"]["exact"] == 500
    assert bundle.policy_claim_map["parking_available"] is True
    assert "FACT.say_home_visit_te" in bundle.fact_map
    assert "ITEMS" in bundle.compiled_prompt_prefix

    draft = parse_html_to_fact_draft(
        source_url="https://smileclinic.in",
        html="<p>Root Canal - Rs 3,500</p><p>Open Mon-Sat 9:00 AM to 8:00 PM</p>",
        business_name="Smile Clinic",
        rendered_with="test",
    )
    web_bundle = build_website_fact_graph(
        draft,
        legal_name="Smile Clinic LLP",
        brand_name="Smile Clinic",
        industry_vertical="CLINICS_HOSPITALS",
    )
    assert "business_identity" in web_bundle.canonical_json
    assert any(v["exact"] == 3500 for v in web_bundle.entity_price_map.values())

    tid = uuid.uuid4()
    uid = uuid.uuid4()
    admin_tok = "admin_" + "a" * 32

    class _FakeCustomerStore:
        async def register_business(self, **kwargs: Any) -> dict[str, Any]:
            assert "default_starter_credits_paise" in kwargs
            return {
                "tenant_id": str(tid),
                "user_id": str(uid),
                "role": "TENANT_OWNER",
                "slug": "care-dental",
                "brand_name": kwargs["business_name"],
                "email": kwargs["email"],
                "full_name": kwargs["owner_name"],
                "plan_slug": "pilot-payg",
                "starter_credits_paise": kwargs["default_starter_credits_paise"],
                "api_key": "arohha_live_new",
            }

        async def find_user_by_google_sub(self, google_sub: str) -> dict[str, Any] | None:
            if google_sub == "sub-existing":
                return {
                    "tenant_id": str(tid),
                    "user_id": str(uid),
                    "role": "TENANT_OWNER",
                    "slug": "care-dental",
                    "brand_name": "Care Dental",
                    "email": "srikar@caredental.in",
                    "full_name": "Srikar",
                }
            return None

        async def email_exists(self, email: str) -> bool:
            return email.strip().lower() == "existing@caredental.in"

        async def login_user(self, *, email: str, password: str) -> dict[str, Any]:
            return {
                "tenant_id": str(tid),
                "user_id": str(uid),
                "role": "TENANT_OWNER",
                "slug": "care-dental",
                "brand_name": "Care Dental",
                "email": email,
                "full_name": "Srikar",
            }

        async def get_session_profile(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> dict[str, Any]:
            return {
                "tenant_id": str(tenant_id),
                "slug": "care-dental",
                "spoken_brand_name": "Care Dental",
                "active_fact_version": 1,
                "wallet_balance_paise": 7500,
                "kyc_status": "VERIFIED",
                "forwarding_verified": True,
                "a2p_declaration_ref": "FOUNDER-PILOT-TEST",
                "kyc_submitted": True,
                "plan": {
                    "slug": "pilot-payg",
                    "billing_mode": "PREPAID_WALLET",
                    "voice_profile": {"pace": 1.05},
                },
            }

        async def quick_setup_employee(
            self, tenant_id: uuid.UUID, payload: Mapping[str, Any]
        ) -> dict[str, Any]:
            return {
                "agent": {
                    "agent_id": str(uuid.uuid4()),
                    "name": payload["role_title"],
                    "persona_name": payload["employee_name"],
                    "primary_language": payload["primary_language"],
                },
                "fact_graph": {"fact_graph_id": str(uuid.uuid4()), "version_number": 1, "status": "ACTIVE"},
            }

        async def submit_kyc_request(
            self,
            tenant_id: uuid.UUID,
            user_id: uuid.UUID,
            *,
            entity_type: str,
            legal_business_name: str,
            tax_id: str,
            dlt_entity_id: str | None = None,
        ) -> dict[str, Any]:
            return {
                "submitted": True,
                "legal_business_name": legal_business_name,
                "dlt_entity_id": dlt_entity_id,
            }

        async def create_manual_fact_graph(
            self, tenant_id: uuid.UUID, payload: Mapping[str, Any], *, activate: bool = True
        ) -> dict[str, Any]:
            return {"fact_graph_id": str(uuid.uuid4()), "version_number": 1, "status": "ACTIVE"}

        async def list_leads(self, tenant_id: uuid.UUID, *, limit: int = 100) -> list[dict[str, Any]]:
            return [{"lead_id": str(uuid.uuid4()), "phone_e164": "+919876543210", "status": "PENDING"}]

        async def create_preset_agent(self, tenant_id: uuid.UUID, preset_key: str) -> dict[str, Any]:
            return {
                "agent_id": str(uuid.uuid4()),
                "name": "Outbound Sales Specialist",
                "role": preset_key.upper(),
                "vertical": "GENERAL",
                "persona_name": "Arjun",
                "primary_language": "en-IN",
                "is_active": True,
            }

        async def add_campaign_leads_bulk(
            self,
            tenant_id: uuid.UUID,
            campaign_id: uuid.UUID,
            leads_input: list[dict[str, Any]],
            **_: Any,
        ) -> dict[str, Any]:
            return {"campaign_id": str(campaign_id), "added": len(leads_input), "updated": 0, "invalid": []}

        async def list_campaign_leads(
            self, tenant_id: uuid.UUID, campaign_id: uuid.UUID, *, limit: int = 100
        ) -> list[dict[str, Any]]:
            return [{"lead_id": str(uuid.uuid4()), "phone_e164": "+919876543210", "status": "PENDING"}]

        async def update_campaign_status(
            self,
            tenant_id: uuid.UUID,
            campaign_id: uuid.UUID,
            status: str,
            calling_window: str | None = None,
            **_: Any,
        ) -> dict[str, Any]:
            return {
                "campaign_id": str(campaign_id),
                "status": status,
                "calling_window": calling_window or "TRAI_09_21_IST",
            }

        async def delete_agent(self, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any] | None:
            return {"agent_id": str(agent_id), "deleted": True, "mode": "hard"}

        async def get_agent(self, tenant_id: uuid.UUID, agent_id: uuid.UUID) -> dict[str, Any] | None:
            return {"agent_id": str(agent_id), "name": "Test Agent", "primary_language": "te-IN"}

        async def get_telephony_overview(self, tenant_id: uuid.UUID) -> dict[str, Any]:
            return {
                "assigned_numbers": [],
                "available_pool": [{"number_id": str(uuid.uuid4()), "e164_number": "+914048501101"}],
                "forwarding": {"shared_ingress_did": "+914047362900"},
                "byoc_trunks": [],
            }

        async def claim_pool_number(
            self, tenant_id: uuid.UUID, number_id: uuid.UUID, *, agent_id: uuid.UUID | None = None
        ) -> dict[str, Any]:
            return {
                "number_id": str(number_id),
                "e164_number": "+914048501101",
                "assigned_agent_id": str(agent_id) if agent_id else None,
                "status": "ACTIVE",
            }

        async def update_number_agent(
            self, tenant_id: uuid.UUID, number_id: uuid.UUID, *, agent_id: uuid.UUID | None
        ) -> dict[str, Any] | None:
            return {
                "number_id": str(number_id),
                "assigned_agent_id": str(agent_id) if agent_id else None,
                "status": "ACTIVE",
            }

        async def release_number(self, tenant_id: uuid.UUID, number_id: uuid.UUID) -> bool:
            return True

        async def update_forwarding_config(
            self,
            tenant_id: uuid.UUID,
            *,
            carrier_operator: str,
            forwarding_setup_method: str,
            agent_id: uuid.UUID | None = None,
        ) -> dict[str, Any]:
            return {
                "carrier_operator": carrier_operator,
                "forwarding_setup_method": forwarding_setup_method,
                "forwarding_agent_id": str(agent_id) if agent_id else None,
            }

        async def register_byoc_number(
            self,
            tenant_id: uuid.UUID,
            *,
            e164_number: str,
            provider: str,
            telecom_circle: str,
            sip_address: str,
            auth_username: str | None = None,
            direction: str = "BOTH",
            agent_id: uuid.UUID | None = None,
        ) -> dict[str, Any]:
            return {
                "number": {"e164_number": e164_number, "provider": "BYOT"},
                "trunk": {"provider": provider, "sip_address": sip_address},
            }

        async def aclose(self) -> None:
            return None

    class _FakeAdminStore:
        async def credit_tenant_wallet(
            self, tenant_id: uuid.UUID, amount_paise: int, **_: Any
        ) -> dict[str, Any]:
            return {
                "tenant_id": str(tenant_id),
                "credited_paise": amount_paise,
                "wallet_balance_paise": amount_paise,
            }

        async def update_tenant_compliance(
            self,
            tenant_id: uuid.UUID,
            *,
            kyc_status: str,
            a2p_declaration_ref: str | None = None,
            update_a2p_declaration: bool = True,
            dlt_entity_id: str | None = None,
            account_status: str | None = None,
        ) -> dict[str, Any]:
            del update_a2p_declaration
            return {
                "tenant_id": str(tenant_id),
                "kyc_status": kyc_status,
                "a2p_declaration_ref": a2p_declaration_ref,
                "dlt_entity_id": dlt_entity_id,
                "account_status": account_status or "ACTIVE",
            }

        async def aclose(self) -> None:
            return None

    class _FakeFinOpsStore:
        async def upsert_billing_plan(self, body: dict[str, Any]) -> dict[str, Any]:
            return {"plan_id": str(uuid.uuid4()), **body}

        async def aclose(self) -> None:
            return None

    class _FakeLeadStore:
        async def create_key(self, tenant_id: uuid.UUID, name: str) -> dict[str, str]:
            return {
                "key_id": str(uuid.uuid4()),
                "name": name,
                "key": "arohha_live_1",
                "key_prefix": "arohha_live_",
            }

        async def add_lead(self, tenant_id: uuid.UUID, body: dict[str, Any]) -> dict[str, Any]:
            return {"lead_id": str(uuid.uuid4()), "status": "PENDING", "created": True}

        async def aclose(self) -> None:
            return None

    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        admin_api_token=SecretStr(admin_tok),
        customer_session_secret=SecretStr("cust_secret_" + "y" * 32),
        signup_starter_credits_paise=7500,
    )
    app = create_app(settings=settings, probes=())
    app.state.customer_store = _FakeCustomerStore()
    app.state.admin_store = _FakeAdminStore()
    app.state.finops_store = _FakeFinOpsStore()
    app.state.lead_store = _FakeLeadStore()

    with TestClient(app) as client:
        reg = client.post(
            "/customer/v1/auth/register",
            json={
                "business_name": "Care Dental",
                "owner_name": "Srikar",
                "email": "srikar@caredental.in",
                "password": "StrongPass123!",
                "owner_mobile_e164": "+919876543210",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["starter_credits_paise"] == 7500
        tok = reg.json()["access_token"]

        auth_sec = settings.customer_session_secret.get_secret_value()  # type: ignore[union-attr]
        g_reg = client.post(
            "/customer/v1/auth/google/register",
            headers={"X-Customer-Auth-Secret": auth_sec},
            json={
                "business_name": "Google Dental",
                "owner_name": "Srikar",
                "email": "g@caredental.in",
                "sub": "google-sub-7500",
                "owner_mobile_e164": "+919876543211",
            },
        )
        assert g_reg.status_code == 201
        assert g_reg.json()["starter_credits_paise"] == 7500

        g_conflict = client.post(
            "/customer/v1/auth/google",
            headers={"X-Customer-Auth-Secret": auth_sec},
            json={"email": "existing@caredental.in", "sub": "unlinked-sub"},
        )
        assert g_conflict.status_code == 200
        assert g_conflict.json()["registered"] is False
        assert g_conflict.json()["email_conflict"] is True

        qsetup = client.post(
            "/customer/v1/onboarding/quick-setup",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "job_mode": "INSTANT",
                "employee_name": "Kavya",
                "role_title": "Course Advisor",
                "primary_language": "te-IN",
                "gender": "female",
                "prompt_summary": "Call new leads within 30s.",
            },
        )
        assert qsetup.status_code == 201
        assert qsetup.json()["agent"]["persona_name"] == "Kavya"

        kyc_res = client.post(
            "/customer/v1/compliance/kyc",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "entity_type": "BUSINESS",
                "legal_business_name": "Care Dental Pvt Ltd",
                "tax_id": "ABCDE1234F",
                "acceptable_use_accepted": True,
            },
        )
        assert kyc_res.status_code == 200
        assert kyc_res.json()["submitted"] is True

        me = client.get("/customer/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me.status_code == 200
        assert me.json()["plan"]["voice_profile"]["pace"] == 1.05

        fg = client.post(
            "/customer/v1/fact-graphs/manual",
            headers={"Authorization": f"Bearer {tok}"},
            json={"items": [{"name": "Consultation", "price_inr": 500}]},
        )
        assert fg.status_code == 201
        assert fg.json()["status"] == "ACTIVE"

        lead = client.post(
            "/customer/v1/leads",
            headers={"Authorization": f"Bearer {tok}"},
            json={"phone": "+919876543210", "name": "Ravi"},
        )
        assert lead.status_code == 202
        assert client.get("/customer/v1/leads", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

        cred = client.post(
            f"/admin/v1/tenants/{tid}/credit",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"amount_paise": 50000},
        )
        assert cred.status_code == 200
        assert cred.json()["wallet_balance_paise"] == 50000

        comp = client.patch(
            f"/admin/v1/tenants/{tid}/compliance",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"kyc_status": "VERIFIED", "a2p_declaration_ref": "FOUNDER-PILOT-TEST"},
        )
        assert comp.status_code == 200
        assert comp.json()["kyc_status"] == "VERIFIED"

        plan = client.post(
            "/admin/v1/finops/plans",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "slug": "pilot-payg",
                "display_name": "Pilot Pay-As-You-Go",
                "billing_mode": "PREPAID_WALLET",
                "rate_per_minute_paise": 600,
                "voice_profile": {"pace": 1.1, "emotion": "ENERGETIC_SALES"},
            },
        )
        assert plan.status_code == 201
        assert plan.json()["voice_profile"]["pace"] == 1.1

        preset = client.post(
            "/customer/v1/agents/preset",
            headers={"Authorization": f"Bearer {tok}"},
            json={"preset": "OUTBOUND_SALES"},
        )
        assert preset.status_code == 201
        assert preset.json()["role"] == "OUTBOUND_SALES"

        cid = str(uuid.uuid4())
        bulk = client.post(
            f"/customer/v1/campaigns/{cid}/leads/bulk",
            headers={"Authorization": f"Bearer {tok}"},
            json={"leads": [{"phone": "+919876543210", "name": "Ravi"}]},
        )
        assert bulk.status_code == 200
        assert bulk.json()["added"] == 1

        c_status = client.patch(
            f"/customer/v1/campaigns/{cid}/status",
            headers={"Authorization": f"Bearer {tok}"},
            json={"status": "RUNNING", "calling_window": "ANYTIME_24X7"},
        )
        assert c_status.status_code == 200
        assert c_status.json()["status"] == "RUNNING"
        assert c_status.json()["calling_window"] == "ANYTIME_24X7"

        import routes.customer as customer_routes

        def _fake_speak(worker_url: str, payload: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
            assert payload["language"] == "en-IN"
            assert payload["speaker"] == "dev_en_conversational"
            return b"RIFF0000WAVE", {"x-audio-seconds": "1.20"}

        monkeypatch_orig = customer_routes._fetch_worker_speak
        customer_routes._fetch_worker_speak = _fake_speak
        try:
            voices_res = client.get("/customer/v1/voices", headers={"Authorization": f"Bearer {tok}"})
            assert voices_res.status_code == 200
            cards = {card["key"]: card for card in voices_res.json()["voices"]}
            # The plan's list, by name and language, with no engine to choose.
            assert "engines" not in voices_res.json()
            assert cards["sarvam:dev_en_conversational"]["languages"] == ["en-IN"]

            prev = client.post(
                "/customer/v1/voice/preview",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "text": "Hello customer",
                    "language": "en-IN",
                    "voice_key": "sarvam:dev_en_conversational",
                },
            )
            assert prev.status_code == 200
            assert prev.headers["content-type"].startswith("audio/wav")
            assert prev.content == b"RIFF0000WAVE"

            del_res = client.delete(
                f"/customer/v1/agents/{uuid.uuid4()}",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert del_res.status_code == 200
            assert del_res.json()["deleted"] is True

            nums = client.get("/customer/v1/numbers", headers={"Authorization": f"Bearer {tok}"})
            assert nums.status_code == 200
            assert "available_pool" in nums.json()

            pool_id = uuid.uuid4()
            aid = uuid.uuid4()
            claimed = client.post(
                "/customer/v1/numbers/claim",
                headers={"Authorization": f"Bearer {tok}"},
                json={"number_id": str(pool_id), "agent_id": str(aid)},
            )
            assert claimed.status_code == 201
            assert claimed.json()["assigned_agent_id"] == str(aid)

            rebound = client.patch(
                f"/customer/v1/numbers/{pool_id}",
                headers={"Authorization": f"Bearer {tok}"},
                json={"agent_id": None},
            )
            assert rebound.status_code == 200
            assert rebound.json()["assigned_agent_id"] is None

            released = client.post(
                f"/customer/v1/numbers/{pool_id}/release",
                headers={"Authorization": f"Bearer {tok}"},
            )
            assert released.status_code == 200
            assert released.json()["released"] is True

            fwd = client.post(
                "/customer/v1/numbers/forwarding",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "carrier_operator": "JIO",
                    "forwarding_setup_method": "NATIVE_OS_SETTINGS",
                    "agent_id": str(aid),
                },
            )
            assert fwd.status_code == 200
            assert fwd.json()["forwarding_agent_id"] == str(aid)

            byoc = client.post(
                "/customer/v1/numbers/byoc",
                headers={"Authorization": f"Bearer {tok}"},
                json={
                    "e164_number": "+914041234567",
                    "provider": "EXOTEL_VSIP",
                    "telecom_circle": "Telangana",
                    "sip_address": "sip.exotel.com",
                    "agent_id": str(aid),
                },
            )
            assert byoc.status_code == 201

            orig_post_worker = customer_routes._post_worker_json

            def _fake_post_worker(
                worker_url: str, path: str, payload: dict[str, Any]
            ) -> tuple[int, dict[str, Any]]:
                if path == "/call/start":
                    assert payload["meter_billing"] is False
                    return 200, {"room": "playground-1", "token": "jwt", "livekit_url": "ws://127.0.0.1:7880"}
                if path == "/call/owner":
                    assert payload["meter_billing"] is True
                    return 200, {"status": "answered", "room": "out-owner-1", "to_last4": "3210"}
                assert path == "/lab/ask"
                assert payload["enforce_agent_language"] is True
                return 200, {
                    "model": "gemini-3.5-flash",
                    "spoken": [{"kind": "say", "text": "నమస్కారం"}],
                    "escalated": False,
                }

            customer_routes._post_worker_json = _fake_post_worker
            try:
                pg_call = client.post(
                    "/customer/v1/playground/call",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"agent_id": str(aid)},
                )
                assert pg_call.status_code == 200
                assert pg_call.json()["room"] == "playground-1"

                pg_owner = client.post(
                    "/customer/v1/playground/call-owner",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"agent_id": str(aid)},
                )
                assert pg_owner.status_code == 200
                assert pg_owner.json()["to_last4"] == "3210"

                pg_ask = client.post(
                    "/customer/v1/playground/ask",
                    headers={"Authorization": f"Bearer {tok}"},
                    json={"text": "ఫీజు ఎంత?", "language": "te-IN", "agent_id": str(aid)},
                )
                assert pg_ask.status_code == 200
                assert pg_ask.json()["spoken"][0]["text"] == "నమస్కారం"
            finally:
                customer_routes._post_worker_json = orig_post_worker
        finally:
            customer_routes._fetch_worker_speak = monkeypatch_orig


def test_customer_call_detail_decodes_jsonb_and_streams_recording(tmp_path: Any) -> None:
    from customer_store import _row_to_dict

    cid = uuid.uuid4()
    tid = uuid.uuid4()
    wav_dir = tmp_path / str(tid)
    wav_dir.mkdir(parents=True, exist_ok=True)
    wav_path = wav_dir / f"{cid}.wav"
    wav_path.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00")
    wav_uri = str(wav_path.as_uri())

    raw_row: Any = {
        "call_id": cid,
        "tenant_id": tid,
        "transcript_redacted": json.dumps([{"speaker": "caller", "turn": 1, "text": "Hello", "at_ms": 1200}]),
        "structured_extraction": json.dumps({"interest": "voice automation"}),
        "detected_languages": ["en-IN"],
        "recording_s3_uri": wav_uri,
    }

    class _RecordStub(dict[str, Any]):
        pass

    decoded = _row_to_dict(_RecordStub(raw_row))  # type: ignore[arg-type]
    assert isinstance(decoded["transcript_redacted"], list)
    assert decoded["transcript_redacted"][0]["text"] == "Hello"
    assert decoded["structured_extraction"]["interest"] == "voice automation"

    settings = Settings(
        app_env="development",
        allow_mock_providers=True,
        database_url=SecretStr("postgresql://arohha_app:pw@127.0.0.1:1/db"),
        redis_cluster_url=SecretStr("redis://127.0.0.1:6379"),
        customer_session_secret=SecretStr("cust-secret-at-least-32-chars-long-00"),
        recordings_dir=str(tmp_path),
    )

    class _FakeCallStore:
        async def aclose(self) -> None:
            return None

        async def get_call_detail(self, tenant_id: uuid.UUID, call_id: uuid.UUID) -> dict[str, Any] | None:
            if tenant_id == tid and call_id == cid:
                return {
                    **decoded,
                    "call_id": str(cid),
                    "tenant_id": str(tid),
                    "call_status": "COMPLETED_RESOLVED",
                    "direction": "INBOUND",
                    "duration_seconds": 18,
                    "charged_amount_paise": 300,
                    "zero_guess_intercepts": 0,
                    "barge_in_count": 0,
                    "p50_turn_latency_ms": 1100,
                    "p95_turn_latency_ms": 1400,
                    "started_at": "2026-12-02T10:00:00+00:00",
                    "ended_at": "2026-12-02T10:00:18+00:00",
                }
            return None

        async def get_call_recording_uri(self, tenant_id: uuid.UUID, call_id: uuid.UUID) -> str | None:
            if tenant_id == tid and call_id == cid:
                return wav_uri
            return None

    app = create_app(settings=settings, probes=())
    app.state.customer_store = _FakeCallStore()
    tok = issue_customer_token(
        user_id=uuid.uuid4(),
        tenant_id=tid,
        role="TENANT_OWNER",
        secret="cust-secret-at-least-32-chars-long-00",
    )
    other_tok = issue_customer_token(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        role="TENANT_OWNER",
        secret="cust-secret-at-least-32-chars-long-00",
    )
    with TestClient(app) as client:
        res = client.get(f"/customer/v1/calls/{cid}", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 200
        body = res.json()
        assert body["has_recording"] is True
        assert body["recording_s3_uri"] == "available"
        assert isinstance(body["transcript_redacted"], list)

        rec = client.get(f"/customer/v1/calls/{cid}/recording", headers={"Authorization": f"Bearer {tok}"})
        assert rec.status_code == 200
        assert rec.headers["content-type"].startswith("audio/wav")
        assert rec.content.startswith(b"RIFF")

        forbidden = client.get(
            f"/customer/v1/calls/{cid}/recording",
            headers={"Authorization": f"Bearer {other_tok}"},
        )
        assert forbidden.status_code == 404
