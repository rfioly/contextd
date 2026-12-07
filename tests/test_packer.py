"""Tests for ContextPacker budgeting, Jaccard deduplication and drop tracking."""

from __future__ import annotations

from contextd.core.types import Chunk, ScoredChunk
from contextd.packing.packer import ContextPacker, jaccard_similarity


def _scored(cid: str, text: str, score: float, tokens: int, idx: int = 0) -> ScoredChunk:
    chunk = Chunk(
        chunk_id=cid,
        doc_id="d1",
        tenant_id="t1",
        source_path="guide.md",
        chunk_index=idx,
        heading_path=("Guide",),
        content=text,
        start_char=0,
        end_char=len(text),
        token_count=tokens,
    )
    return ScoredChunk(
        chunk=chunk,
        score=score,
        source="rerank",
        rank=1,
        stage_scores={"rerank": score},
    )


def test_jaccard_boundaries() -> None:
    assert jaccard_similarity("", "") == 1.0
    assert jaccard_similarity("a", "") == 0.0
    assert jaccard_similarity("x", "x") == 1.0


def test_packer_all_drop_reasons_and_conservation() -> None:
    c_keep = _scored("c1", "PostgreSQL pgvector HNSW index setup", 0.95, 10, idx=2)
    c_dup = _scored("c2", "PostgreSQL pgvector HNSW index setup guide", 0.90, 10, idx=1)
    c_keep2 = _scored("c3", "FastAPI async lifespan management", 0.85, 8, idx=0)
    c_budget = _scored("c4", "Completely different long section", 0.80, 25, idx=3)
    c_low = _scored("c5", "Low score noise", 0.10, 5, idx=4)

    candidates = [c_keep, c_dup, c_keep2, c_budget, c_low]
    res = ContextPacker().pack(
        candidates,
        max_tokens=20,
        min_score=0.2,
        dedup_threshold=0.75,
        prefix_cache_order=True,
    )

    assert len(res.packed_chunks) + len(res.dropped_chunks) == len(candidates)
    assert res.packed_tokens_total <= 20
    # Prefix-cache order sorts by (source_path, doc_id, chunk_index) -> c3 (idx=0) before c1 (idx=2)
    assert [p.chunk.chunk_id for p in res.packed_chunks] == ["c3", "c1"]

    reasons = {d.chunk_id: d.reason for d in res.dropped_chunks}
    assert reasons == {
        "c2": "duplicate",
        "c4": "budget_exceeded",
        "c5": "below_score_threshold",
    }
    assert "[guide.md | Guide | chars 0.." in res.context_text
