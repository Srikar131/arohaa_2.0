"""Superadmin FinOps, COGS P&L, billing plan, SIP trunk, and DID fleet routes."""

from __future__ import annotations

import hmac
import uuid
from typing import Annotated, Any, cast

from auth import extract_bearer_token
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/admin/v1", tags=["finops"])


def _require_finops_store(request: Request) -> Any:
    token = request.app.state.settings.admin_api_token
    store = getattr(request.app.state, "finops_store", None)
    if token is None or store is None:
        raise HTTPException(status_code=503, detail="finops plane not configured")
    presented = extract_bearer_token(request.headers.get("authorization"))
    if presented is None or not hmac.compare_digest(presented, token.get_secret_value()):
        raise HTTPException(status_code=401, detail="invalid admin token")
    return store


FinOpsDep = Annotated[Any, Depends(_require_finops_store)]


class RateCardCreateBody(BaseModel):
    rate_card_version: str = Field(min_length=3, max_length=40)
    activate: bool = True
    telco_rates_subpaise: dict[str, int]
    asr_rates_subpaise_per_sec: dict[str, int]
    llm_rates_subpaise_per_1m: dict[str, dict[str, int]]
    tts_rates_subpaise_per_char: dict[str, int]
    infra_worker_subpaise_per_sec: int = Field(ge=0, strict=True)
    livekit_subpaise_per_min: int = Field(default=0, ge=0, strict=True)
    whatsapp_rates_subpaise: dict[str, int]
    storage_subpaise_per_mb_month: int = Field(default=0, ge=0, strict=True)
    notes: str | None = None


class PlanUpsertBody(BaseModel):
    slug: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=120)
    billing_mode: str = Field(pattern="^(PREPAID_WALLET|POSTPAID_ENTERPRISE)$")
    monthly_base_fee_paise: int = Field(default=0, ge=0, strict=True)
    rate_per_minute_paise: int = Field(gt=0, strict=True)
    included_minutes: int = Field(default=0, ge=0, strict=True)
    max_concurrent_calls: int = Field(default=5, gt=0, strict=True)
    max_agents: int = Field(default=3, gt=0, strict=True)
    features: dict[str, Any] = Field(default_factory=dict)
    voice_profile: dict[str, Any] | None = None
    is_active: bool = True


class AssignPlanBody(BaseModel):
    plan_slug: str = Field(min_length=2, max_length=64)


class TrunkUpsertBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    provider: str = Field(pattern="^(PLIVO|EXOTEL_VSIP|VOBIZ|TATA_TELE|AIRTEL_IQ|BYOT)$")
    direction: str = Field(default="BOTH", pattern="^(INBOUND|OUTBOUND|BOTH)$")
    sip_address: str = Field(min_length=4, max_length=255)
    livekit_trunk_id: str | None = None
    auth_username: str | None = None
    max_concurrent_channels: int = Field(default=60, gt=0, strict=True)
    max_cps: int = Field(default=10, gt=0, strict=True)
    cost_per_minute_subpaise: int = Field(default=420000, ge=0, strict=True)
    priority: int = Field(default=100, strict=True)
    tenant_id: str | None = None
    is_active: bool = True
    health_status: str = Field(default="HEALTHY", pattern="^(HEALTHY|DEGRADED|DISABLED)$")


class DidNumberUpsertBody(BaseModel):
    e164_number: str = Field(min_length=8, max_length=20)
    number_type: str
    telecom_circle: str
    provider: str
    sip_trunk_uri: str
    max_concurrent_channels: int = Field(default=60, gt=0, strict=True)
    monthly_rental_cost_paise: int = Field(default=0, ge=0, strict=True)
    assigned_tenant_id: str | None = None
    status: str = Field(default="ACTIVE", pattern="^(ACTIVE|QUARANTINED|RETIRED)$")
    a2p_declaration_ref: str | None = None


@router.get("/finops/pnl")
async def finops_pnl(
    store: FinOpsDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> dict[str, Any]:
    return cast(dict[str, Any], await store.get_pnl_summary(days=days))


@router.get("/finops/calls")
async def finops_calls(
    store: FinOpsDep,
    tenant_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"calls": await store.list_call_cogs(tenant_id=tenant_id, limit=limit)}


@router.get("/finops/alerts")
async def finops_alerts(
    store: FinOpsDep,
    threshold_pct: Annotated[float, Query(ge=-100.0, le=99.0)] = 20.0,
) -> dict[str, Any]:
    return {"alerts": await store.list_margin_alerts(threshold_pct=threshold_pct)}


@router.get("/finops/rate-cards")
async def finops_list_rate_cards(store: FinOpsDep) -> dict[str, Any]:
    return {"rate_cards": await store.list_rate_cards()}


@router.post("/finops/rate-cards", status_code=201)
async def finops_create_rate_card(body: RateCardCreateBody, store: FinOpsDep) -> dict[str, Any]:
    return cast(dict[str, Any], await store.create_and_activate_rate_card(body.model_dump()))


@router.get("/finops/plans")
async def finops_list_plans(store: FinOpsDep) -> dict[str, Any]:
    return {"plans": await store.list_billing_plans()}


@router.post("/finops/plans", status_code=201)
async def finops_upsert_plan(body: PlanUpsertBody, store: FinOpsDep) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], await store.upsert_billing_plan(body.model_dump()))
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/finops/tenants/{tenant_id}/plan")
async def finops_assign_tenant_plan(
    tenant_id: uuid.UUID,
    body: AssignPlanBody,
    store: FinOpsDep,
) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], await store.assign_tenant_plan(tenant_id, body.plan_slug))
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err


@router.get("/fleet/trunks")
async def fleet_list_trunks(store: FinOpsDep) -> dict[str, Any]:
    return {"trunks": await store.list_sip_trunks()}


@router.post("/fleet/trunks", status_code=201)
async def fleet_upsert_trunk(body: TrunkUpsertBody, store: FinOpsDep) -> dict[str, Any]:
    return cast(dict[str, Any], await store.upsert_sip_trunk(body.model_dump()))


@router.get("/fleet/numbers")
async def fleet_list_numbers(store: FinOpsDep) -> dict[str, Any]:
    return {"numbers": await store.list_did_numbers()}


@router.post("/fleet/numbers", status_code=201)
async def fleet_upsert_number(body: DidNumberUpsertBody, store: FinOpsDep) -> dict[str, Any]:
    return cast(dict[str, Any], await store.upsert_did_number(body.model_dump()))


@router.post("/fleet/seed-pool", status_code=201)
async def fleet_seed_pool(store: FinOpsDep) -> dict[str, Any]:
    seeded = await store.seed_default_did_pool()
    return {"seeded": len(seeded), "numbers": seeded}
