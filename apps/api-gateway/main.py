"""API gateway entry point.

Run from this directory with: ``uvicorn main:create_app --factory``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI
from readiness import CHECK_TIMEOUT_SECONDS, DependencyProbe, default_probes
from routes.health import router as health_router
from settings import Settings, load_settings

from arohha_contracts.provider_gate import API_GATEWAY_APP, resolve_app_providers_or_exit


def create_app(
    settings: Settings | None = None,
    probes: Sequence[DependencyProbe] | None = None,
    check_timeout_seconds: float = CHECK_TIMEOUT_SECONDS,
) -> FastAPI:
    """Build the application. A refused provider or invalid settings stop the process here."""
    # The provider gate runs first (ADR-009, SC-117), so a refusal names the mock it refused,
    # and every port this app owns is resolved now rather than on the first call.
    providers = resolve_app_providers_or_exit(API_GATEWAY_APP)
    resolved_settings = settings if settings is not None else load_settings()
    resolved_probes = list(probes) if probes is not None else default_probes(resolved_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for probe in resolved_probes:
            await probe.aclose()
        await providers.aclose()

    # The interactive docs stay off until there are public API routes to document.
    app = FastAPI(
        title="Arohha API Gateway", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = resolved_settings
    app.state.probes = resolved_probes
    app.state.providers = providers
    app.state.check_timeout_seconds = check_timeout_seconds
    app.include_router(health_router)
    return app
