"""Deterministic 4-layer funnel diagnostic analyzer and IR metric calculator."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Literal

from ..core.trace import new_trace_id
from ..core.types import Chunk, RetrievalMode, RetrievalTrace
from ..protocols.store import VectorStore
from ..retrieval.pipeline import RetrievalPipeline
from .models import (
    DiagnosticReport,
    DiagnosticStage,
    EvalSample,
    GroundTruthSpan,
    SampleDiagnosis,
)

_ALL_STAGES: tuple[DiagnosticStage, ...] = (
    "ok",
    "chunk_miss",
    "recall_miss",
    "rerank_drop",
    "budget_drop",
)


def _normalize_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def chunk_matches_span(chunk: Chunk, span: GroundTruthSpan) -> bool:
    """Return True if chunk belongs to span.file_path and contains normalized verbatim_quote."""
    if chunk.source_path != span.file_path:
        return False
    norm_quote = _normalize_ws(span.verbatim_quote)
    if not norm_quote:
        return False
    return norm_quote in _normalize_ws(chunk.content)


def _covered_spans(chunks: Sequence[Chunk], spans: Sequence[GroundTruthSpan]) -> set[int]:
    covered: set[int] = set()
    for idx, span in enumerate(spans):
        if any(chunk_matches_span(chunk, span) for chunk in chunks):
            covered.add(idx)
    return covered


def _compute_ndcg_at_k(
    ranked_chunks: Sequence[Chunk],
    spans: Sequence[GroundTruthSpan],
    k: int = 10,
) -> float:
    """Compute deduplicated binary NDCG@k clamped to [0.0, 1.0]."""
    if not spans:
        return 0.0
    seen_spans: set[int] = set()
    dcg = 0.0
    for rank_idx, chunk in enumerate(ranked_chunks[:k], start=1):
        matched_new = False
        for s_idx, span in enumerate(spans):
            if s_idx not in seen_spans and chunk_matches_span(chunk, span):
                seen_spans.add(s_idx)
                matched_new = True
        if matched_new:
            dcg += 1.0 / math.log2(rank_idx + 1)
    ideal_hits = min(len(spans), k)
    idcg = sum(1.0 / math.log2(i + 1) for i in range(1, ideal_hits + 1))
    if idcg <= 0.0:
        return 0.0
    return min(1.0, dcg / idcg)


def diagnose_sample(
    sample: EvalSample,
    all_chunks: Sequence[Chunk],
    trace: RetrievalTrace,
) -> SampleDiagnosis:
    """Classify a single sample into ok or one of the 4 deterministic failure stages."""
    chunk_map: dict[str, Chunk] = {c.chunk_id: c for c in all_chunks}
    spans = sample.expected_spans
    n_spans = len(spans)

    def _chunks_from_snaps(snaps: Sequence[object]) -> list[Chunk]:
        out: list[Chunk] = []
        for snap in snaps:
            cid = getattr(snap, "chunk_id", "")
            ch = chunk_map.get(cid)
            if ch is not None:
                out.append(ch)
        return out

    sparse_chunks = _chunks_from_snaps(trace.sparse_candidates)
    dense_chunks = _chunks_from_snaps(trace.dense_candidates)
    fused_chunks = _chunks_from_snaps(trace.fused_candidates)
    rerank_chunks = _chunks_from_snaps(trace.reranked_candidates)
    packed_chunks = [p.chunk for p in trace.packed_chunks]
    dropped_chunks = [
        chunk_map[d.chunk_id] for d in trace.dropped_chunks if d.chunk_id in chunk_map
    ]
    packer_input_chunks = packed_chunks + dropped_chunks

    bm25_hit = len(_covered_spans(sparse_chunks, spans)) == n_spans
    dense_hit = len(_covered_spans(dense_chunks, spans)) == n_spans
    rrf_hit = len(_covered_spans(fused_chunks, spans)) == n_spans
    rerank_hit = len(_covered_spans(rerank_chunks, spans)) == n_spans
    packed_hit = len(_covered_spans(packed_chunks, spans)) == n_spans

    # Rank of first matching chunk in final pre-pack ranking
    if trace.mode == "bm25_only":
        ranked_for_ir = sparse_chunks
        recall_pool = sparse_chunks
    elif trace.mode == "dense_only":
        ranked_for_ir = dense_chunks
        recall_pool = dense_chunks
    elif trace.mode == "hybrid":
        ranked_for_ir = fused_chunks
        recall_pool = sparse_chunks + dense_chunks
    else:
        ranked_for_ir = rerank_chunks if rerank_chunks else fused_chunks
        recall_pool = sparse_chunks + dense_chunks

    first_hit_rank: int | None = None
    for idx, ch in enumerate(ranked_for_ir, start=1):
        if any(chunk_matches_span(ch, sp) for sp in spans):
            first_hit_rank = idx
            break

    # 4-layer deterministic funnel
    dropped_reason = None
    if len(_covered_spans(all_chunks, spans)) < n_spans:
        stage: DiagnosticStage = "chunk_miss"
        detail = "Expected ground-truth span missing or split across indexed chunks."
    elif len(_covered_spans(recall_pool, spans)) < n_spans:
        stage = "recall_miss"
        detail = (
            f"Span present in index but missed by coarse recall "
            f"(bm25={bm25_hit}, dense={dense_hit})."
        )
    elif len(_covered_spans(packer_input_chunks, spans)) < n_spans:
        stage = "rerank_drop"
        detail = "Span recalled in coarse pool but dropped before ContextPacker window."
    elif not packed_hit:
        stage = "budget_drop"
        for d in trace.dropped_chunks:
            dropped_ch = chunk_map.get(d.chunk_id)
            if dropped_ch is not None and any(chunk_matches_span(dropped_ch, sp) for sp in spans):
                dropped_reason = d.reason
                break
        detail = f"Span entered ContextPacker but dropped (reason={dropped_reason})."
    else:
        stage = "ok"
        detail = f"Span packed successfully (first_hit_rank={first_hit_rank})."

    return SampleDiagnosis(
        sample_id=sample.sample_id,
        query=sample.query,
        split=sample.split,
        stage=stage,
        detail=detail,
        bm25_hit=bm25_hit,
        dense_hit=dense_hit,
        rrf_hit=rrf_hit,
        rerank_hit=rerank_hit,
        packed_hit=packed_hit,
        first_hit_rank=first_hit_rank,
        dropped_reason=dropped_reason,
        trace_id=trace.trace_id,
    )


def build_report(
    *,
    dataset_name: str,
    split: Literal["dev", "test", "all"],
    mode: RetrievalMode,
    top_k: int,
    max_tokens: int,
    samples: Sequence[EvalSample],
    all_chunks: Sequence[Chunk],
    traces: Sequence[RetrievalTrace],
) -> DiagnosticReport:
    """Compute aggregated IR metrics and stage breakdown across samples."""
    if len(samples) != len(traces):
        raise ValueError("samples and traces lengths must match")

    chunk_map: dict[str, Chunk] = {c.chunk_id: c for c in all_chunks}
    diagnoses: list[SampleDiagnosis] = []
    breakdown: dict[DiagnosticStage, int] = {st: 0 for st in _ALL_STAGES}

    r5_sum = 0.0
    r10_sum = 0.0
    mrr_sum = 0.0
    ndcg_sum = 0.0
    pack_hits = 0
    total_ms_sum = 0.0
    packed_tok_sum = 0

    for sample, trace in zip(samples, traces, strict=True):
        diag = diagnose_sample(sample, all_chunks, trace)
        diagnoses.append(diag)
        breakdown[diag.stage] += 1
        if diag.packed_hit:
            pack_hits += 1

        if trace.mode == "bm25_only":
            snaps = trace.sparse_candidates
        elif trace.mode == "dense_only":
            snaps = trace.dense_candidates
        elif trace.mode == "hybrid":
            snaps = trace.fused_candidates
        else:
            snaps = trace.reranked_candidates or trace.fused_candidates
        ranked_chunks = [chunk_map[s.chunk_id] for s in snaps if s.chunk_id in chunk_map]

        n_spans = len(sample.expected_spans)
        r5_sum += len(_covered_spans(ranked_chunks[:5], sample.expected_spans)) / n_spans
        r10_sum += len(_covered_spans(ranked_chunks[:10], sample.expected_spans)) / n_spans
        if diag.first_hit_rank is not None:
            mrr_sum += 1.0 / diag.first_hit_rank
        ndcg_sum += _compute_ndcg_at_k(ranked_chunks, sample.expected_spans, k=10)
        total_ms_sum += float(trace.stage_timings_ms.get("total_ms", 0.0))
        packed_tok_sum += trace.token_stats.packed_tokens_total

    n = max(1, len(samples))
    return DiagnosticReport(
        dataset_name=dataset_name,
        split=split,
        mode=mode,
        top_k=top_k,
        max_tokens=max_tokens,
        total_samples=len(samples),
        recall_at_5=round(r5_sum / n, 4),
        recall_at_10=round(r10_sum / n, 4),
        mrr=round(mrr_sum / n, 4),
        ndcg_at_10=round(ndcg_sum / n, 4),
        pack_hit_rate=round(pack_hits / n, 4) if samples else 0.0,
        stage_breakdown=breakdown,
        avg_total_ms=round(total_ms_sum / n, 3) if samples else 0.0,
        avg_packed_tokens=round(packed_tok_sum / n, 2) if samples else 0.0,
        samples=diagnoses,
    )


class DiagnosticAnalyzer:
    """Runs RetrievalPipeline over EvalSample list and builds DiagnosticReport."""

    async def evaluate(
        self,
        pipeline: RetrievalPipeline,
        store: VectorStore,
        tenant_id: str,
        samples: Sequence[EvalSample],
        *,
        dataset_name: str = "custom",
        split: Literal["dev", "test", "all"] = "test",
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        candidate_k: int = 20,
        max_tokens: int = 1500,
        dedup_threshold: float = 0.75,
        min_score: float | None = None,
    ) -> tuple[DiagnosticReport, list[RetrievalTrace]]:
        all_chunks = await store.list_chunks(tenant_id)
        traces: list[RetrievalTrace] = []
        for sample in samples:
            _, trace = await pipeline.retrieve(
                tenant_id,
                sample.query,
                mode=mode,
                top_k=top_k,
                candidate_k=candidate_k,
                max_tokens=max_tokens,
                min_score=min_score,
                dedup_threshold=dedup_threshold,
                trace_id=new_trace_id(),
            )
            traces.append(trace)

        report = build_report(
            dataset_name=dataset_name,
            split=split,
            mode=mode,
            top_k=top_k,
            max_tokens=max_tokens,
            samples=samples,
            all_chunks=all_chunks,
            traces=traces,
        )
        return report, traces
