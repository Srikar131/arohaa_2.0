"""Inbound CRM webhooks (<30s Speed-to-Lead), Razorpay payment webhooks, and Meta WhatsApp webhooks."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from typing import Annotated, Any, cast

import asyncpg
from auth import extract_bearer_token
from crm_connectors import CrmPayloadError, CrmSignatureError
from escalation_service import EscalationReplyRequest
from fastapi import APIRouter, HTTPException, Query, Request, Response
from lead_store import LEADS_SCOPE

from arohha_contracts.generated.whatsapp_cards_v1 import OwnerReply
from arohha_contracts.providers import WhatsappStatus, WhatsappStatusUpdate


def _import_billing_journal() -> tuple[Any, Any]:
    db_pkg = Path(__file__).resolve().parents[3] / "packages" / "database"
    if db_pkg.is_dir() and str(db_pkg) not in sys.path:
        sys.path.insert(0, str(db_pkg))
    from billing.journal import ledger_balance_paise, post_wallet_topup

    return ledger_balance_paise, post_wallet_topup


router = APIRouter(prefix="/v1", tags=["webhooks"])

_META_STATUS_MAP: dict[str, WhatsappStatus] = {
    "sent": "SENT",
    "delivered": "DELIVERED",
    "read": "READ",
    "failed": "FAILED",
}


async def _find_tenant_for_owner_phone(
    platform_url: str | None, phone_e164: str
) -> tuple[uuid.UUID, uuid.UUID] | None:
    if not platform_url:
        return None
    normalized = phone_e164 if phone_e164.startswith("+") else f"+{phone_e164}"
    conn = await asyncpg.connect(platform_url)
    try:
        row = await conn.fetchrow(
            "SELECT e.tenant_id, e.escalation_id "
            "FROM needs_you_escalations e "
            "JOIN tenants t ON t.tenant_id = e.tenant_id "
            "WHERE t.owner_mobile_e164 = $1 AND e.status = 'PENDING' "
            "ORDER BY e.created_at DESC LIMIT 1",
            normalized,
        )
        if row is None:
            return None
        return row["tenant_id"], row["escalation_id"]
    finally:
        await conn.close()


async def _find_tenant_by_wamid(platform_url: str | None, wamid: str) -> uuid.UUID | None:
    if not platform_url:
        return None
    conn = await asyncpg.connect(platform_url)
    try:
        row = await conn.fetchrow(
            "SELECT tenant_id FROM whatsapp_messages WHERE provider_message_id = $1 LIMIT 1",
            wamid,
        )
        return row["tenant_id"] if row is not None else None
    finally:
        await conn.close()


@router.post("/crm/{provider}/webhook", status_code=202)
async def crm_webhook(
    provider: str,
    request: Request,
    tenant_id: Annotated[uuid.UUID | None, Query()] = None,
) -> dict[str, Any]:
    crm_service = getattr(request.app.state, "crm_service", None)
    if crm_service is None:
        raise HTTPException(status_code=503, detail="CRM webhook service not initialized")

    auth_token = extract_bearer_token(request.headers.get("authorization"))
    authenticated = False
    resolved_tenant = tenant_id
    if resolved_tenant is None:
        raw_hdr = request.headers.get("x-arohha-tenant-id")
        if raw_hdr:
            try:
                resolved_tenant = uuid.UUID(raw_hdr.strip())
            except ValueError as err:
                raise HTTPException(status_code=400, detail="invalid X-Arohha-Tenant-Id") from err

    if auth_token is not None:
        owner = await request.app.state.lead_store.key_owner(auth_token)
        if owner is not None:
            if LEADS_SCOPE not in getattr(owner, "scopes", ()):
                raise HTTPException(status_code=403, detail="this API key may not send leads")
            owner_tenant: uuid.UUID = getattr(owner, "tenant_id", owner)
            authenticated = True
            if resolved_tenant is None:
                resolved_tenant = owner_tenant
            elif resolved_tenant != owner_tenant:
                raise HTTPException(status_code=403, detail="API key does not match tenant_id")

    if resolved_tenant is None:
        raise HTTPException(status_code=400, detail="tenant_id query parameter or API key is required")

    raw_body = await request.body()
    try:
        res = await crm_service.ingest_webhook(
            tenant_id=resolved_tenant,
            provider=provider,
            raw_body=raw_body,
            headers=dict(request.headers),
            lead_store=request.app.state.lead_store,
            authenticated_via_api_key=authenticated,
        )
        return cast(dict[str, Any], res)
    except CrmSignatureError as err:
        raise HTTPException(status_code=401, detail=str(err)) from err
    except CrmPayloadError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


def _require_payments(request: Request) -> Any:
    providers = getattr(request.app.state, "providers", None)
    if providers is None:
        raise HTTPException(status_code=503, detail="payments provider unavailable")
    try:
        return providers.payments
    except LookupError as err:
        raise HTTPException(
            status_code=503,
            detail=(
                "payments port not enabled; configure PROVIDER_PAYMENTS and remove GATEWAY_VENDOR_PORTS=none"
            ),
        ) from err


def _require_whatsapp(request: Request) -> Any:
    providers = getattr(request.app.state, "providers", None)
    if providers is None:
        raise HTTPException(status_code=503, detail="whatsapp provider unavailable")
    try:
        return providers.whatsapp
    except LookupError as err:
        raise HTTPException(
            status_code=503,
            detail=(
                "whatsapp port not enabled; configure PROVIDER_WHATSAPP and remove GATEWAY_VENDOR_PORTS=none"
            ),
        ) from err


@router.post("/webhooks/razorpay", status_code=200)
async def razorpay_webhook(request: Request) -> dict[str, Any]:
    payments = _require_payments(request)
    raw_body = await request.body()
    sig = request.headers.get("x-razorpay-signature")
    if not payments.verify_webhook_signature(raw_body, sig):
        raise HTTPException(status_code=401, detail="invalid Razorpay webhook signature")

    event_id = request.headers.get("x-razorpay-event-id")
    try:
        event = payments.parse_webhook(raw_body, event_id)
    except Exception as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    if event.event not in {"payment.captured", "order.paid"}:
        return {"received": True, "ignored": True, "event": event.event}

    payment_entity = (
        event.payload.get("payment", {}).get("entity", {})
        if isinstance(event.payload.get("payment"), dict)
        else {}
    )
    order_entity = (
        event.payload.get("order", {}).get("entity", {})
        if isinstance(event.payload.get("order"), dict)
        else {}
    )
    notes = payment_entity.get("notes") or order_entity.get("notes") or {}
    tenant_raw = notes.get("tenant_id") if isinstance(notes, dict) else None
    amount_paise = (
        payment_entity.get("amount") or order_entity.get("amount_paid") or order_entity.get("amount")
    )
    if not tenant_raw or type(amount_paise) is not int or amount_paise <= 0:
        raise HTTPException(status_code=422, detail="Razorpay event missing tenant_id or whole-paise amount")

    tenant_uuid = uuid.UUID(str(tenant_raw))
    payment_ref_raw = notes.get("payment_id") if isinstance(notes, dict) else None
    provider_payment_id = str(payment_entity.get("id") or event.event_id)
    payment_uuid = (
        uuid.UUID(str(payment_ref_raw))
        if payment_ref_raw
        else uuid.uuid5(uuid.NAMESPACE_URL, f"razorpay:{provider_payment_id}")
    )

    platform_url = (
        request.app.state.settings.platform_database_url.get_secret_value()
        if request.app.state.settings.platform_database_url is not None
        else None
    )
    if platform_url is None:
        return {"received": True, "credited": False, "reason": "no_platform_database_url"}

    ledger_balance_paise, post_wallet_topup = _import_billing_journal()
    provider_db_name = "MOCK_PROVIDER_NOT_FOR_PROD" if "mock" in payments.adapter_name else "RAZORPAY"
    conn = await asyncpg.connect(platform_url)
    try:
        wallet_event_id = await post_wallet_topup(
            conn,
            tenant_id=tenant_uuid,
            payment_id=payment_uuid,
            amount_paise=amount_paise,
            provider=provider_db_name,
            provider_payment_id=provider_payment_id,
        )
        balance_after = await ledger_balance_paise(conn, tenant_uuid)
    finally:
        await conn.close()

    return {
        "received": True,
        "credited": wallet_event_id is not None,
        "payment_id": str(payment_uuid),
        "wallet_event_id": str(wallet_event_id) if wallet_event_id else None,
        "balance_after_paise": balance_after,
    }


@router.get("/webhooks/whatsapp")
async def whatsapp_verify(
    request: Request,
    mode: str = Query(alias="hub.mode", default=""),
    verify_token: str = Query(alias="hub.verify_token", default=""),
    challenge: str = Query(alias="hub.challenge", default=""),
) -> Response:
    whatsapp = _require_whatsapp(request)
    accepted = whatsapp.verify_subscription_challenge(mode, verify_token, challenge)
    if accepted is None:
        raise HTTPException(status_code=403, detail="verification failed")
    return Response(content=accepted, media_type="text/plain")


@router.post("/webhooks/whatsapp", status_code=200)
async def whatsapp_webhook(request: Request) -> dict[str, Any]:
    whatsapp = _require_whatsapp(request)
    raw_body = await request.body()
    sig = request.headers.get("x-hub-signature-256")
    if not whatsapp.verify_webhook_signature(raw_body, sig):
        raise HTTPException(status_code=401, detail="invalid WhatsApp webhook signature")

    try:
        body = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as err:
        raise HTTPException(status_code=400, detail="malformed JSON") from err

    platform_url = (
        request.app.state.settings.platform_database_url.get_secret_value()
        if request.app.state.settings.platform_database_url is not None
        else None
    )
    escalation_svc = getattr(request.app.state, "escalation_service", None)
    statuses_applied = 0
    replies_recorded = 0

    for entry in body.get("entry") or ():
        for change in entry.get("changes") or ():
            value = change.get("value") or {}
            for st in value.get("statuses") or ():
                wamid = str(st.get("id") or "")
                mapped = _META_STATUS_MAP.get(str(st.get("status", "")).lower())
                if wamid and mapped:
                    tenant_uuid = await _find_tenant_by_wamid(platform_url, wamid)
                    if tenant_uuid is not None:
                        updated = await whatsapp.apply_status_update(
                            tenant_uuid, WhatsappStatusUpdate(provider_message_id=wamid, status=mapped)
                        )
                        if updated is not None:
                            statuses_applied += 1

            for msg in value.get("messages") or ():
                from_raw = str(msg.get("from") or "")
                from_e164 = from_raw if from_raw.startswith("+") else f"+{from_raw}"
                wamid = str(msg.get("id") or "")
                interactive = msg.get("interactive") or {}
                button_reply = interactive.get("button_reply") or {}
                reply_text = str(
                    button_reply.get("title")
                    or (msg.get("text") or {}).get("body")
                    or button_reply.get("id")
                    or ""
                ).strip()
                resolved = await _find_tenant_for_owner_phone(platform_url, from_e164)
                if resolved is not None and reply_text:
                    tenant_uuid, escalation_id = resolved
                    promote = bool(button_reply.get("id") == "reply_promote")
                    owner_reply = OwnerReply(
                        tenant_id=tenant_uuid,
                        escalation_id=escalation_id,
                        reply_text=reply_text,
                        save_to_fact_graph=promote,
                        source="WHATSAPP",
                    )
                    await whatsapp.record_owner_reply(
                        owner_reply, from_e164=from_e164, provider_message_id=wamid or None
                    )
                    if escalation_svc is not None:
                        await escalation_svc.reply_to_escalation(
                            escalation_id,
                            EscalationReplyRequest(
                                reply_text=reply_text,
                                save_to_fact_graph=promote,
                                schedule_callback=True,
                                via="WHATSAPP",
                            ),
                            tenant_id=tenant_uuid,
                        )
                    replies_recorded += 1

    return {
        "received": True,
        "statuses_applied": statuses_applied,
        "replies_recorded": replies_recorded,
    }
