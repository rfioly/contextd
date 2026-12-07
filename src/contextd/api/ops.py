"""Health and readiness probe endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..config import Settings
from ..db import probe_db

router = APIRouter(tags=["ops"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Readiness probe verifying database connectivity."""
    settings: Settings = request.app.state.settings
    ok, detail = await probe_db(budget=settings.readyz_budget)
    status_code = 200 if ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if ok else "degraded",
            "checks": {"database": {"ok": ok, "detail": detail}},
        },
    )
