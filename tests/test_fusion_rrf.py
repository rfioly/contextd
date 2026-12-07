"""Tests for Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

from contextd.core.types import Chunk, ScoredChunk
from contextd.retrieval.fusion import reciprocal_rank_fusion


def _make_chunk(cid: str) -> Chunk:
    return Chunk(
        chunk_id=cid,
        doc_id="d1",
        tenant_id="t1",
        source_path="doc.md",
        chunk_index=0,
        content=f"content {cid}",
        start_char=0,
        end_char=10,
        token_count=4,
    )


def test_rrf_merges_scores_and_breaks_ties_deterministically() -> None:
    c1 = _make_chunk("c1")
    c2 = _make_chunk("c2")
    c3 = _make_chunk("c3")

    sparse = [
        ScoredChunk(chunk=c2, score=5.0, source="sparse", rank=1, stage_scores={"sparse": 5.0}),
        ScoredChunk(chunk=c1, score=3.0, source="sparse", rank=2, stage_scores={"sparse": 3.0}),
    ]
    dense = [
        ScoredChunk(chunk=c1, score=0.9, source="dense", rank=1, stage_scores={"dense": 0.9}),
        ScoredChunk(chunk=c3, score=0.8, source="dense", rank=2, stage_scores={"dense": 0.8}),
    ]
    fused = reciprocal_rank_fusion([sparse, dense], k=60)
    assert [f.chunk.chunk_id for f in fused] == ["c1", "c2", "c3"]
    assert abs(fused[0].score - (1 / 62 + 1 / 61)) < 1e-9
    # c2 and c3 both rank=1/2 in single list -> c2 wins tie only by rank, wait c2 is rank 1
    assert fused[0].stage_scores["sparse"] == 3.0
    assert fused[0].stage_scores["dense"] == 0.9
    assert "rrf" in fused[0].stage_scores


def test_rrf_tie_break_by_chunk_id() -> None:
    ca = _make_chunk("a")
    cb = _make_chunk("b")
    l1 = [ScoredChunk(chunk=cb, score=1.0, source="sparse", rank=1)]
    l2 = [ScoredChunk(chunk=ca, score=1.0, source="dense", rank=1)]
    fused = reciprocal_rank_fusion([l1, l2], k=60)
    assert [f.chunk.chunk_id for f in fused] == ["a", "b"]
