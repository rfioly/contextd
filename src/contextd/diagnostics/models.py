"""Pydantic v2 models for evaluation samples, 4-layer diagnosis and reports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core.types import DroppedReason, RetrievalMode

DiagnosticStage = Literal["ok", "chunk_miss", "recall_miss", "rerank_drop", "budget_drop"]


class GroundTruthSpan(BaseModel):
    """Exact source span expected to be retrieved for a sample."""

    model_config = ConfigDict(frozen=True)

    file_path: str = Field(min_length=1)
    heading_path: tuple[str, ...] | None = None
    verbatim_quote: str = Field(min_length=1)


class EvalSample(BaseModel):
    """Evaluation sample tied to frozen source spans and dev/test split."""

    model_config = ConfigDict(frozen=True)

    sample_id: str = Field(min_length=1)
    query: str = Field(min_length=1)
    split: Literal["dev", "test"]
    expected_spans: list[GroundTruthSpan] = Field(min_length=1)


class SampleDiagnosis(BaseModel):
    """Per-sample 4-layer funnel diagnosis."""

    model_config = ConfigDict(frozen=True)

    sample_id: str
    query: str
    split: Literal["dev", "test"]
    stage: DiagnosticStage
    detail: str
    bm25_hit: bool
    dense_hit: bool
    rrf_hit: bool
    rerank_hit: bool
    packed_hit: bool
    first_hit_rank: int | None = None
    dropped_reason: DroppedReason | None = None
    trace_id: str


class DiagnosticReport(BaseModel):
    """Aggregated IR metrics and 4-layer failure breakdown."""

    model_config = ConfigDict(frozen=True)

    dataset_name: str
    split: Literal["dev", "test", "all"]
    mode: RetrievalMode
    top_k: int
    max_tokens: int
    total_samples: int
    recall_at_5: float
    recall_at_10: float
    mrr: float
    ndcg_at_10: float
    pack_hit_rate: float
    stage_breakdown: dict[DiagnosticStage, int]
    avg_total_ms: float
    avg_packed_tokens: float
    samples: list[SampleDiagnosis] = Field(default_factory=list)
