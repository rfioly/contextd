"""Pydantic v2 HTTP request/response schemas and keyset cursor helpers."""

from __future__ import annotations

import base64
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .core.types import (
    DroppedChunk,
    PackedChunk,
    RetrievalMode,
    RetrievalTrace,
    TokenStats,
)
from .diagnostics.models import DiagnosticReport, EvalSample


def encode_cursor(created_at: datetime, row_id: uuid.UUID) -> str:
    """Encode (created_at, id) keyset cursor into URL-safe base64."""
    raw = f"{created_at.isoformat()}|{row_id}".encode()
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    """Decode keyset cursor or raise HTTP 422 on malformed input."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
        ts_str, id_str = raw.split("|", 1)
        return datetime.fromisoformat(ts_str), uuid.UUID(id_str)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Invalid cursor") from exc


class DocumentCreateRequest(BaseModel):
    """Payload to ingest or update a Markdown document."""

    source_path: str = Field(min_length=1, max_length=512)
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    max_tokens: int = Field(default=400, ge=32, le=4000)
    overlap_tokens: int = Field(default=40, ge=0, le=500)


class DocumentCreateResponse(BaseModel):
    """Result of document ingestion."""

    doc_id: uuid.UUID
    source_path: str
    chunk_count: int
    skipped: bool


class DocumentOut(BaseModel):
    """Document metadata item in list responses."""

    doc_id: uuid.UUID
    source_path: str
    content_hash: str
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class DocumentPage(BaseModel):
    """Cursor-paginated documents response."""

    items: list[DocumentOut]
    next_cursor: str | None


class ChunkOut(BaseModel):
    """Indexed chunk representation."""

    chunk_id: str
    chunk_index: int
    heading_path: list[str]
    content: str
    start_char: int
    end_char: int
    token_count: int


class DocumentChunksResponse(BaseModel):
    """Chunks belonging to a single document."""

    doc_id: uuid.UUID
    source_path: str
    chunks: list[ChunkOut]


class RetrieveRequest(BaseModel):
    """Payload for POST /v1/retrieve."""

    query: str = Field(min_length=1)
    mode: RetrievalMode = "hybrid_rerank"
    top_k: int = Field(default=5, ge=1, le=50)
    candidate_k: int = Field(default=20, ge=1, le=100)
    max_tokens: int = Field(default=1500, ge=1, le=32000)
    min_score: float | None = None
    dedup_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    prefix_cache_order: bool = True


class RetrieveResponse(BaseModel):
    """Response returned by POST /v1/retrieve."""

    trace_id: str
    mode: RetrievalMode
    context_text: str
    packed_chunks: list[PackedChunk]
    dropped_chunks: list[DroppedChunk]
    stage_timings_ms: dict[str, float]
    token_stats: TokenStats


class TraceSummaryOut(BaseModel):
    """Summary item for GET /v1/traces list."""

    trace_id: str
    query: str
    mode: str
    total_ms: float
    created_at: datetime


class TracePage(BaseModel):
    """Cursor-paginated retrieval traces response."""

    items: list[TraceSummaryOut]
    next_cursor: str | None


TraceDetailOut = RetrievalTrace


class DiagnosticRunRequest(BaseModel):
    """Payload for POST /v1/diagnostics/run."""

    dataset_name: str = Field(default="custom", min_length=1, max_length=128)
    split: Literal["dev", "test", "all"] = "test"
    mode: RetrievalMode = "hybrid_rerank"
    top_k: int = Field(default=5, ge=1, le=50)
    candidate_k: int = Field(default=20, ge=1, le=100)
    max_tokens: int = Field(default=1500, ge=1, le=32000)
    dedup_threshold: float = Field(default=0.75, ge=0.0, le=1.0)
    samples: list[EvalSample] = Field(min_length=1, max_length=200)


class DiagnosticRunResponse(BaseModel):
    """Persisted diagnostic run result."""

    report_id: uuid.UUID
    report: DiagnosticReport


class DiagnosticReportSummary(BaseModel):
    """Summary row for GET /v1/diagnostics/reports."""

    report_id: uuid.UUID
    dataset_name: str
    split: str
    mode: str
    total_samples: int
    pack_hit_rate: float
    created_at: datetime


class DiagnosticReportPage(BaseModel):
    """Cursor-paginated diagnostic reports."""

    items: list[DiagnosticReportSummary]
    next_cursor: str | None
