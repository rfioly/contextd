"""Retrieval API route executing pipeline, persisting traces and recording metrics."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Request

from ..config import Settings
from ..db import get_sessionmaker
from ..deps import CurrentTenant
from ..metrics import (
    context_compression_ratio,
    dropped_chunks_total,
    retrieve_requests_total,
    stage_duration_seconds,
)
from ..models import RetrievalTraceRow
from ..protocols.provider import Embedder, Reranker
from ..retrieval.pipeline import RetrievalPipeline
from ..schemas import RetrieveRequest, RetrieveResponse
from ..stores.pg_store import PostgresVectorStore

router = APIRouter(prefix="/v1", tags=["retrieve"])


@router.post("/retrieve", response_model=RetrieveResponse)
async def retrieve_context(
    payload: RetrieveRequest,
    request: Request,
    tenant: CurrentTenant,
) -> RetrieveResponse:
    """Execute hybrid retrieval + ContextPacker, persist trace and return packed context."""
    settings: Settings = request.app.state.settings
    store: PostgresVectorStore = request.app.state.vector_store
    embedder: Embedder = request.app.state.embedder
    reranker: Reranker = request.app.state.reranker

    pipeline = RetrievalPipeline(store, embedder, reranker, rrf_k=settings.rrf_k)
    trace_id = getattr(request.state, "trace_id", None)
    try:
        pack_res, trace = await pipeline.retrieve(
            str(tenant.id),
            payload.query,
            mode=payload.mode,
            top_k=payload.top_k,
            candidate_k=payload.candidate_k,
            max_tokens=payload.max_tokens,
            min_score=payload.min_score,
            dedup_threshold=payload.dedup_threshold,
            prefix_cache_order=payload.prefix_cache_order,
            trace_id=trace_id,
        )
    except Exception:
        retrieve_requests_total.labels(mode=payload.mode, status="error").inc()
        raise

    async with get_sessionmaker()() as db:
        db.add(
            RetrievalTraceRow(
                id=uuid.uuid4(),
                trace_id=trace.trace_id,
                tenant_id=tenant.id,
                query=trace.query,
                mode=trace.mode,
                payload=trace.model_dump(mode="json"),
                total_ms=float(trace.stage_timings_ms.get("total_ms", 0.0)),
                created_at=datetime.now(UTC),
            )
        )
        await db.commit()

    retrieve_requests_total.labels(mode=payload.mode, status="ok").inc()
    for stage_key, ms_val in trace.stage_timings_ms.items():
        stage_name = stage_key[:-3] if stage_key.endswith("_ms") else stage_key
        stage_duration_seconds.labels(stage=stage_name).observe(ms_val / 1000.0)
    for dropped in pack_res.dropped_chunks:
        dropped_chunks_total.labels(reason=dropped.reason).inc()
    if trace.token_stats.candidate_tokens_total > 0:
        context_compression_ratio.observe(trace.token_stats.compression_ratio)

    return RetrieveResponse(
        trace_id=trace.trace_id,
        mode=trace.mode,
        context_text=pack_res.context_text,
        packed_chunks=pack_res.packed_chunks,
        dropped_chunks=pack_res.dropped_chunks,
        stage_timings_ms=trace.stage_timings_ms,
        token_stats=trace.token_stats,
    )
