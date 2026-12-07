"""Reciprocal Rank Fusion (RRF) for combining sparse and dense ranked lists."""

from __future__ import annotations

from collections.abc import Sequence

from ..core.types import Chunk, ScoredChunk


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[ScoredChunk]],
    *,
    k: int = 60,
    weights: Sequence[float] | None = None,
    top_k: int | None = None,
) -> list[ScoredChunk]:
    """Merge ranked candidate lists via RRF with deterministic chunk_id tie-breaking."""
    if k < 1:
        raise ValueError("k must be >= 1")
    if weights is not None and len(weights) != len(ranked_lists):
        raise ValueError("weights length must match ranked_lists length")

    scores_by_id: dict[str, float] = {}
    chunk_by_id: dict[str, Chunk] = {}
    stage_scores_by_id: dict[str, dict[str, float]] = {}

    for list_idx, items in enumerate(ranked_lists):
        weight = weights[list_idx] if weights is not None else 1.0
        for fallback_rank, item in enumerate(items, start=1):
            cid = item.chunk.chunk_id
            rank = item.rank if item.rank >= 1 else fallback_rank
            scores_by_id[cid] = scores_by_id.get(cid, 0.0) + weight / (k + rank)
            chunk_by_id[cid] = item.chunk
            merged_stages = stage_scores_by_id.setdefault(cid, {})
            merged_stages.update(item.stage_scores)
            merged_stages.setdefault(item.source, item.score)

    ordered = sorted(scores_by_id.items(), key=lambda pair: (-pair[1], pair[0]))
    if top_k is not None:
        ordered = ordered[: max(0, top_k)]

    fused: list[ScoredChunk] = []
    for idx, (cid, rrf_score) in enumerate(ordered, start=1):
        stages = dict(stage_scores_by_id[cid])
        stages["rrf"] = rrf_score
        fused.append(
            ScoredChunk(
                chunk=chunk_by_id[cid],
                score=rrf_score,
                source="rrf",
                rank=idx,
                stage_scores=stages,
            )
        )
    return fused
