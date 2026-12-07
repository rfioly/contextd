"""Tests for deterministic trace2eval JSONL export."""

from __future__ import annotations

import json
from pathlib import Path

from contextd.core.types import Chunk, PackedChunk, RetrievalTrace, TokenStats
from contextd.tracing.export_trace2eval import (
    export_run_outputs_jsonl,
    export_traces_jsonl,
)


def test_export_trace2eval_byte_deterministic_and_negative_signal(tmp_path: Path) -> None:
    ch = Chunk(
        chunk_id="c1",
        doc_id="d1",
        tenant_id="t1",
        source_path="guide.md",
        chunk_index=0,
        content="FastAPI uses Pydantic models.",
        start_char=0,
        end_char=29,
        token_count=6,
    )
    t_ok = RetrievalTrace(
        trace_id="trace-b",
        tenant_id="t1",
        ts_utc="2026-12-07T01:00:00Z",
        query="pydantic",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=100,
        packed_chunks=[
            PackedChunk(chunk=ch, rank=1, score=0.9, citation="[guide.md]", stage_scores={})
        ],
        stage_timings_ms={"total_ms": 12.5},
        token_stats=TokenStats(candidate_tokens_total=6, packed_tokens_total=6),
    )
    t_empty = RetrievalTrace(
        trace_id="trace-a",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:00Z",
        query="missing",
        mode="bm25_only",
        top_k=5,
        max_tokens=100,
        stage_timings_ms={"total_ms": 2.0},
    )

    out1 = tmp_path / "e1.jsonl"
    out2 = tmp_path / "e2.jsonl"
    outs = tmp_path / "outputs.jsonl"
    assert export_traces_jsonl([t_ok, t_empty], out1) == 2
    assert export_traces_jsonl([t_empty, t_ok], out2) == 2
    assert out1.read_bytes() == out2.read_bytes()

    rows = [json.loads(line) for line in out1.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["id"] == "trace-a"
    assert rows[0]["status"] == "empty"
    assert rows[0]["feedback"] == "negative"
    assert rows[1]["status"] == "ok"

    assert export_run_outputs_jsonl([t_ok, t_empty], outs) == 2
