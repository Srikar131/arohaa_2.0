"""Liveness and readiness endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from readiness import check_all

router = APIRouter(tags=["health"])


@router.get("/healthz", include_in_schema=False)
async def healthz(request: Request) -> dict[str, Any]:
    """Liveness: the process is up and serving. Touches no dependency."""
    return {
        "status": "ok",
        "service": "api-gateway",
        "environment": request.app.state.settings.app_env,
    }


@router.get("/readyz", include_in_schema=False)
async def readyz(request: Request) -> Response:
    """Readiness: PostgreSQL and the Redis Cluster each answered within their timeout."""
    results = await check_all(request.app.state.probes, request.app.state.check_timeout_seconds)
    ready = all(result.ok for result in results.values())
    return JSONResponse(
        status_code=status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "ready" if ready else "not_ready",
            "checks": {name: result.to_json() for name, result in results.items()},
        },
    )
