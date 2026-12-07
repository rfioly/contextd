"""Tenant-scoped retrieval trace listing and waterfall detail endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import and_, or_, select

from ..core.types import RetrievalTrace
from ..deps import CurrentTenant, Db
from ..models import RetrievalTraceRow
from ..schemas import TracePage, TraceSummaryOut, decode_cursor, encode_cursor

router = APIRouter(prefix="/v1/traces", tags=["traces"])


@router.get("", response_model=TracePage)
async def list_traces(
    tenant: CurrentTenant,
    db: Db,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> TracePage:
    """List retrieval traces for the authenticated tenant with keyset pagination."""
    stmt = select(RetrievalTraceRow).where(RetrievalTraceRow.tenant_id == tenant.id)
    if cursor is not None:
        c_ts, c_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                RetrievalTraceRow.created_at < c_ts,
                and_(RetrievalTraceRow.created_at == c_ts, RetrievalTraceRow.id < c_id),
            )
        )
    stmt = stmt.order_by(RetrievalTraceRow.created_at.desc(), RetrievalTraceRow.id.desc()).limit(
        limit + 1
    )
    rows = list((await db.scalars(stmt)).all())
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = (
        encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
        if has_more and page_rows
        else None
    )
    return TracePage(
        items=[
            TraceSummaryOut(
                trace_id=r.trace_id,
                query=r.query,
                mode=r.mode,
                total_ms=r.total_ms,
                created_at=r.created_at,
            )
            for r in page_rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/{trace_id}", response_model=RetrievalTrace)
async def get_trace_detail(
    trace_id: str,
    tenant: CurrentTenant,
    db: Db,
) -> RetrievalTrace:
    """Return full retrieval waterfall trace for the authenticated tenant."""
    row = await db.scalar(
        select(RetrievalTraceRow).where(
            RetrievalTraceRow.trace_id == trace_id,
            RetrievalTraceRow.tenant_id == tenant.id,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return RetrievalTrace.model_validate(row.payload)
