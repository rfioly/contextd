"""Frozen domain models shared across chunking, storage, retrieval and diagnostics."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

DroppedReason = Literal["duplicate", "budget_exceeded", "below_score_threshold"]
RetrievalMode = Literal["bm25_only", "dense_only", "hybrid", "hybrid_rerank"]
ScoreSource = Literal["sparse", "dense", "rrf", "rerank"]


class DocumentInput(BaseModel):
    """Input document payload before chunking."""

    model_config = ConfigDict(frozen=True)

    tenant_id: str = Field(min_length=1)
    source_path: str = Field(min_length=1)
    content: str
    doc_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class Chunk(BaseModel):
    """Atomic indexed chunk with exact character offsets into source content."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    source_path: str = Field(min_length=1)
    chunk_index: int = Field(ge=0)
    heading_path: tuple[str, ...] = ()
    content: str = Field(min_length=1)
    start_char: int = Field(ge=0)
    end_char: int = Field(gt=0)
    token_count: int = Field(ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScoredChunk(BaseModel):
    """Candidate chunk with stage score breakdown."""

    model_config = ConfigDict(frozen=True)

    chunk: Chunk
    score: float
    source: ScoreSource
    rank: int = Field(ge=1)
    stage_scores: dict[str, float] = Field(default_factory=dict)


class PackedChunk(BaseModel):
    """Chunk selected by ContextPacker for final prompt assembly."""

    model_config = ConfigDict(frozen=True)

    chunk: Chunk
    rank: int = Field(ge=1)
    score: float
    citation: str
    stage_scores: dict[str, float] = Field(default_factory=dict)


class DroppedChunk(BaseModel):
    """Candidate chunk dropped during ContextPacker filtering or budgeting."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str
    doc_id: str
    source_path: str
    heading_path: tuple[str, ...] = ()
    score: float
    token_count: int = Field(ge=1)
    reason: DroppedReason


class StageCandidateSnapshot(BaseModel):
    """Compact candidate snapshot recorded inside RetrievalTrace."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str
    doc_id: str
    source_path: str
    score: float
    rank: int = Field(ge=1)


class TokenStats(BaseModel):
    """Token accounting summary for retrieval and context packing."""

    model_config = ConfigDict(frozen=True)

    candidate_tokens_total: int = 0
    packed_tokens_total: int = 0
    saved_tokens: int = 0
    compression_ratio: float = 0.0


class RetrievalTrace(BaseModel):
    """Structured end-to-end trace emitted for every retrieval request."""

    model_config = ConfigDict(frozen=True)

    trace_id: str
    tenant_id: str
    ts_utc: str
    query: str
    mode: RetrievalMode
    top_k: int
    max_tokens: int
    sparse_candidates: list[StageCandidateSnapshot] = Field(default_factory=list)
    dense_candidates: list[StageCandidateSnapshot] = Field(default_factory=list)
    fused_candidates: list[StageCandidateSnapshot] = Field(default_factory=list)
    reranked_candidates: list[StageCandidateSnapshot] = Field(default_factory=list)
    packed_chunks: list[PackedChunk] = Field(default_factory=list)
    dropped_chunks: list[DroppedChunk] = Field(default_factory=list)
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)
    token_stats: TokenStats = Field(default_factory=TokenStats)


def format_chunk_for_retrieval(chunk: Chunk) -> str:
    """Prepend clean heading path (or file stem) without boilerplate path noise."""
    if chunk.heading_path:
        heading = " > ".join(chunk.heading_path)
        first_line = chunk.content.splitlines()[0].lstrip("#").strip() if chunk.content else ""
        if len(chunk.heading_path) == 1 and first_line.lower() == chunk.heading_path[0].lower():
            return chunk.content
        return f"{heading}\n{chunk.content}"
    stem = (
        chunk.source_path.rsplit("/", 1)[-1].rsplit(".", 1)[0].replace("-", " ").replace("_", " ")
    )
    return f"{stem}\n{chunk.content}"
