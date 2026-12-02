"""API gateway entry point.

Run from this directory with: ``uvicorn main:create_app --factory``.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager

from admin_store import AdminStore
from crm_connectors import CrmWebhookService
from customer_store import CustomerStore
from escalation_service import EscalationService
from fastapi import FastAPI, Request, Response
from finops_store import FinOpsStore
from lead_store import LeadStore
from live_logs import install_gateway_log_handler
from outbox_relay import OutboxRelay
from readiness import CHECK_TIMEOUT_SECONDS, DependencyProbe, default_probes
from routes.admin import router as admin_router
from routes.crm import router as crm_router
from routes.customer import router as customer_router
from routes.finops import router as finops_router
from routes.health import router as health_router
from routes.leads import router as leads_router
from settings import Settings, load_settings

from arohha_contracts.provider_gate import API_GATEWAY_APP, resolve_app_providers_or_exit
from arohha_contracts.providers import ProviderPort

# Which of the gateway's vendor ports to resolve at start-up. Unset means all of them, which is
# the rule (ADR-009). A server whose gateway serves no vendor-backed route yet sets it to
# ``none``; a comma-separated list of port names resolves just those. A port left out cannot be
# used, real or stand-in, so this can only narrow what the process is able to reach.
VENDOR_PORTS_VARIABLE = "GATEWAY_VENDOR_PORTS"


def _vendor_ports() -> tuple[ProviderPort, ...] | None:
    raw = os.environ.get(VENDOR_PORTS_VARIABLE, "").strip()
    if not raw:
        return None
    if raw.lower() == "none":
        return ()
    try:
        return tuple(ProviderPort(name.strip().lower()) for name in raw.split(","))
    except ValueError as error:
        raise SystemExit(f"{VENDOR_PORTS_VARIABLE}: {error}") from None


def create_app(
    settings: Settings | None = None,
    probes: Sequence[DependencyProbe] | None = None,
    check_timeout_seconds: float = CHECK_TIMEOUT_SECONDS,
) -> FastAPI:
    """Build the application. A refused provider or invalid settings stop the process here."""
    # The provider gate runs first (ADR-009, SC-117), so a refusal names the mock it refused,
    # and every port this app owns is resolved now rather than on the first call.
    narrowed = _vendor_ports()
    providers = (
        resolve_app_providers_or_exit(API_GATEWAY_APP)
        if narrowed is None
        else resolve_app_providers_or_exit(API_GATEWAY_APP, only=narrowed)
    )
    resolved_settings = settings if settings is not None else load_settings()
    resolved_probes = list(probes) if probes is not None else default_probes(resolved_settings)
    admin_store = (
        AdminStore(
            resolved_settings.platform_database_url.get_secret_value(),
            app_database_url=resolved_settings.database_url.get_secret_value(),
        )
        if resolved_settings.platform_database_url is not None
        else None
    )

    # Leads arrive as the tenant-scoped runtime role, on a pool of their own.
    lead_store = LeadStore(
        resolved_settings.database_url.get_secret_value(),
        resolved_settings.database_pool_max_size,
        redis_cluster_url=resolved_settings.redis_cluster_url.get_secret_value(),
        redis_remap_host=resolved_settings.redis_cluster_remap_host,
    )
    platform_db_str = (
        resolved_settings.platform_database_url.get_secret_value()
        if resolved_settings.platform_database_url is not None
        else None
    )
    escalation_service = EscalationService(
        resolved_settings.database_url.get_secret_value(),
        platform_db_str,
    )
    customer_store = CustomerStore(
        resolved_settings.database_url.get_secret_value(),
        resolved_settings.database_pool_max_size,
        platform_database_url=platform_db_str,
    )
    finops_store = (
        FinOpsStore(platform_db_str, resolved_settings.database_pool_max_size)
        if platform_db_str is not None
        else None
    )
    try:
        kms_provider = providers.key_management
    except LookupError:
        kms_provider = None
    crm_service = CrmWebhookService(
        platform_db_str,
        kms=kms_provider,
    )
    outbox_relay = OutboxRelay(platform_db_str) if platform_db_str is not None else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if outbox_relay is not None:
            await outbox_relay.aclose()
        await crm_service.aclose()
        if finops_store is not None:
            await finops_store.aclose()
        await customer_store.aclose()
        await escalation_service.aclose()
        await lead_store.aclose()
        for probe in resolved_probes:
            await probe.aclose()
        if admin_store is not None:
            await admin_store.aclose()
        await providers.aclose()

    # The interactive docs stay off until there are public API routes to document.
    app = FastAPI(
        title="Arohha API Gateway", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = resolved_settings
    app.state.probes = resolved_probes
    app.state.providers = providers
    app.state.check_timeout_seconds = check_timeout_seconds
    app.state.admin_store = admin_store
    app.state.lead_store = lead_store
    app.state.escalation_service = escalation_service
    app.state.customer_store = customer_store
    app.state.finops_store = finops_store
    app.state.crm_service = crm_service
    app.state.outbox_relay = outbox_relay
    log_buffer = install_gateway_log_handler()
    app.state.log_buffer = log_buffer

    @app.middleware("http")
    async def _record_http_clicks(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            elapsed_ms = max(0, round((time.perf_counter() - started) * 1000))
            log_buffer.record_http(
                request.method,
                request.url.path,
                status_code,
                elapsed_ms,
                query=request.url.query,
            )

    app.include_router(health_router)
    app.include_router(admin_router)
    app.include_router(finops_router)
    app.include_router(customer_router)
    app.include_router(crm_router)
    app.include_router(leads_router)
    return app
