"""Prometheus /metrics exposition endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from ..metrics import CONTEXTD_REGISTRY

router = APIRouter(tags=["ops"])


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Expose Prometheus metrics from dedicated CONTEXTD_REGISTRY."""
    return Response(content=generate_latest(CONTEXTD_REGISTRY), media_type=CONTENT_TYPE_LATEST)
