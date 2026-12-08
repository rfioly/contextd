"""End-to-end RetrievalPipeline orchestrating sparse, dense, RRF, rerank and packing."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from time import perf_counter

from ..core.trace import ensure_trace_id
from ..core.types import (
    RetrievalMode,
    RetrievalTrace,
    ScoredChunk,
    StageCandidateSnapshot,
    TokenStats,
    format_chunk_for_retrieval,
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

    async def _run_sparse(
        self,
        tenant_id: str,
        query: str,
        *,
        recall_k: int,
    ) -> tuple[list[ScoredChunk], float]:
        t0 = perf_counter()
        hits = await self._store.search_sparse(tenant_id, query, top_k=recall_k)
        return hits, round((perf_counter() - t0) * 1000, 3)

    async def _run_dense(
        self,
        tenant_id: str,
        query: str,
        *,
        recall_k: int,
    ) -> tuple[list[ScoredChunk], float, float]:
        t_emb = perf_counter()
        q_vecs = await self._embedder.embed([query])
        embed_ms = round((perf_counter() - t_emb) * 1000, 3)
        t_den = perf_counter()
        dense_hits: list[ScoredChunk] = []
        if q_vecs:
            dense_hits = await self._store.search_dense(tenant_id, q_vecs[0], top_k=recall_k)
        dense_ms = round((perf_counter() - t_den) * 1000, 3)
        return dense_hits, embed_ms, dense_ms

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
        recall_k = max(top_k, candidate_k)

        sparse_hits: list[ScoredChunk] = []
        dense_hits: list[ScoredChunk] = []
        fused_hits: list[ScoredChunk] = []
        reranked_hits: list[ScoredChunk] = []

        if mode == "bm25_only":
            sparse_hits, timings["sparse_ms"] = await self._run_sparse(
                tenant_id, query, recall_k=recall_k
            )
            stage_candidates = sparse_hits[:top_k]
        elif mode == "dense_only":
            dense_hits, timings["embed_ms"], timings["dense_ms"] = await self._run_dense(
                tenant_id, query, recall_k=recall_k
            )
            stage_candidates = dense_hits[:top_k]
        else:
            (
                (sparse_hits, timings["sparse_ms"]),
                (
                    dense_hits,
                    timings["embed_ms"],
                    timings["dense_ms"],
                ),
            ) = await asyncio.gather(
                self._run_sparse(tenant_id, query, recall_k=recall_k),
                self._run_dense(tenant_id, query, recall_k=recall_k),
            )
            t_fus = perf_counter()
            fused_hits = reciprocal_rank_fusion(
                [sparse_hits, dense_hits],
                k=self._rrf_k,
                top_k=max(top_k, candidate_k, 25),
            )
            timings["fusion_ms"] = round((perf_counter() - t_fus) * 1000, 3)
            if mode == "hybrid" or self._reranker is None:
                stage_candidates = fused_hits[:top_k]
            else:
                t_rr = perf_counter()
                rerank_pool = fused_hits[: max(top_k * 3, 15)]
                if rerank_pool:
                    docs = [format_chunk_for_retrieval(item.chunk) for item in rerank_pool]
                    rr_pairs = await self._reranker.rerank(query, docs, top_n=len(rerank_pool))
                    blended: list[tuple[float, int, float, float]] = []
                    for orig_idx, rr_score in rr_pairs:
                        rrf_rank = orig_idx + 1
                        rrf_prior = 1.0 / (1.0 + (rrf_rank - 1) / 5.0)
                        blended_score = round(0.4 * rrf_prior + 0.6 * rr_score, 6)
                        blended.append((blended_score, orig_idx, rr_score, round(rrf_prior, 6)))
                    blended.sort(key=lambda item: (-item[0], item[1]))
                    keep_n = min(len(blended), max(top_k, 10))
                    for rank_idx, (b_score, orig_idx, rr_score, rrf_prior) in enumerate(
                        blended[:keep_n], start=1
                    ):
                        base = rerank_pool[orig_idx]
                        merged = dict(base.stage_scores)
                        merged["rerank"] = rr_score
                        merged["rrf_prior"] = rrf_prior
                        reranked_hits.append(
                            ScoredChunk(
                                chunk=base.chunk,
                                score=b_score,
                                source="rerank",
                                rank=rank_idx,
                                stage_scores=merged,
                            )
                        )
                timings["rerank_ms"] = round((perf_counter() - t_rr) * 1000, 3)
                stage_candidates = reranked_hits[:top_k]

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
