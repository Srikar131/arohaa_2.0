"""The admin plane's read routes, used by the Control Room's server and nothing else.

Every route needs ``Authorization: Bearer <ADMIN_API_TOKEN>``. When the token or the platform
database is not configured the routes answer 404, as if they did not exist. People sign in to
the Control Room itself; this token only proves that the caller is its server.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from typing import Annotated, Any

from admin_store import CALL_STATUSES, ESCALATION_STATUSES, AdminStore, recording_file
from auth import issue_customer_token
from escalation_service import EscalationReplyRequest, EscalationService
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from lead_store import LeadRejectedError, LeadsNotEnabledError, LeadStore

router = APIRouter(prefix="/admin/v1", tags=["admin"])


def _store(request: Request) -> AdminStore:
    store: AdminStore | None = request.app.state.admin_store
    token = request.app.state.settings.admin_api_token
    if store is None or token is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    scheme, _, given = request.headers.get("authorization", "").partition(" ")
    expected = token.get_secret_value()
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate": "Bearer"})
    return store


Store = Annotated[AdminStore, Depends(_store)]


@router.get("/overview")
async def overview(store: Store, hours: Annotated[int, Query(ge=1, le=24 * 30)] = 24) -> dict[str, Any]:
    return await store.overview(hours)


def _fetch_worker_logs(
    worker_url: str, limit: int, *, token: str | None = None
) -> tuple[list[dict[str, Any]], bool]:
    base = worker_url.strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return ([], False)
    headers: dict[str, str] = {}
    if token:
        headers["X-Worker-Internal-Token"] = token
    req = urllib.request.Request(f"{base}/logs?limit={limit}", headers=headers, method="GET")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:  # noqa: S310
            payload = json.loads(resp.read().decode("utf-8"))
            if not isinstance(payload, dict):
                return ([], False)
            items = payload.get("logs")
            if not isinstance(items, list) or not all(isinstance(it, dict) for it in items):
                return ([], False)
            return ([dict(it) for it in items], True)
    except (urllib.error.URLError, OSError, ValueError):
        return ([], False)


@router.get("/logs")
async def system_logs(
    request: Request,
    store: Store,
    limit: Annotated[int, Query(ge=10, le=500)] = 200,
    source: Annotated[str | None, Query(max_length=40)] = None,
    level: Annotated[str | None, Query(max_length=20)] = None,
) -> dict[str, Any]:
    src = source.strip().lower() if source and source.strip() else "all"
    lvl = level.strip().upper() if level and level.strip() else "ALL"
    merged: list[dict[str, Any]] = []

    if src in {"all", "api-gateway"}:
        buf = getattr(request.app.state, "log_buffer", None)
        if buf is not None:
            merged.extend(buf.recent(limit))

    worker_reachable = True
    if src in {"all", "voice-worker"}:
        settings = request.app.state.settings
        worker_url = str(settings.voice_worker_url)
        token_secret = getattr(settings, "worker_logs_token", None) or getattr(
            settings, "admin_api_token", None
        )
        worker_token = token_secret.get_secret_value() if token_secret is not None else None
        worker_items, worker_reachable = await asyncio.to_thread(
            _fetch_worker_logs, worker_url, limit, token=worker_token
        )
        merged.extend(worker_items)

    if src in {"all", "audit"} and hasattr(store, "recent_audit_logs"):
        merged.extend(await store.recent_audit_logs(min(limit, 60)))

    if lvl == "WARN_ERROR":
        merged = [item for item in merged if item.get("level") in {"WARNING", "ERROR", "CRITICAL"}]
    elif lvl != "ALL":
        merged = [item for item in merged if item.get("level") == lvl]

    merged.sort(key=lambda item: str(item.get("ts") or ""), reverse=True)
    return {
        "logs": merged[:limit],
        "worker_reachable": worker_reachable,
    }


@router.get("/tenants")
async def tenants(store: Store) -> dict[str, Any]:
    return {"tenants": await store.tenants()}


@router.get("/tenants/{tenant_id}")
async def tenant_detail(store: Store, tenant_id: uuid.UUID) -> dict[str, Any]:
    detail = await store.tenant_detail(tenant_id)
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such business")
    return detail


@router.get("/tenants/{slug}/agents")
async def tenant_agents(store: Store, slug: str) -> dict[str, Any]:
    agents = await store.tenant_agents(slug)
    if agents is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such business")
    return {"agents": agents}


@router.patch("/tenants/{tenant_id}/agents/{agent_id}")
async def update_tenant_agent(
    store: Store,
    tenant_id: uuid.UUID,
    agent_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    updated = await store.update_tenant_agent(tenant_id, agent_id, body)
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such agent")
    return updated


@router.post("/tenants/{tenant_id}/agents", status_code=201)
async def create_tenant_agent(
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    try:
        return await store.create_tenant_agent(tenant_id, body)
    except LookupError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from None


def _parse_operation_id(request: Request, body: dict[str, Any] | None) -> uuid.UUID | None:
    raw = (body or {}).get("operation_id") or request.headers.get("x-idempotency-key")
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return uuid.UUID(text)
    except ValueError:
        return uuid.uuid5(uuid.NAMESPACE_URL, f"arohha-admin-op:{text}")


@router.post("/tenants/{tenant_id}/unlock-all")
async def sovereign_unlock_tenant(
    request: Request,
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any] | None, Body()] = None,
) -> dict[str, Any]:
    raw_credit = (body or {}).get("credit_paise", 50000)
    if not isinstance(raw_credit, int) or isinstance(raw_credit, bool) or raw_credit < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "credit_paise must be >= 0 integer")
    operation_id = _parse_operation_id(request, body)
    settings = request.app.state.settings
    try:
        return await store.sovereign_unlock_tenant(
            tenant_id,
            credit_paise=raw_credit,
            operation_id=operation_id,
            redis_cluster_url=settings.redis_cluster_url.get_secret_value(),
            redis_remap_host=settings.redis_cluster_remap_host,
        )
    except LookupError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from None


@router.post("/tenants/{tenant_id}/campaigns/launch", status_code=201)
async def launch_tenant_campaign(
    request: Request,
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    name = str(body.get("name") or "").strip()
    if len(name) < 2:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "campaign name is required")
    raw_agent_id = body.get("agent_id")
    agent_uuid: uuid.UUID | None = None
    if raw_agent_id:
        try:
            agent_uuid = uuid.UUID(str(raw_agent_id))
        except (ValueError, TypeError):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid agent_id") from None
    leads_raw = body.get("leads")
    if not isinstance(leads_raw, list) or not leads_raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "at least 1 lead is required")
    if any(not isinstance(item, dict) for item in leads_raw):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "each lead entry must be an object")
    raw_window = body.get("calling_window")
    if raw_window is not None and not isinstance(raw_window, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "calling_window must be a string or null")
    raw_start = body.get("start_immediately", True)
    if not isinstance(raw_start, bool):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start_immediately must be a boolean")
    lead_store: LeadStore | None = getattr(request.app.state, "lead_store", None)
    try:
        return await store.launch_tenant_campaign(
            tenant_id,
            name=name,
            agent_id=agent_uuid,
            calling_window=raw_window if raw_window is not None else "ANYTIME_24X7",
            call_category=str(body.get("call_category") or "SERVICE"),
            trai_route=str(body.get("trai_route") or "1600"),
            leads_input=leads_raw,
            start_immediately=raw_start,
            lead_store=lead_store,
        )
    except LookupError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from None
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from None


@router.patch("/tenants/{tenant_id}/campaigns/{campaign_id}")
async def update_tenant_campaign(
    request: Request,
    store: Store,
    tenant_id: uuid.UUID,
    campaign_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    raw_window = body.get("calling_window")
    if raw_window is not None and not isinstance(raw_window, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "calling_window must be a string or null")
    lead_store: LeadStore | None = getattr(request.app.state, "lead_store", None)
    try:
        updated = await store.set_tenant_campaign_status(
            tenant_id,
            campaign_id,
            status=str(body.get("status") or "RUNNING"),
            calling_window=raw_window,
            lead_store=lead_store,
        )
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from None
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "campaign not found")
    return updated


@router.post("/tenants/{tenant_id}/numbers/assign")
async def assign_tenant_number(
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    raw_id = body.get("number_id")
    try:
        num_id = uuid.UUID(str(raw_id))
    except (ValueError, TypeError):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "valid number_id is required") from None
    try:
        return await store.assign_tenant_number(tenant_id, num_id)
    except LookupError as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from None


@router.post("/tenants/{tenant_id}/numbers/{number_id}/release")
async def release_tenant_number(
    store: Store,
    tenant_id: uuid.UUID,
    number_id: uuid.UUID,
) -> dict[str, bool]:
    if not await store.release_tenant_number(tenant_id, number_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "number not found for this business")
    return {"released": True}


@router.post("/tenants/{tenant_id}/impersonate")
async def impersonate_tenant(
    request: Request,
    store: Store,
    tenant_id: uuid.UUID,
) -> dict[str, Any]:
    secret_val = request.app.state.settings.customer_session_secret
    if secret_val is None or not secret_val.get_secret_value():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "customer session auth is disabled")
    target = await store.tenant_impersonation_target(tenant_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no active business found")
    uid = uuid.UUID(str(target["user_id"])) if target.get("user_id") else tenant_id
    token = issue_customer_token(
        secret=secret_val.get_secret_value(),
        tenant_id=tenant_id,
        user_id=uid,
        role="TENANT_OWNER",
        ttl_seconds=7200,
    )
    return {
        "access_token": token,
        "tenant_id": str(tenant_id),
        "slug": str(target["slug"]),
    }


@router.post("/tenants/{tenant_id}/credit")
async def credit_tenant(
    request: Request,
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    raw_amount = body.get("amount_paise")
    if not isinstance(raw_amount, int) or isinstance(raw_amount, bool) or raw_amount <= 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "amount_paise must be a positive whole number"
        )
    operation_id = _parse_operation_id(request, body)
    settings = request.app.state.settings
    try:
        return await store.credit_tenant_wallet(
            tenant_id,
            raw_amount,
            operation_id=operation_id,
            redis_cluster_url=settings.redis_cluster_url.get_secret_value(),
            redis_remap_host=settings.redis_cluster_remap_host,
        )
    except LookupError as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from None
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from None


@router.patch("/tenants/{tenant_id}/compliance")
async def update_tenant_compliance(
    store: Store,
    tenant_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    kyc_status = str(body.get("kyc_status", "")).strip().upper()
    if kyc_status not in {"PENDING", "VERIFIED", "SUSPENDED"}:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "kyc_status must be PENDING, VERIFIED, or SUSPENDED"
        )
    declaration = body.get("a2p_declaration_ref")
    if declaration is not None and not isinstance(declaration, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "a2p_declaration_ref must be text")
    dlt_id = body.get("dlt_entity_id")
    if dlt_id is not None and not isinstance(dlt_id, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "dlt_entity_id must be text")
    account_status = body.get("account_status")
    if account_status is not None and not isinstance(account_status, str):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "account_status must be text")
    try:
        updated = await store.update_tenant_compliance(
            tenant_id,
            kyc_status=kyc_status,
            a2p_declaration_ref=declaration,
            update_a2p_declaration="a2p_declaration_ref" in body,
            dlt_entity_id=dlt_id,
            account_status=account_status,
        )
    except ValueError as err:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(err)) from None
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such business")
    return updated


@router.get("/calls")
async def calls(
    store: Store,
    tenant: Annotated[str | None, Query(max_length=80)] = None,
    call_status: Annotated[str | None, Query(alias="status")] = None,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    if call_status is not None and call_status not in CALL_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown call status")
    rows = await store.calls(tenant, call_status, before, limit)
    return {"calls": rows, "next_before": rows[-1]["started_at"] if len(rows) == limit else None}


@router.get("/calls/summary")
async def call_summary(store: Store) -> dict[str, Any]:
    return {"businesses": await store.call_business_summary()}


@router.get("/calls/{call_id}")
async def call(store: Store, call_id: uuid.UUID) -> dict[str, Any]:
    row = await store.call(call_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such call")
    return row


@router.get("/escalations")
async def escalations(
    store: Store,
    escalation_status: Annotated[str | None, Query(alias="status")] = "PENDING",
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    if escalation_status is not None and escalation_status not in ESCALATION_STATUSES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "unknown status")
    return {"escalations": await store.escalations(escalation_status, limit)}


@router.post("/escalations/{escalation_id}/close")
async def close_escalation(store: Store, escalation_id: uuid.UUID) -> dict[str, Any]:
    if not await store.close_escalation(escalation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such open question")
    return {"status": "CLOSED"}


@router.post("/escalations/{escalation_id}/reply")
async def reply_escalation(
    request: Request,
    store: Store,
    escalation_id: uuid.UUID,
    body: Annotated[dict[str, Any], Body()],
) -> dict[str, Any]:
    """Record the owner's reply to an open question and optionally promote/schedule callback."""
    del store  # Bearer auth + platform availability checked via dependency
    raw_reply = body.get("reply_text")
    if not isinstance(raw_reply, str) or not raw_reply.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "reply_text is required")
    service: EscalationService = request.app.state.escalation_service
    result = await service.reply_to_escalation(
        escalation_id,
        EscalationReplyRequest(
            reply_text=raw_reply.strip()[:1000],
            save_to_fact_graph=bool(body.get("save_to_fact_graph", False)),
            schedule_callback=bool(body.get("schedule_callback", False)),
        ),
    )
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such open question")
    return result


@router.get("/leads")
async def leads(
    store: Store,
    tenant: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    return {"leads": await store.leads(tenant, limit)}


async def _tenant(store: AdminStore, slug: object) -> uuid.UUID:
    tenant_id = await store.tenant_id(slug) if isinstance(slug, str) else None
    if tenant_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such business")
    return tenant_id


@router.post("/leads", status_code=status.HTTP_202_ACCEPTED)
async def add_lead(request: Request, store: Store, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
    """A lead the operator types in, queued exactly as one from the webhook would be."""
    tenant_id = await _tenant(store, body.get("tenant"))
    lead_store: LeadStore = request.app.state.lead_store
    try:
        return await lead_store.add_lead(tenant_id, body)
    except LeadRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except LeadsNotEnabledError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None


@router.post("/api-keys", status_code=status.HTTP_201_CREATED)
async def create_api_key(
    request: Request, store: Store, body: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    """A key a business's systems send leads with. The key is in this answer and nowhere else."""
    tenant_id = await _tenant(store, body.get("tenant"))
    lead_store: LeadStore = request.app.state.lead_store
    try:
        return await lead_store.create_key(tenant_id, str(body.get("name", "")))
    except LeadRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.get("/calls/{call_id}/recording")
async def recording(request: Request, store: Store, call_id: uuid.UUID) -> FileResponse:
    path = recording_file(await store.recording_uri(call_id), request.app.state.settings.recordings_dir)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "this call has no recording")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})
