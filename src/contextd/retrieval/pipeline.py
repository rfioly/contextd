"""End-to-end RetrievalPipeline orchestrating sparse, dense, RRF, rerank and packing."""

from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter

from ..core.trace import ensure_trace_id
from ..core.types import (
    RetrievalMode,
    RetrievalTrace,
    ScoredChunk,
    StageCandidateSnapshot,
    TokenStats,
)
from ..packing.packer import ContextPacker, PackResult
from ..protocols.provider import Embedder, Reranker
from ..protocols.store import VectorStore
from .fusion import reciprocal_rank_fusion


def _snapshots(items: list[ScoredChunk]) -> list[StageCandidateSnapshot]:
    return [
        StageCandidateSnapshot(
            chunk_id=item.chunk.chunk_id,
            doc_id=item.chunk.doc_id,
            source_path=item.chunk.source_path,
            score=item.score,
            rank=item.rank,
        )
        for item in items
    ]


class RetrievalPipeline:
    """Orchestrates configurable retrieval stages and produces full RetrievalTrace."""

    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        reranker: Reranker | None = None,
        packer: ContextPacker | None = None,
        *,
        rrf_k: int = 60,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._reranker = reranker
        self._packer = packer or ContextPacker()
        self._rrf_k = rrf_k

    async def retrieve(
        self,
        tenant_id: str,
        query: str,
        *,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        candidate_k: int = 20,
        max_tokens: int = 1500,
        min_score: float | None = None,
        dedup_threshold: float = 0.75,
        prefix_cache_order: bool = True,
        trace_id: str | None = None,
    ) -> tuple[PackResult, RetrievalTrace]:
        """Run configured retrieval pipeline and return (PackResult, RetrievalTrace)."""
        t_total_start = perf_counter()
        timings: dict[str, float] = {}
        active_trace_id = trace_id or ensure_trace_id()

        sparse_hits: list[ScoredChunk] = []
        dense_hits: list[ScoredChunk] = []
        fused_hits: list[ScoredChunk] = []
        reranked_hits: list[ScoredChunk] = []

        if mode in ("bm25_only", "hybrid", "hybrid_rerank"):
            t0 = perf_counter()
            sparse_hits = await self._store.search_sparse(
                tenant_id, query, top_k=max(top_k, candidate_k)
            )
            timings["sparse_ms"] = round((perf_counter() - t0) * 1000, 3)

        if mode in ("dense_only", "hybrid", "hybrid_rerank"):
            t_emb = perf_counter()
            q_vecs = await self._embedder.embed([query])
            timings["embed_ms"] = round((perf_counter() - t_emb) * 1000, 3)
            t_den = perf_counter()
            if q_vecs:
                dense_hits = await self._store.search_dense(
                    tenant_id, q_vecs[0], top_k=max(top_k, candidate_k)
                )
            timings["dense_ms"] = round((perf_counter() - t_den) * 1000, 3)

        if mode == "bm25_only":
            stage_candidates = sparse_hits[:top_k]
        elif mode == "dense_only":
            stage_candidates = dense_hits[:top_k]
        else:
            t_fus = perf_counter()
            fused_hits = reciprocal_rank_fusion(
                [sparse_hits, dense_hits],
                k=self._rrf_k,
                top_k=max(top_k, candidate_k),
            )
            timings["fusion_ms"] = round((perf_counter() - t_fus) * 1000, 3)
            if mode == "hybrid" or self._reranker is None:
                stage_candidates = fused_hits[:top_k]
            else:
                t_rr = perf_counter()
                rerank_pool = fused_hits[: max(top_k * 3, candidate_k)]
                if rerank_pool:
                    docs = [item.chunk.content for item in rerank_pool]
                    rr_pairs = await self._reranker.rerank(query, docs, top_n=top_k)
                    for rank_idx, (orig_idx, rr_score) in enumerate(rr_pairs, start=1):
                        base = rerank_pool[orig_idx]
                        merged = dict(base.stage_scores)
                        merged["rerank"] = rr_score
                        reranked_hits.append(
                            ScoredChunk(
                                chunk=base.chunk,
                                score=rr_score,
                                source="rerank",
                                rank=rank_idx,
                                stage_scores=merged,
                            )
                        )
                timings["rerank_ms"] = round((perf_counter() - t_rr) * 1000, 3)
                stage_candidates = reranked_hits

        t_pack = perf_counter()
        pack_res = self._packer.pack(
            stage_candidates,
            max_tokens=max_tokens,
            min_score=min_score,
            dedup_threshold=dedup_threshold,
            prefix_cache_order=prefix_cache_order,
        )
        timings["pack_ms"] = round((perf_counter() - t_pack) * 1000, 3)
        timings["total_ms"] = round((perf_counter() - t_total_start) * 1000, 3)

        token_stats = TokenStats(
            candidate_tokens_total=pack_res.candidate_tokens_total,
            packed_tokens_total=pack_res.packed_tokens_total,
            saved_tokens=pack_res.saved_tokens,
            compression_ratio=pack_res.compression_ratio,
        )
        trace = RetrievalTrace(
            trace_id=active_trace_id,
            tenant_id=tenant_id,
            ts_utc=datetime.now(UTC).isoformat(),
            query=query,
            mode=mode,
            top_k=top_k,
            max_tokens=max_tokens,
            sparse_candidates=_snapshots(sparse_hits),
            dense_candidates=_snapshots(dense_hits),
            fused_candidates=_snapshots(fused_hits),
            reranked_candidates=_snapshots(reranked_hits),
            packed_chunks=pack_res.packed_chunks,
            dropped_chunks=pack_res.dropped_chunks,
            stage_timings_ms=timings,
            token_stats=token_stats,
        )
        return pack_res, trace
