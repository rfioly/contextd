"""FastAPI application factory for contextd."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from . import __version__
from .api import diagnostics, documents, metrics_route, ops, retrieve, traces
from .config import Settings, get_settings
from .core.logging import configure_logging, get_logger
from .core.trace import clear_trace_id, ensure_trace_id, set_trace_id
from .db import dispose_all, get_sessionmaker, init_engine
from .providers.factory import build_providers
from .stores.pg_store import PostgresVectorStore

log = get_logger(__name__)
_TRACE_ID_RE = re.compile(r"[0-9a-fA-F]{32}")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize DB engine, providers and PostgresVectorStore; dispose cleanly on shutdown."""
    settings: Settings = app.state.settings
    configure_logging(settings.log_level, json_output=True)
    init_engine(settings)
    embedder, reranker = build_providers(settings)
    app.state.embedder = embedder
    app.state.reranker = reranker
    app.state.vector_store = PostgresVectorStore(get_sessionmaker())

    if settings.is_dev_salt:
        log.warning("api_key_salt_is_default", hint="Override CONTEXTD_API_KEY_SALT in prod")
    log.info("contextd_started", port=settings.api_port, provider=settings.provider)
    try:
        yield
    finally:
        await dispose_all()
        log.info("contextd_stopped")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create configured FastAPI application instance."""
    cfg = settings or get_settings()
    app = FastAPI(
        title="contextd",
        version=__version__,
        description="Diagnosable hybrid retrieval and context packing engine",
        lifespan=lifespan,
    )
    app.state.settings = cfg

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Trace-Id")
        if incoming and _TRACE_ID_RE.fullmatch(incoming):
            set_trace_id(incoming)
        trace_id = ensure_trace_id()
        request.state.trace_id = trace_id

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(trace_id=trace_id)

        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled_error", path=request.url.path)
            response = JSONResponse(
                status_code=500,
                content={"detail": "internal error", "trace_id": trace_id},
            )
        finally:
            clear_trace_id()
            structlog.contextvars.clear_contextvars()

        response.headers["X-Trace-Id"] = trace_id
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Trace-Id"],
    )

    app.include_router(ops.router)
    app.include_router(metrics_route.router)
    app.include_router(documents.router)
    app.include_router(retrieve.router)
    app.include_router(traces.router)
    app.include_router(diagnostics.router)
    return app


app = create_app()
