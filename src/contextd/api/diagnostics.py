"""Tenant-scoped diagnostic evaluation and report persistence endpoints."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import and_, or_, select

from ..config import Settings
from ..db import get_sessionmaker
from ..deps import CurrentTenant, Db
from ..diagnostics.analyzer import DiagnosticAnalyzer
from ..diagnostics.models import DiagnosticReport
from ..models import DiagnosticReportRow
from ..protocols.provider import Embedder, Reranker
from ..retrieval.pipeline import RetrievalPipeline
from ..schemas import (
    DiagnosticReportPage,
    DiagnosticReportSummary,
    DiagnosticRunRequest,
    DiagnosticRunResponse,
    decode_cursor,
    encode_cursor,
)
from ..stores.pg_store import PostgresVectorStore

router = APIRouter(prefix="/v1/diagnostics", tags=["diagnostics"])


@router.post("/run", response_model=DiagnosticRunResponse, status_code=201)
async def run_diagnostics(
    payload: DiagnosticRunRequest,
    request: Request,
    tenant: CurrentTenant,
) -> DiagnosticRunResponse:
    """Evaluate samples against tenant index, persist report and return diagnosis."""
    settings: Settings = request.app.state.settings
    store: PostgresVectorStore = request.app.state.vector_store
    embedder: Embedder = request.app.state.embedder
    reranker: Reranker = request.app.state.reranker

    pipeline = RetrievalPipeline(store, embedder, reranker, rrf_k=settings.rrf_k)
    analyzer = DiagnosticAnalyzer()
    report, _ = await analyzer.evaluate(
        pipeline,
        store,
        str(tenant.id),
        payload.samples,
        dataset_name=payload.dataset_name,
        split=payload.split,
        mode=payload.mode,
        top_k=payload.top_k,
        candidate_k=payload.candidate_k,
        max_tokens=payload.max_tokens,
        dedup_threshold=payload.dedup_threshold,
    )
    row_id = uuid.uuid4()
    async with get_sessionmaker()() as db:
        db.add(
            DiagnosticReportRow(
                id=row_id,
                tenant_id=tenant.id,
                dataset_name=report.dataset_name,
                split=report.split,
                mode=report.mode,
                total_samples=report.total_samples,
                pack_hit_rate=report.pack_hit_rate,
                payload=report.model_dump(mode="json"),
                created_at=datetime.now(UTC),
            )
        )
        await db.commit()
    return DiagnosticRunResponse(report_id=row_id, report=report)


@router.get("/reports", response_model=DiagnosticReportPage)
async def list_diagnostic_reports(
    tenant: CurrentTenant,
    db: Db,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> DiagnosticReportPage:
    """List persisted diagnostic reports for the authenticated tenant."""
    stmt = select(DiagnosticReportRow).where(DiagnosticReportRow.tenant_id == tenant.id)
    if cursor is not None:
        c_ts, c_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                DiagnosticReportRow.created_at < c_ts,
                and_(DiagnosticReportRow.created_at == c_ts, DiagnosticReportRow.id < c_id),
            )
        )
    stmt = stmt.order_by(
        DiagnosticReportRow.created_at.desc(), DiagnosticReportRow.id.desc()
    ).limit(limit + 1)
    rows = list((await db.scalars(stmt)).all())
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = (
        encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
        if has_more and page_rows
        else None
    )
    return DiagnosticReportPage(
        items=[
            DiagnosticReportSummary(
                report_id=r.id,
                dataset_name=r.dataset_name,
                split=r.split,
                mode=r.mode,
                total_samples=r.total_samples,
                pack_hit_rate=r.pack_hit_rate,
                created_at=r.created_at,
            )
            for r in page_rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/reports/{report_id}", response_model=DiagnosticReport)
async def get_diagnostic_report(
    report_id: uuid.UUID,
    tenant: CurrentTenant,
    db: Db,
) -> DiagnosticReport:
    """Fetch full DiagnosticReport by ID scoped to authenticated tenant."""
    row = await db.scalar(
        select(DiagnosticReportRow).where(
            DiagnosticReportRow.id == report_id,
            DiagnosticReportRow.tenant_id == tenant.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Diagnostic report not found")
    return DiagnosticReport.model_validate(row.payload)
