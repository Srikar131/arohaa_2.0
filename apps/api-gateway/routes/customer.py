"""Customer SaaS control-plane routes (/customer/v1/*) strictly scoped to session tenant_id."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import http.client
import json
import logging
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Annotated, Any, cast

from admin_store import recording_file
from auth import (
    CustomerAuthError,
    CustomerSession,
    extract_bearer_token,
    issue_customer_token,
    verify_customer_token,
)
from crm_connectors import CrmPayloadError, normalize_crm_payload
from customer_store import (
    AMBIENT_SOUND_PRESETS,
    CUSTOMER_VOICE_CATALOG,
    INDUSTRY_VERTICALS,
    DuplicateAccountError,
    InvalidCredentialsError,
)
from fact_builder import FactGraphBuildError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from knowledge_extractor import extract_business_brain_heuristic, sanitize_extracted_draft
from lead_store import LEADS_SCOPE, PORTAL_SESSION_SCOPE, LeadRejectedError, LeadsNotEnabledError
from outbox_relay import UnsafeWebhookTargetError, validate_webhook_url_safe
from plan_voices import (
    DEFAULT_PLAN_VOICES,
    VoiceNotOnPlanError,
    business_voice_config,
    current_voice,
    default_voice_choice,
    plan_voice_menu,
    voice_cards,
    voice_key,
)
from pydantic import BaseModel, ConfigDict, Field
from website_ingestor import (
    UnsafeIngestUrlError,
    _PinnedHTTPSConnection,
    _resolve_public_target_sync,
    ingest_website_url,
)

router = APIRouter(prefix="/customer/v1", tags=["customer"])
logger = logging.getLogger("customer-routes")


def _session_secret(request: Request) -> str:
    sec = request.app.state.settings.customer_session_secret
    return sec.get_secret_value() if sec is not None else ""


def require_customer_session(request: Request) -> CustomerSession:
    secret = _session_secret(request)
    if not secret:
        raise HTTPException(status_code=503, detail="customer session auth is disabled")
    token = extract_bearer_token(request.headers.get("authorization"))
    if token is None:
        raise HTTPException(status_code=401, detail="missing customer bearer token")
    try:
        return verify_customer_token(token, secret=secret)
    except CustomerAuthError as err:
        raise HTTPException(status_code=401, detail=str(err)) from err


SessionDep = Annotated[CustomerSession, Depends(require_customer_session)]


def _store(request: Request) -> Any:
    store = getattr(request.app.state, "customer_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="customer store unavailable")
    return store


def _known_vertical(raw: str) -> str:
    """The business type as it is stored, or a 422 before anything is written."""
    vertical = " ".join(raw.split()).upper() or "GENERAL"
    if vertical not in INDUSTRY_VERTICALS:
        raise HTTPException(
            status_code=422,
            detail=f"industry_vertical must be one of: {', '.join(INDUSTRY_VERTICALS)}.",
        )
    return vertical


class ApiKeyLoginRequest(BaseModel):
    api_key: str = Field(min_length=8)


class RegisterRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=120)
    legal_name: str | None = Field(default=None, max_length=200)
    owner_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    owner_mobile_e164: str = Field(min_length=10, max_length=20)
    industry_vertical: str = Field(default="GENERAL", max_length=50)
    plan_slug: str = Field(default="pilot-payg", max_length=64)


class PasswordLoginRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class ServiceCatalogItemInput(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = Field(min_length=1, max_length=160)
    price_inr: int | float | str | None = None
    min_price_inr: int | float | str | None = None
    max_price_inr: int | float | str | None = None
    duration_mins: int | None = None
    synonyms: list[str] = Field(default_factory=list)


class ManualFactGraphRequest(BaseModel):
    brand_name: str | None = Field(default=None, max_length=120)
    legal_name: str | None = Field(default=None, max_length=200)
    persona_name: str = Field(default="Sri", min_length=1, max_length=40)
    primary_language: str = Field(default="en-IN")
    business_phone: str | None = Field(default=None, max_length=20)
    address: dict[str, Any] = Field(default_factory=dict)
    schedule: dict[str, Any] | None = None
    items: list[ServiceCatalogItemInput] = Field(default_factory=list)
    policies: list[dict[str, Any]] = Field(default_factory=list)
    bargaining_policy: str = Field(default="ZERO_DISCOUNT")
    max_discount_pct: int = Field(default=0, ge=0, le=50)
    callback_sla_minutes: int = Field(default=60, ge=1, le=1440)
    about_lines: list[str] = Field(default_factory=list)
    offers: list[dict[str, Any]] = Field(default_factory=list)
    activate: bool = True


class KnowledgeExtractRequest(BaseModel):
    raw_text: str = Field(default="", max_length=12000)
    website_url: str | None = Field(default=None, max_length=1000)
    primary_language: str = Field(default="te-IN", pattern="^(te-IN|hi-IN|en-IN)$")


class CustomerLeadCreateBody(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    name: str | None = Field(default=None, max_length=120)
    source: str | None = Field(default="portal", max_length=40)
    note: str | None = Field(default=None, max_length=500)
    agent_id: str | None = None


class ClaimNumberBody(BaseModel):
    number_id: uuid.UUID
    agent_id: uuid.UUID | None = None


class UpdateNumberAgentBody(BaseModel):
    agent_id: uuid.UUID | None = None


class ForwardingConfigBody(BaseModel):
    carrier_operator: str = Field(min_length=2, max_length=20)
    forwarding_setup_method: str = Field(default="NATIVE_OS_SETTINGS", max_length=30)
    agent_id: uuid.UUID | None = None


class ByocRegisterBody(BaseModel):
    e164_number: str = Field(min_length=8, max_length=24)
    provider: str = Field(default="PLIVO", max_length=30)
    telecom_circle: str = Field(default="Pan-India", max_length=30)
    sip_address: str = Field(min_length=4, max_length=255)
    auth_username: str | None = Field(default=None, max_length=120)
    direction: str = Field(default="BOTH", max_length=12)
    agent_id: uuid.UUID | None = None


class PlaygroundCallBody(BaseModel):
    agent_id: uuid.UUID | None = None


class PlaygroundAskBody(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    language: str | None = Field(default=None, pattern="^(te-IN|hi-IN|en-IN)$")
    agent_id: uuid.UUID | None = None
    history: list[dict[str, str]] = Field(default_factory=list)
    guardrail_mode: str | None = Field(default=None, pattern="^(CONVERSATIONAL_GROUNDED|STRICT_TEMPLATE)$")


class AgentUpsertRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(default="SPEED_TO_LEAD")
    vertical: str = Field(default="GENERAL")
    persona_name: str = Field(min_length=2, max_length=80)
    primary_language: str = Field(default="en-IN")
    supported_languages: list[str] = Field(default_factory=lambda: ["en-IN", "hi-IN", "te-IN"])
    voice_config: dict[str, Any] = Field(default_factory=dict)
    llm_model: str = Field(default="gemini-3.5-flash")
    system_instructions: str = Field(default="")
    objective_schema: dict[str, Any] = Field(default_factory=dict)
    trigger_config: dict[str, Any] = Field(default_factory=dict)
    tools_enabled: list[str] = Field(default_factory=list)
    is_active: bool = True


class AgentPresetRequest(BaseModel):
    preset: str | None = Field(default=None, min_length=3, max_length=40)
    vertical: str | None = Field(default=None, min_length=3, max_length=40)


class IngestUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=1000)


class CampaignCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    call_category: str = Field(default="SERVICE")
    trai_route: str = Field(default="1600")
    a2p_declaration_ref: str | None = None
    fact_graph_id: str | None = None
    agent_id: str | None = None
    calling_window: str = Field(default="TRAI_09_21_IST", pattern="^(TRAI_09_21_IST|ANYTIME_24X7)$")
    start_immediately: bool = False


class BulkLeadRow(BaseModel):
    phone: str = Field(min_length=8, max_length=30)
    name: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


class BulkLeadsRequest(BaseModel):
    leads: list[BulkLeadRow] = Field(min_length=1, max_length=1000)


class CampaignStatusBody(BaseModel):
    status: str = Field(pattern="^(DRAFT|RUNNING|PAUSED)$")
    calling_window: str | None = Field(default=None, pattern="^(TRAI_09_21_IST|ANYTIME_24X7)$")


class VoicePreviewRequest(BaseModel):
    text: str = Field(min_length=1, max_length=400)
    language: str = Field(default="te-IN", pattern="^(te-IN|hi-IN|en-IN)$")
    # The employee whose saved voice to play, when no voice from the plan's list is named.
    agent_id: str | None = None
    # A voice from the plan's list (GET /voices), to hear before choosing it.
    voice_key: str | None = Field(default=None, max_length=200)
    pace: float | None = Field(default=None, ge=0.75, le=1.35)
    ambient_sound: str = Field(default="NONE", max_length=40)
    ambient_volume: float = Field(default=0.08, ge=0.0, le=0.25)


class EscalationReplyBody(BaseModel):
    owner_response_text: str = Field(min_length=1, max_length=2000)
    # Save the answer as a verified fact the next call can say.
    promote_to_fact_graph: bool = False
    # Have the agent call the caller back with the saved answer, inside 09:00 to 21:00 IST.
    schedule_callback: bool = False
    # What the answer is about, in English letters, when the caller's question does not say.
    fact_topic: str | None = Field(default=None, max_length=80)


class IntegrationConnectBody(BaseModel):
    provider: str
    webhook_secret: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)


class TestTriggerBody(BaseModel):
    provider: str = Field(default="GENERIC_WEBHOOK", min_length=2, max_length=30)
    payload: dict[str, Any] = Field(default_factory=dict)
    agent_id: str | None = None
    dry_run: bool = True


class WebhookCreateBody(BaseModel):
    url: str = Field(min_length=10, max_length=1000)
    events: list[str] = Field(default_factory=lambda: ["CALL_COMPLETED", "LEAD_QUALIFIED"])
    secret: str = Field(min_length=16, max_length=256)


# A key made in the portal is pasted into a website form, a sheet or a CRM, where others can read it,
# so it may only send leads. Portal pages so far also ask for "calls:write": no route takes a key to
# place calls, so that name is accepted and never granted, and those pages keep working.
_UNGRANTED_KEY_SCOPES = frozenset({"calls:write"})


class ApiKeyCreateBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: [LEADS_SCOPE], max_length=10)


class TopupOrderBody(BaseModel):
    amount_paise: int = Field(ge=100, strict=True)


class QuickSetupRequest(BaseModel):
    job_mode: str = Field(default="INSTANT", pattern="^(INSTANT|INBOUND|BULK)$")
    employee_name: str = Field(default="Kavya", min_length=2, max_length=80)
    role_title: str = Field(default="AI Voice Assistant", min_length=2, max_length=120)
    primary_language: str = Field(default="te-IN", pattern="^(te-IN|hi-IN|en-IN)$")
    language_mode: str = Field(default="AUTO", pattern="^(STRICT|AUTO)$")
    gender: str = Field(default="female", pattern="^(male|female)$")
    prompt_summary: str = Field(default="", max_length=2000)
    items: list[ServiceCatalogItemInput] = Field(default_factory=list)
    city: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    pincode: str | None = Field(default=None, max_length=10)
    open_time: str | None = Field(default=None, max_length=10)
    close_time: str | None = Field(default=None, max_length=10)
    website_url: str | None = Field(default=None, max_length=1000)
    update_facts: bool = True


class GoogleAuthLookupRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    sub: str = Field(min_length=3, max_length=128)
    full_name: str | None = Field(default=None, max_length=120)


class GoogleAuthLinkRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    sub: str = Field(min_length=3, max_length=128)


class GoogleAuthRegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    sub: str = Field(min_length=3, max_length=128)
    owner_name: str = Field(min_length=2, max_length=120)
    business_name: str = Field(min_length=2, max_length=120)
    legal_name: str | None = Field(default=None, max_length=200)
    owner_mobile_e164: str = Field(min_length=10, max_length=20)
    industry_vertical: str = Field(default="GENERAL", max_length=50)
    plan_slug: str = Field(default="pilot-payg", max_length=64)


class LiveToolTestRequest(BaseModel):
    endpoint_url: str = Field(min_length=10, max_length=1000)
    method: str = Field(default="POST", pattern="^(GET|POST)$")
    auth_token: str | None = Field(default=None, max_length=500)
    hmac_secret: str | None = Field(default=None, max_length=500)
    sample_args: dict[str, Any] = Field(default_factory=dict)


def _require_internal_customer_secret(request: Request) -> str:
    secret = _session_secret(request)
    if not secret:
        raise HTTPException(status_code=503, detail="customer session auth is disabled")
    given = request.headers.get("x-customer-auth-secret", "")
    if not given or not hmac.compare_digest(given.encode("utf-8"), secret.encode("utf-8")):
        raise HTTPException(status_code=401, detail="invalid customer auth secret")
    return secret


_MAX_TOOL_TEST_BYTES = 32_768
_TOOL_TEST_DEADLINE_S = 4.0


def _read_bounded_response(resp: http.client.HTTPResponse, *, cap: int, deadline: float) -> str:
    chunks: list[bytes] = []
    remaining = cap
    while remaining > 0:
        if time.monotonic() >= deadline:
            break
        block = resp.read(min(4096, remaining))
        if not block:
            break
        chunks.append(block)
        remaining -= len(block)
    return b"".join(chunks).decode("utf-8", errors="replace")


def _run_live_tool_test(body: LiveToolTestRequest) -> dict[str, Any]:
    started = time.perf_counter()
    deadline = time.monotonic() + _TOOL_TEST_DEADLINE_S
    has_credentials = bool(
        (body.auth_token and body.auth_token.strip()) or (body.hmac_secret and body.hmac_secret.strip())
    )
    current_url = body.endpoint_url.strip()
    if body.method == "GET":
        qs = urllib.parse.urlencode({k: str(v) for k, v in body.sample_args.items()})
        if qs:
            sep = "&" if "?" in current_url else "?"
            current_url = f"{current_url}{sep}{qs}"

    headers: dict[str, str] = {"Accept": "application/json"}
    req_body: bytes | None = None
    if body.method == "POST":
        req_body = json.dumps(body.sample_args, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers["Content-Type"] = "application/json"

    initial_parsed = urllib.parse.urlsplit(current_url)
    initial_origin = (
        initial_parsed.scheme.lower(),
        (initial_parsed.hostname or "").lower(),
        initial_parsed.port or (443 if initial_parsed.scheme.lower() == "https" else 80),
    )

    try:
        for _ in range(3):
            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                return {
                    "ok": False,
                    "status_code": 504,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "response": "Tool endpoint timed out.",
                }
            parsed, pinned_ip = _resolve_public_target_sync(current_url)
            scheme = parsed.scheme.lower()
            host = (parsed.hostname or "").lower()
            port = parsed.port or (443 if scheme == "https" else 80)
            if has_credentials and scheme != "https":
                return {
                    "ok": False,
                    "status_code": 422,
                    "latency_ms": round((time.perf_counter() - started) * 1000),
                    "response": "HTTPS is required when sending bearer tokens or HMAC signatures.",
                }
            req_headers = dict(headers)
            req_headers["Host"] = f"{host}:{port}" if parsed.port else host
            if body.auth_token and body.auth_token.strip():
                req_headers["Authorization"] = f"Bearer {body.auth_token.strip()}"
            if req_body is not None and body.hmac_secret and body.hmac_secret.strip():
                ts = str(int(time.time()))
                sig = hmac.new(
                    body.hmac_secret.strip().encode("utf-8"),
                    ts.encode("utf-8") + b"." + req_body,
                    hashlib.sha256,
                ).hexdigest()
                req_headers["X-Arohha-Timestamp"] = ts
                req_headers["X-Arohha-Signature"] = sig

            path = parsed.path or "/"
            if parsed.query:
                path = f"{path}?{parsed.query}"
            sock_timeout = max(0.2, min(4.0, remaining_s))
            conn: http.client.HTTPConnection
            if scheme == "https":
                conn = _PinnedHTTPSConnection(pinned_ip, host, port, timeout=sock_timeout)
            else:
                conn = http.client.HTTPConnection(pinned_ip, port, timeout=sock_timeout)
            try:
                conn.request(body.method, path, body=req_body, headers=req_headers)
                resp = conn.getresponse()
                if resp.status in (301, 302, 303, 307, 308):
                    location = resp.getheader("Location")
                    if not location:
                        return {
                            "ok": False,
                            "status_code": resp.status,
                            "latency_ms": round((time.perf_counter() - started) * 1000),
                            "response": "Redirect without Location header.",
                        }
                    next_url = urllib.parse.urljoin(current_url, location)
                    next_parsed = urllib.parse.urlsplit(next_url)
                    next_scheme = next_parsed.scheme.lower()
                    next_origin = (
                        next_scheme,
                        (next_parsed.hostname or "").lower(),
                        next_parsed.port or (443 if next_scheme == "https" else 80),
                    )
                    if scheme == "https" and next_scheme != "https":
                        return {
                            "ok": False,
                            "status_code": 422,
                            "latency_ms": round((time.perf_counter() - started) * 1000),
                            "response": "Blocked HTTPS-to-HTTP downgrade redirect.",
                        }
                    if has_credentials and next_origin != initial_origin:
                        return {
                            "ok": False,
                            "status_code": 422,
                            "latency_ms": round((time.perf_counter() - started) * 1000),
                            "response": "Blocked cross-origin redirect for credentialed tool endpoint.",
                        }
                    current_url = next_url
                    continue
                if resp.status >= 400:
                    raw_err = _read_bounded_response(resp, cap=500, deadline=deadline)
                    return {
                        "ok": False,
                        "status_code": resp.status,
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                        "response": raw_err,
                    }
                raw_text = _read_bounded_response(resp, cap=_MAX_TOOL_TEST_BYTES, deadline=deadline)[:2000]
                elapsed = round((time.perf_counter() - started) * 1000)
                parsed_json: Any = raw_text
                with contextlib.suppress(ValueError):
                    parsed_json = json.loads(raw_text)
                return {
                    "ok": True,
                    "status_code": resp.status,
                    "latency_ms": elapsed,
                    "response": parsed_json,
                }
            finally:
                conn.close()
        return {
            "ok": False,
            "status_code": 422,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "response": "Too many redirects from tool endpoint.",
        }
    except (UnsafeIngestUrlError, OSError, http.client.HTTPException, TimeoutError) as err:
        return {
            "ok": False,
            "status_code": 502,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "response": str(err),
        }


class KycSubmitRequest(BaseModel):
    entity_type: str = Field(default="BUSINESS", pattern="^(INDIVIDUAL|BUSINESS)$")
    legal_business_name: str = Field(min_length=2, max_length=200)
    tax_id: str = Field(min_length=5, max_length=40)
    dlt_entity_id: str | None = Field(default=None, max_length=64)
    acceptable_use_accepted: bool = False


@router.post("/auth/register", status_code=201)
async def register_business(body: RegisterRequest, request: Request) -> dict[str, Any]:
    secret = _session_secret(request)
    if not secret:
        raise HTTPException(status_code=503, detail="customer session auth is disabled")
    vertical = _known_vertical(body.industry_vertical)
    settings = request.app.state.settings
    try:
        account = await _store(request).register_business(
            business_name=body.business_name,
            legal_name=body.legal_name,
            owner_name=body.owner_name,
            email=body.email,
            password=body.password,
            owner_mobile_e164=body.owner_mobile_e164,
            industry_vertical=vertical,
            plan_slug=body.plan_slug,
            lead_store=getattr(request.app.state, "lead_store", None),
            default_starter_credits_paise=settings.signup_starter_credits_paise,
            redis_cluster_url=settings.redis_cluster_url.get_secret_value(),
            redis_remap_host=settings.redis_cluster_remap_host,
        )
    except DuplicateAccountError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except (LeadRejectedError, ValueError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    token = issue_customer_token(
        secret=secret,
        tenant_id=uuid.UUID(account["tenant_id"]),
        user_id=uuid.UUID(account["user_id"]),
        role=account["role"],
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        **account,
    }


@router.post("/auth/login")
async def login_business(body: PasswordLoginRequest, request: Request) -> dict[str, Any]:
    secret = _session_secret(request)
    if not secret:
        raise HTTPException(status_code=503, detail="customer session auth is disabled")
    try:
        account = await _store(request).login_user(email=body.email, password=body.password)
    except InvalidCredentialsError as err:
        raise HTTPException(status_code=401, detail=str(err)) from err
    token = issue_customer_token(
        secret=secret,
        tenant_id=uuid.UUID(account["tenant_id"]),
        user_id=uuid.UUID(account["user_id"]),
        role=account["role"],
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        **account,
    }


@router.post("/auth/google")
async def google_login_lookup(body: GoogleAuthLookupRequest, request: Request) -> dict[str, Any]:
    secret = _require_internal_customer_secret(request)
    store = _store(request)
    account = await store.find_user_by_google_sub(body.sub)
    if account is None:
        conflict = await store.email_exists(body.email)
        return {
            "registered": False,
            "email_conflict": bool(conflict),
            "email": body.email.strip().lower(),
            "full_name": (body.full_name or "").strip(),
        }
    token = issue_customer_token(
        secret=secret,
        tenant_id=uuid.UUID(account["tenant_id"]),
        user_id=uuid.UUID(account["user_id"]),
        role=account["role"],
    )
    return {
        "registered": True,
        "access_token": token,
        "token_type": "bearer",
        **account,
    }


@router.post("/auth/google/link")
async def google_link_account(
    body: GoogleAuthLinkRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    _require_internal_customer_secret(request)
    try:
        return cast(
            dict[str, Any],
            await _store(request).link_google_account(
                user_id=session.user_id,
                tenant_id=session.tenant_id,
                google_sub=body.sub,
                email=body.email,
            ),
        )
    except DuplicateAccountError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=403, detail=str(err)) from err


@router.post("/auth/google/register", status_code=201)
async def google_register_business(body: GoogleAuthRegisterRequest, request: Request) -> dict[str, Any]:
    secret = _require_internal_customer_secret(request)
    vertical = _known_vertical(body.industry_vertical)
    settings = request.app.state.settings
    random_pw = secrets.token_urlsafe(24)
    try:
        account = await _store(request).register_business(
            business_name=body.business_name,
            legal_name=body.legal_name,
            owner_name=body.owner_name,
            email=body.email,
            password=random_pw,
            owner_mobile_e164=body.owner_mobile_e164,
            industry_vertical=vertical,
            plan_slug=body.plan_slug,
            google_sub=body.sub,
            lead_store=getattr(request.app.state, "lead_store", None),
            default_starter_credits_paise=settings.signup_starter_credits_paise,
            redis_cluster_url=settings.redis_cluster_url.get_secret_value(),
            redis_remap_host=settings.redis_cluster_remap_host,
        )
    except DuplicateAccountError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except (LeadRejectedError, ValueError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    token = issue_customer_token(
        secret=secret,
        tenant_id=uuid.UUID(account["tenant_id"]),
        user_id=uuid.UUID(account["user_id"]),
        role=account["role"],
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        **account,
    }


@router.get("/auth/me")
async def get_me(request: Request, session: SessionDep) -> dict[str, Any]:
    profile = await _store(request).get_session_profile(session.tenant_id, session.user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="business account not found")
    return cast(dict[str, Any], profile)


@router.post("/auth/session")
async def exchange_api_key_for_session(body: ApiKeyLoginRequest, request: Request) -> dict[str, Any]:
    secret = _session_secret(request)
    if not secret:
        raise HTTPException(status_code=503, detail="customer session auth is disabled")
    owner = await request.app.state.lead_store.key_owner(body.api_key)
    if owner is None:
        raise HTTPException(status_code=401, detail="invalid API key")
    # A key that sends leads sits in a website or a CRM. It must not become the owner's login.
    if PORTAL_SESSION_SCOPE not in getattr(owner, "scopes", ()):
        raise HTTPException(
            status_code=403,
            detail="This API key cannot sign in to the portal. Sign in with your email and password.",
        )
    tenant_id: uuid.UUID = owner.tenant_id
    token = issue_customer_token(
        secret=secret,
        tenant_id=tenant_id,
        user_id=tenant_id,
        role="TENANT_OWNER",
    )
    return {"access_token": token, "token_type": "bearer", "tenant_id": str(tenant_id)}


@router.get("/roi")
async def get_roi(
    request: Request,
    session: SessionDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> dict[str, Any]:
    return cast(dict[str, Any], await _store(request).get_roi_report(session.tenant_id, days=days))


@router.get("/calls")
async def list_calls(
    request: Request,
    session: SessionDep,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"calls": await _store(request).list_calls(session.tenant_id, status=status, limit=limit)}


@router.get("/calls/{call_id}")
async def get_call(
    call_id: uuid.UUID,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    detail = await _store(request).get_call_detail(session.tenant_id, call_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="call not found")
    path = recording_file(detail.get("recording_s3_uri"), request.app.state.settings.recordings_dir)
    detail["has_recording"] = path is not None
    detail["recording_s3_uri"] = "available" if path is not None else None
    return cast(dict[str, Any], detail)


@router.get("/calls/{call_id}/recording")
async def get_call_recording(
    call_id: uuid.UUID,
    request: Request,
    session: SessionDep,
) -> FileResponse:
    uri = await _store(request).get_call_recording_uri(session.tenant_id, call_id)
    path = recording_file(uri, request.app.state.settings.recordings_dir)
    if path is None:
        raise HTTPException(status_code=404, detail="this call has no recording")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})


def _fetch_worker_lab_options(worker_url: str) -> dict[str, Any] | None:
    if not worker_url.startswith(("http://", "https://")):
        return None
    req = urllib.request.Request(  # noqa: S310 - scheme validated above (http/https only)
        f"{worker_url.rstrip('/')}/lab/options",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=2.0) as resp:  # noqa: S310 - internal worker URL
            parsed = json.loads(resp.read().decode("utf-8"))
            return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


async def _worker_lab_options(request: Request) -> dict[str, Any] | None:
    worker_url = getattr(getattr(request.app.state, "settings", None), "voice_worker_url", "")
    return await asyncio.to_thread(_fetch_worker_lab_options, worker_url) if worker_url else None


def _available_engines(lab: dict[str, Any] | None) -> set[str] | None:
    """The voice engines the worker can speak with now, or None when it could not be asked."""
    engines = lab.get("tts_engines") if isinstance(lab, dict) else None
    if not isinstance(engines, list):
        return None
    return {str(e.get("id")) for e in engines if isinstance(e, dict) and e.get("available")}


def _worker_voice_names(lab: dict[str, Any] | None) -> dict[str, str]:
    """Voice names from the worker's catalogue, by voice key, for a voice not on the plan."""
    names: dict[str, str] = {}
    engines = lab.get("tts_engines") if isinstance(lab, dict) else None
    for engine in engines if isinstance(engines, list) else []:
        if not isinstance(engine, dict) or not isinstance(engine.get("voices"), dict):
            continue
        for listed in engine["voices"].values():
            for voice in listed if isinstance(listed, list) else []:
                if isinstance(voice, dict) and voice.get("id"):
                    key = voice_key(str(engine.get("id")), str(voice["id"]))
                    names.setdefault(key, str(voice.get("name") or voice["id"]))
    return names


async def _plan_voice_cards(
    request: Request, session: Any, lab: dict[str, Any] | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """The voices the business's plan offers, its plan's voice profile, and its session profile."""
    profile = await _store(request).get_session_profile(session.tenant_id, session.user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="business account not found")
    raw_vp = profile.get("plan", {}).get("voice_profile")
    voice_profile: dict[str, Any] = dict(raw_vp) if isinstance(raw_vp, dict) else {}
    cards = voice_cards(plan_voice_menu(voice_profile, CUSTOMER_VOICE_CATALOG), _available_engines(lab))
    return cards, voice_profile, profile


@router.get("/voices")
async def list_voice_catalog(
    request: Request, session: SessionDep, agent_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """The voices this business's plan offers, by name, gender and language, without engines.

    With ``agent_id``, also the voice that employee speaks with now.
    """
    lab = await _worker_lab_options(request)
    cards, voice_profile, profile = await _plan_voice_cards(request, session, lab)
    current = None
    if agent_id is not None:
        agent = await _store(request).get_agent(session.tenant_id, agent_id)
        if agent is None:
            raise HTTPException(status_code=404, detail="agent not found")
        current = current_voice(
            agent.get("voice_config"),
            voice_profile,
            cards,
            primary_language=str(agent.get("primary_language") or "te-IN"),
            known_names=_worker_voice_names(lab),
        )
    ambient_presets = (
        lab.get("ambient_presets")
        if isinstance(lab, dict) and isinstance(lab.get("ambient_presets"), list)
        else AMBIENT_SOUND_PRESETS
    )
    return {
        "voices": cards,
        "current": current,
        "plan_name": str(profile.get("plan", {}).get("display_name") or ""),
        "ambient_presets": ambient_presets,
    }


@router.get("/agents")
async def list_agents(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"agents": await _store(request).list_agents(session.tenant_id)}


@router.post("/agents", status_code=201)
async def create_agent(body: AgentUpsertRequest, request: Request, session: SessionDep) -> dict[str, Any]:
    payload = body.model_dump()
    cards, _, _ = await _plan_voice_cards(request, session, await _worker_lab_options(request))
    try:
        payload["voice_config"] = business_voice_config(payload.get("voice_config") or {}, {}, cards)
    except VoiceNotOnPlanError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    return cast(dict[str, Any], await _store(request).create_agent(session.tenant_id, payload))


@router.post("/agents/preset", status_code=201)
async def create_agent_from_preset(
    body: AgentPresetRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    preset_key = (body.preset or body.vertical or "").strip()
    if not preset_key:
        raise HTTPException(status_code=422, detail="preset or vertical is required")
    try:
        return cast(dict[str, Any], await _store(request).create_preset_agent(session.tenant_id, preset_key))
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.get("/agents/{agent_id}")
async def get_agent(
    agent_id: uuid.UUID,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    agent = await _store(request).get_agent(session.tenant_id, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return cast(dict[str, Any], agent)


@router.patch("/agents/{agent_id}")
async def update_agent(
    agent_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    if "voice_config" in body:
        # A business picks a voice from its plan's list; the engine and voices are set here.
        current = await _store(request).get_agent(session.tenant_id, agent_id)
        if current is None:
            raise HTTPException(status_code=404, detail="agent not found")
        asked = body["voice_config"]
        if not isinstance(asked, dict):
            raise HTTPException(status_code=422, detail="voice_config must be an object")
        raw_current = current.get("voice_config")
        current_config: dict[str, Any] = raw_current if isinstance(raw_current, dict) else {}
        lab = await _worker_lab_options(request) if asked.get("voice_key") else None
        cards, _, _ = await _plan_voice_cards(request, session, lab)
        try:
            body = {**body, "voice_config": business_voice_config(asked, current_config, cards)}
        except VoiceNotOnPlanError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
    updated = await _store(request).update_agent(session.tenant_id, agent_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return cast(dict[str, Any], updated)


@router.delete("/agents/{agent_id}")
async def delete_agent(
    agent_id: uuid.UUID,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    deleted = await _store(request).delete_agent(session.tenant_id, agent_id)
    if deleted is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return cast(dict[str, Any], deleted)


@router.get("/knowledge/readiness")
async def get_knowledge_readiness(request: Request, session: SessionDep) -> dict[str, Any]:
    return cast(dict[str, Any], await _store(request).get_knowledge_readiness(session.tenant_id))


@router.post("/knowledge/extract")
async def extract_knowledge_brain(
    body: KnowledgeExtractRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    store = _store(request)
    profile = await store.get_session_profile(session.tenant_id, session.user_id)
    brand = str((profile or {}).get("spoken_brand_name") or "").strip()
    pieces: list[str] = []
    source_url: str | None = None
    if body.website_url and body.website_url.strip():
        try:
            draft = await ingest_website_url(body.website_url.strip(), business_name=brand or "Business")
            source_url = draft.source_url
            if draft.summary_text:
                pieces.append(draft.summary_text)
        except UnsafeIngestUrlError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
    if body.raw_text.strip():
        pieces.append(body.raw_text.strip())
    combined = "\n\n".join(pieces).strip()[:12000]
    if not combined:
        raise HTTPException(
            status_code=422,
            detail="Speak/paste details about your business or enter a valid website URL.",
        )

    worker_url = getattr(request.app.state.settings, "voice_worker_url", "")
    extracted: dict[str, Any] | None = None
    method = "heuristic"
    if worker_url:
        try:
            status_code, worker_res = await asyncio.to_thread(
                _post_worker_json,
                worker_url,
                "/lab/extract-business",
                {
                    "raw_text": combined,
                    "brand_name": brand,
                    "primary_language": body.primary_language,
                },
            )
            if 200 <= status_code < 300 and isinstance(worker_res.get("extracted"), dict):
                extracted = sanitize_extracted_draft(
                    worker_res["extracted"],
                    fallback_brand=brand,
                    fallback_language=body.primary_language,
                )
                method = "gemini"
        except Exception:
            extracted = None

    if extracted is None:
        extracted = extract_business_brain_heuristic(
            combined, brand_name=brand, primary_language=body.primary_language
        )
    return {"extracted": extracted, "method": method, "source_url": source_url}


@router.get("/fact-graphs")
async def list_fact_graphs(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"fact_graphs": await _store(request).list_fact_graphs(session.tenant_id)}


@router.post("/fact-graphs/manual", status_code=201)
async def create_manual_fact_graph(
    body: ManualFactGraphRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).create_manual_fact_graph(
                session.tenant_id,
                body.model_dump(exclude={"activate"}),
                activate=body.activate,
            ),
        )
    except FactGraphBuildError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/fact-graphs/ingest-url", status_code=201)
async def ingest_fact_graph_url(
    body: IngestUrlRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any], await _store(request).ingest_website_fact_graph(session.tenant_id, body.url)
        )
    except (UnsafeIngestUrlError, FactGraphBuildError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.get("/leads")
async def list_customer_leads(
    request: Request,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> dict[str, Any]:
    return {"leads": await _store(request).list_leads(session.tenant_id, limit=limit)}


@router.post("/leads", status_code=202)
async def create_customer_lead(
    body: CustomerLeadCreateBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    lead_store = getattr(request.app.state, "lead_store", None)
    if lead_store is None:
        raise HTTPException(status_code=503, detail="lead store unavailable")
    try:
        return cast(
            dict[str, Any],
            await lead_store.add_lead(
                session.tenant_id,
                {
                    "phone": body.phone,
                    "name": body.name,
                    "source": body.source or "portal",
                    "note": body.note,
                    "agent_id": body.agent_id,
                },
            ),
        )
    except LeadRejectedError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except LeadsNotEnabledError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err


@router.post("/fact-graphs/{fact_graph_id}/activate")
async def activate_fact_graph(
    fact_graph_id: uuid.UUID, request: Request, session: SessionDep
) -> dict[str, Any]:
    row = await _store(request).activate_fact_graph(session.tenant_id, fact_graph_id)
    if row is None:
        raise HTTPException(status_code=404, detail="fact graph not found")
    return cast(dict[str, Any], row)


@router.get("/campaigns")
async def list_campaigns(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"campaigns": await _store(request).list_campaigns(session.tenant_id)}


@router.post("/campaigns", status_code=201)
async def create_campaign(
    body: CampaignCreateRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any], await _store(request).create_campaign(session.tenant_id, body.model_dump())
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.get("/campaigns/{campaign_id}/leads")
async def list_campaign_leads(
    campaign_id: uuid.UUID,
    request: Request,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    try:
        rows = await _store(request).list_campaign_leads(session.tenant_id, campaign_id, limit=limit)
        return {"leads": rows}
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err


@router.post("/campaigns/{campaign_id}/leads/bulk")
async def bulk_upload_campaign_leads(
    campaign_id: uuid.UUID,
    body: BulkLeadsRequest,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).add_campaign_leads_bulk(
                session.tenant_id,
                campaign_id,
                [row.model_dump() for row in body.leads],
                lead_store=getattr(request.app.state, "lead_store", None),
            ),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.patch("/campaigns/{campaign_id}/status")
async def patch_campaign_status(
    campaign_id: uuid.UUID,
    body: CampaignStatusBody,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).update_campaign_status(
                session.tenant_id,
                campaign_id,
                body.status,
                calling_window=body.calling_window,
                lead_store=getattr(request.app.state, "lead_store", None),
            ),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


def _fetch_worker_speak(worker_url: str, payload: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    if not worker_url.startswith(("http://", "https://")):
        raise ValueError("invalid voice worker URL scheme")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 - scheme validated above (http/https only)
        f"{worker_url.rstrip('/')}/lab/speak",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:  # noqa: S310 - internal worker URL
        audio = resp.read()
        hdrs = {
            name: resp.headers.get(name, "")
            for name in ("x-first-audio-ms", "x-total-ms", "x-audio-seconds", "x-characters")
            if resp.headers.get(name) is not None
        }
        return audio, hdrs


@router.post("/voice/preview")
async def preview_plan_voice(body: VoicePreviewRequest, request: Request, session: SessionDep) -> Response:
    """Speak a line in a voice from the plan's list, or in an employee's saved voice."""
    cards, vp, _ = await _plan_voice_cards(request, session)
    raw_voices = vp.get("voices")
    plan_voices: dict[str, Any] = raw_voices if isinstance(raw_voices, dict) else {}
    engine = str(vp.get("tts_engine") or "sarvam")
    speaker = str(plan_voices.get(body.language) or DEFAULT_PLAN_VOICES[body.language])
    if body.voice_key:
        card = next((c for c in cards if c["key"] == body.voice_key.strip()), None)
        if card is None:
            raise HTTPException(status_code=422, detail="that voice is not on your plan")
        engine = str(card["key"]).split(":", 1)[0]
        speaker = str(card["voices"][body.language])
    elif body.agent_id:
        with contextlib.suppress(ValueError):
            agent = await _store(request).get_agent(session.tenant_id, uuid.UUID(body.agent_id))
            config = agent.get("voice_config") if agent else None
            if isinstance(config, dict):
                saved_engine = config.get("tts_engine")
                if isinstance(saved_engine, str) and saved_engine.strip():
                    engine = saved_engine.strip()
                saved_voices = config.get("voices")
                saved = saved_voices.get(body.language) if isinstance(saved_voices, dict) else None
                if isinstance(saved, str) and saved.strip():
                    speaker = saved.strip()
    try:
        pace = max(
            0.75,
            min(
                1.35,
                round(float(body.pace if body.pace is not None else vp.get("pace", 1.0)), 2),
            ),
        )
    except (TypeError, ValueError):
        pace = 1.0
    worker_url = request.app.state.settings.voice_worker_url
    try:
        audio, headers = await asyncio.to_thread(
            _fetch_worker_speak,
            worker_url,
            {
                "text": body.text.strip(),
                "language": body.language,
                "speaker": speaker,
                "engine": engine,
                "pace": pace,
                "ambient_sound": body.ambient_sound,
                "ambient_volume": body.ambient_volume,
            },
        )
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        detail = raw_err
        with contextlib.suppress(ValueError):
            detail = str(json.loads(raw_err).get("error") or raw_err)
        # The vendor's own words go to the log; the business reads what it can do about it.
        logger.warning("voice preview failed (%s, %s): %s", engine, err.code, detail[:300])
        raise HTTPException(status_code=502, detail=_preview_problem(detail)) from None
    except urllib.error.URLError as err:
        logger.warning("voice preview could not reach the worker: %s", err.reason)
        raise HTTPException(
            status_code=502, detail="The voice service could not be reached. Try again in a minute."
        ) from None
    return Response(content=audio, media_type="audio/wav", headers=headers)


def _preview_problem(worker_error: str) -> str:
    """Why a voice could not be played, in words for a business: no vendor, model or code."""
    text = worker_error.lower()
    if "ref_audio" in text or "15 second" in text:
        return (
            "This voice cannot speak: the voice service no longer accepts the recording it was "
            "made from. Choose another voice. Until you do, calls use a standard voice."
        )
    if "voice not found" in text:
        return (
            "This voice no longer exists at the voice service. Choose another voice. "
            "Until you do, calls use a standard voice."
        )
    if "in time" in text or "timed out" in text:
        return "The voice took too long to answer. Try again in a minute."
    return "This voice could not be played just now. Try again in a minute, or choose another voice."


@router.get("/escalations")
async def list_escalations(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"escalations": await _store(request).list_escalations(session.tenant_id)}


@router.post("/escalations/{escalation_id}/reply")
async def reply_escalation(
    escalation_id: uuid.UUID,
    body: EscalationReplyBody,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    try:
        res = await _store(request).reply_escalation(
            session.tenant_id,
            escalation_id,
            owner_response_text=body.owner_response_text,
            promote_to_fact_graph=body.promote_to_fact_graph,
            escalation_service=getattr(request.app.state, "escalation_service", None),
            schedule_callback=body.schedule_callback,
            fact_topic=body.fact_topic,
            actor_user_id=session.user_id,
        )
        return cast(dict[str, Any], res)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err


@router.get("/integrations")
async def list_integrations(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"integrations": await _store(request).list_integrations(session.tenant_id)}


def _optional_kms(request: Request) -> Any:
    providers = getattr(request.app.state, "providers", None)
    if providers is None:
        return None
    try:
        return providers.key_management
    except LookupError:
        return None


@router.post("/integrations", status_code=201)
async def connect_integration(
    body: IntegrationConnectBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        kms = _optional_kms(request)
        kms_key_id = getattr(request.app.state.settings, "crm_kms_key_id", None)
        res = await _store(request).upsert_integration(
            session.tenant_id,
            provider=body.provider,
            webhook_secret=body.webhook_secret,
            config=body.config,
            kms=kms if kms_key_id else None,
            kms_key_id=kms_key_id,
        )
        return cast(dict[str, Any], res)
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/integrations/test-trigger")
async def test_integration_trigger(
    body: TestTriggerBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    started = time.perf_counter()
    upper = body.provider.strip().upper()
    try:
        normalized = normalize_crm_payload(upper, body.payload)
    except CrmPayloadError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err

    if body.dry_run:
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "accepted": True,
            "dry_run": True,
            "provider": normalized.provider,
            "phone_e164": normalized.phone_e164,
            "customer_name": normalized.customer_name,
            "call_objective": normalized.call_objective,
            "language_preference": normalized.language_preference,
            "dynamic_session_facts": normalized.dynamic_session_facts,
            "sla_target_seconds": 30,
            "speed_to_lead_latency_ms": latency_ms,
        }

    lead_store = getattr(request.app.state, "lead_store", None)
    if lead_store is None:
        raise HTTPException(status_code=503, detail="lead store unavailable")
    try:
        lead_info = await lead_store.add_lead(
            session.tenant_id,
            {
                "phone": normalized.phone_e164,
                "name": normalized.customer_name,
                "source": normalized.provider.lower(),
                "note": normalized.call_objective[:500],
                "language_preference": normalized.language_preference,
                "dynamic_session_facts": normalized.dynamic_session_facts,
                "agent_id": body.agent_id,
            },
        )
    except LeadRejectedError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    except LeadsNotEnabledError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    latency_ms = int((time.perf_counter() - started) * 1000)
    return {
        "accepted": True,
        "dry_run": False,
        "provider": normalized.provider,
        "lead_id": str(lead_info.get("lead_id") or ""),
        "phone_e164": normalized.phone_e164,
        "customer_name": normalized.customer_name,
        "call_objective": normalized.call_objective,
        "sla_target_seconds": 30,
        "speed_to_lead_latency_ms": latency_ms,
    }


@router.get("/webhooks")
async def list_webhooks(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"webhooks": await _store(request).list_webhooks(session.tenant_id)}


@router.post("/webhooks", status_code=201)
async def create_webhook(body: WebhookCreateBody, request: Request, session: SessionDep) -> dict[str, Any]:
    try:
        await validate_webhook_url_safe(body.url)
    except UnsafeWebhookTargetError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    res = await _store(request).create_webhook(
        session.tenant_id, url=body.url, events=body.events, secret=body.secret
    )
    return cast(dict[str, Any], res)


@router.delete("/webhooks/{endpoint_id}")
async def delete_webhook(endpoint_id: uuid.UUID, request: Request, session: SessionDep) -> dict[str, bool]:
    ok = await _store(request).disable_webhook(session.tenant_id, endpoint_id)
    if not ok:
        raise HTTPException(status_code=404, detail="webhook endpoint not found")
    return {"disabled": True}


@router.get("/api-keys")
async def list_api_keys(request: Request, session: SessionDep) -> dict[str, Any]:
    return {"api_keys": await _store(request).list_api_keys(session.tenant_id)}


@router.post("/api-keys", status_code=201)
async def create_api_key(body: ApiKeyCreateBody, request: Request, session: SessionDep) -> dict[str, Any]:
    if set(body.scopes) - {LEADS_SCOPE} - _UNGRANTED_KEY_SCOPES:
        raise HTTPException(
            status_code=422,
            detail=f"An API key can only send leads, so its only scope is {LEADS_SCOPE}.",
        )
    res = await _store(request).create_api_key(
        session.tenant_id, name=body.name, lead_store=request.app.state.lead_store
    )
    return cast(dict[str, Any], res)


@router.post("/api-keys/{key_id}/revoke")
async def revoke_api_key(key_id: uuid.UUID, request: Request, session: SessionDep) -> dict[str, bool]:
    if not await _store(request).revoke_api_key(session.tenant_id, key_id):
        raise HTTPException(status_code=404, detail="api key not found or already revoked")
    return {"revoked": True}


def _post_worker_json(worker_url: str, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if not worker_url.startswith(("http://", "https://")):
        raise ValueError("invalid voice worker URL scheme")
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 - scheme validated above (http/https only)
        f"{worker_url.rstrip('/')}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as resp:  # noqa: S310 - internal worker URL
        raw = resp.read().decode("utf-8", errors="replace")
        return int(resp.status), cast(dict[str, Any], json.loads(raw))


@router.post("/playground/call")
async def start_playground_call(
    body: PlaygroundCallBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    store = _store(request)
    profile = await store.get_session_profile(session.tenant_id, session.user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="business account not found")
    if profile.get("active_fact_version") is None:
        raise HTTPException(
            status_code=409,
            detail="Activate your Business & Facts in Step 1 before starting a Playground call.",
        )
    worker_url = request.app.state.settings.voice_worker_url
    payload: dict[str, Any] = {
        "tenant": profile["slug"],
        "use_plan_profile": True,
        "meter_billing": False,
    }
    if body.agent_id is not None:
        payload["agent_id"] = str(body.agent_id)
    try:
        _, result = await asyncio.to_thread(_post_worker_json, worker_url, "/call/start", payload)
        return result
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        detail = raw_err
        with contextlib.suppress(ValueError):
            detail = str(json.loads(raw_err).get("error") or raw_err)
        raise HTTPException(status_code=err.code if 400 <= err.code < 500 else 502, detail=detail) from None
    except urllib.error.URLError as err:
        raise HTTPException(status_code=502, detail=f"voice worker unavailable: {err.reason}") from None


@router.post("/playground/ask")
async def playground_ask(body: PlaygroundAskBody, request: Request, session: SessionDep) -> dict[str, Any]:
    store = _store(request)
    profile = await store.get_session_profile(session.tenant_id, session.user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="business account not found")
    if profile.get("active_fact_version") is None:
        raise HTTPException(
            status_code=409,
            detail="Activate your Business & Facts in Step 1 before testing in Playground.",
        )
    vp = dict(profile.get("plan", {}).get("voice_profile") or {})
    llm_model = str(vp.get("llm_model") or "gemini-3.5-flash")
    worker_url = request.app.state.settings.voice_worker_url
    payload: dict[str, Any] = {
        "tenant": profile["slug"],
        "text": body.text.strip(),
        "llm_model": llm_model,
        "enforce_agent_language": True,
    }
    if body.language:
        payload["language"] = body.language
    if body.agent_id is not None:
        payload["agent_id"] = str(body.agent_id)
    if body.history:
        payload["history"] = body.history[-24:]
    if body.guardrail_mode:
        payload["guardrail_mode"] = body.guardrail_mode
    try:
        _, result = await asyncio.to_thread(_post_worker_json, worker_url, "/lab/ask", payload)
        return result
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        detail = raw_err
        with contextlib.suppress(ValueError):
            detail = str(json.loads(raw_err).get("error") or raw_err)
        raise HTTPException(status_code=err.code if 400 <= err.code < 500 else 502, detail=detail) from None
    except urllib.error.URLError as err:
        raise HTTPException(status_code=502, detail=f"voice worker unavailable: {err.reason}") from None


@router.get("/numbers")
async def list_numbers(request: Request, session: SessionDep) -> dict[str, Any]:
    overview = await _store(request).get_telephony_overview(session.tenant_id)
    return {
        "numbers": overview["assigned_numbers"],
        **overview,
    }


@router.post("/numbers/claim", status_code=201)
async def claim_pool_number(body: ClaimNumberBody, request: Request, session: SessionDep) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).claim_pool_number(
                session.tenant_id, body.number_id, agent_id=body.agent_id
            ),
        )
    except LookupError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.patch("/numbers/{number_id}")
async def update_number_agent(
    number_id: uuid.UUID,
    body: UpdateNumberAgentBody,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    try:
        updated = await _store(request).update_number_agent(
            session.tenant_id, number_id, agent_id=body.agent_id
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    if updated is None:
        raise HTTPException(status_code=404, detail="number not found")
    return cast(dict[str, Any], updated)


@router.post("/numbers/{number_id}/release")
async def release_number(number_id: uuid.UUID, request: Request, session: SessionDep) -> dict[str, bool]:
    released = await _store(request).release_number(session.tenant_id, number_id)
    if not released:
        raise HTTPException(status_code=404, detail="number not found")
    return {"released": True}


@router.get("/numbers/forwarding-status")
async def get_forwarding_status(request: Request, session: SessionDep) -> dict[str, Any]:
    return cast(dict[str, Any], await _store(request).get_forwarding_diagnostics(session.tenant_id))


@router.post("/numbers/forwarding")
async def configure_forwarding(
    body: ForwardingConfigBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).update_forwarding_config(
                session.tenant_id,
                carrier_operator=body.carrier_operator,
                forwarding_setup_method=body.forwarding_setup_method,
                agent_id=body.agent_id,
            ),
        )
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/numbers/byoc", status_code=201)
async def register_byoc_number(
    body: ByocRegisterBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    try:
        return cast(
            dict[str, Any],
            await _store(request).register_byoc_number(
                session.tenant_id,
                e164_number=body.e164_number,
                provider=body.provider,
                telecom_circle=body.telecom_circle,
                sip_address=body.sip_address,
                auth_username=body.auth_username,
                direction=body.direction,
                agent_id=body.agent_id,
            ),
        )
    except (LeadRejectedError, ValueError) as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.get("/billing")
async def get_billing(request: Request, session: SessionDep) -> dict[str, Any]:
    return cast(dict[str, Any], await _store(request).get_billing_summary(session.tenant_id))


@router.post("/billing/topup-order", status_code=201)
async def create_topup_order(body: TopupOrderBody, request: Request, session: SessionDep) -> dict[str, Any]:
    providers = getattr(request.app.state, "providers", None)
    if providers is None:
        raise HTTPException(status_code=503, detail="payments provider unavailable")
    try:
        payments = providers.payments
    except LookupError as err:
        raise HTTPException(
            status_code=503,
            detail=(
                "payments port not enabled; configure PROVIDER_PAYMENTS and remove GATEWAY_VENDOR_PORTS=none"
            ),
        ) from err
    res = await _store(request).create_topup_order(
        session.tenant_id, amount_paise=body.amount_paise, payments=payments
    )
    return cast(dict[str, Any], res)


@router.post("/onboarding/quick-setup", status_code=201)
async def quick_setup_employee(
    body: QuickSetupRequest, request: Request, session: SessionDep
) -> dict[str, Any]:
    payload = body.model_dump()
    # The new employee starts with a voice from the plan's list, of the gender asked for.
    cards, voice_profile, _ = await _plan_voice_cards(request, session, await _worker_lab_options(request))
    payload["voice_choice"] = default_voice_choice(
        cards, voice_profile, gender=body.gender, primary_language=body.primary_language
    )
    try:
        return cast(
            dict[str, Any],
            await _store(request).quick_setup_employee(session.tenant_id, payload),
        )
    except FactGraphBuildError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/compliance/kyc")
async def submit_kyc(body: KycSubmitRequest, request: Request, session: SessionDep) -> dict[str, Any]:
    if not body.acceptable_use_accepted:
        raise HTTPException(
            status_code=422, detail="Please accept the Acceptable Use Policy before submitting."
        )
    try:
        return cast(
            dict[str, Any],
            await _store(request).submit_kyc_request(
                session.tenant_id,
                session.user_id,
                entity_type=body.entity_type,
                legal_business_name=body.legal_business_name,
                tax_id=body.tax_id,
                dlt_entity_id=body.dlt_entity_id,
            ),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err


@router.post("/playground/call-owner")
async def call_owner_playground(
    body: PlaygroundCallBody, request: Request, session: SessionDep
) -> dict[str, Any]:
    store = _store(request)
    profile = await store.get_session_profile(session.tenant_id, session.user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="business account not found")
    if profile.get("active_fact_version") is None:
        raise HTTPException(
            status_code=409,
            detail="Complete your AI employee setup before placing a test phone call.",
        )
    readiness_fn = getattr(store, "get_knowledge_readiness", None)
    if callable(readiness_fn):
        readiness = await readiness_fn(session.tenant_id)
        if isinstance(readiness, dict) and not readiness.get("ready"):
            missing = ", ".join(readiness.get("missing_required") or [])
            raise HTTPException(
                status_code=409,
                detail=(
                    "Complete your Business Knowledge before placing your first phone call: "
                    f"missing {missing}."
                ),
            )
    has_verified_number = (
        profile.get("kyc_status") == "VERIFIED"
        or bool(profile.get("forwarding_verified"))
        or bool(profile.get("a2p_declaration_ref"))
    )
    if not has_verified_number:
        raise HTTPException(
            status_code=403,
            detail=(
                "Verify business KYC or call forwarding before dialing your mobile. "
                "Use free Browser Rehearsal in the meantime."
            ),
        )
    billing_mode = str((profile.get("plan") or {}).get("billing_mode") or "PREPAID_WALLET")
    wallet_paise = int(profile.get("wallet_balance_paise") or 0)
    if billing_mode == "PREPAID_WALLET" and wallet_paise < 300:
        raise HTTPException(
            status_code=402,
            detail="Add credits to place a test phone call, or use free Browser Rehearsal.",
        )
    worker_url = request.app.state.settings.voice_worker_url
    payload: dict[str, Any] = {
        "tenant": profile["slug"],
        "meter_billing": True,
        "ring_timeout_seconds": 18,
    }
    if body.agent_id is not None:
        payload["agent_id"] = str(body.agent_id)
    try:
        _, result = await asyncio.to_thread(_post_worker_json, worker_url, "/call/owner", payload)
        return result
    except urllib.error.HTTPError as err:
        raw_err = err.read().decode("utf-8", errors="replace")
        detail = raw_err
        with contextlib.suppress(ValueError):
            detail = str(json.loads(raw_err).get("error") or raw_err)
        raise HTTPException(status_code=err.code if 400 <= err.code < 500 else 502, detail=detail) from None
    except urllib.error.URLError as err:
        raise HTTPException(status_code=502, detail=f"voice worker unavailable: {err.reason}") from None


@router.post("/agents/{agent_id}/test-tool")
async def test_live_tool_connector(
    agent_id: uuid.UUID,
    body: LiveToolTestRequest,
    request: Request,
    session: SessionDep,
) -> dict[str, Any]:
    try:
        await validate_webhook_url_safe(body.endpoint_url)
    except UnsafeWebhookTargetError as err:
        raise HTTPException(status_code=422, detail=str(err)) from err
    has_creds = bool(
        (body.auth_token and body.auth_token.strip()) or (body.hmac_secret and body.hmac_secret.strip())
    )
    if has_creds and urllib.parse.urlsplit(body.endpoint_url.strip()).scheme.lower() != "https":
        raise HTTPException(
            status_code=422,
            detail="HTTPS is required when testing a connector with bearer tokens or HMAC secrets.",
        )
    agent = await _store(request).get_agent(session.tenant_id, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="agent not found")
    return await asyncio.to_thread(_run_live_tool_test, body)
