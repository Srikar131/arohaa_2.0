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


def create_app(
    settings: Settings | None = None,
    probes: Sequence[DependencyProbe] | None = None,
    check_timeout_seconds: float = CHECK_TIMEOUT_SECONDS,
) -> FastAPI:
    """Build the application. Invalid settings stop the process here, before serving."""
    resolved_settings = settings if settings is not None else load_settings()
    resolved_probes = list(probes) if probes is not None else default_probes(resolved_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for probe in resolved_probes:
            await probe.aclose()

    # The interactive docs stay off until there are public API routes to document.
    app = FastAPI(
        title="Arohha API Gateway", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = resolved_settings
    app.state.probes = resolved_probes
    app.state.check_timeout_seconds = check_timeout_seconds
    app.include_router(health_router)
    return app
