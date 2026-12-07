"""End-to-end tests for RetrievalPipeline, TraceWriter and CLI."""

from __future__ import annotations

from pathlib import Path

from contextd.chunkers.markdown import MarkdownChunker
from contextd.cli import main as cli_main
from contextd.core.types import DocumentInput
from contextd.providers.fake import DeterministicFakeEmbedder, LexicalFakeReranker
from contextd.retrieval.pipeline import RetrievalPipeline
from contextd.stores.sqlite_store import SQLiteStore
from contextd.tracing.writer import TraceWriter


async def test_pipeline_all_modes_and_trace_writer(tmp_path: Path) -> None:
    store = SQLiteStore(":memory:")
    emb = DeterministicFakeEmbedder()
    rr = LexicalFakeReranker()
    chunker = MarkdownChunker()
    try:
        doc = DocumentInput(
            tenant_id="t1",
            source_path="arch.md",
            content=(
                "# Vector Store\n\nPostgreSQL pgvector uses HNSW cosine index.\n\n"
                "# Context Packer\n\nContextPacker enforces max_tokens and deduplicates.\n"
            ),
        )
        chunks = chunker.chunk(doc, max_tokens=25, overlap_tokens=0)
        vecs = await emb.embed([c.content for c in chunks])
        await store.upsert_document(doc, chunks, vecs)

        pipeline = RetrievalPipeline(store, emb, rr)
        trace_file = tmp_path / "traces.jsonl"
        writer = TraceWriter(trace_file)

        for mode in ("bm25_only", "dense_only", "hybrid", "hybrid_rerank"):
            pack_res, trace = await pipeline.retrieve(
                "t1",
                "pgvector HNSW index",
                mode=mode,
                top_k=5,
                max_tokens=200,
            )
            assert pack_res.packed_chunks
            assert "total_ms" in trace.stage_timings_ms
            writer.append(trace)

        loaded = writer.read_all()
        assert len(loaded) == 4
        assert [t.mode for t in loaded] == [
            "bm25_only",
            "dense_only",
            "hybrid",
            "hybrid_rerank",
        ]
    finally:
        await store.close()


def test_cli_ingest_and_query(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "guide.md").write_text(
        "# Auth\n\nUse Bearer tokens for tenant isolation.\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "cli.db"
    trace_path = tmp_path / "cli_trace.jsonl"

    rc1 = cli_main(["ingest", str(docs_dir), "--db", str(db_path), "--provider", "fake"])
    rc2 = cli_main(
        [
            "query",
            "Bearer tenant isolation",
            "--db",
            str(db_path),
            "--provider",
            "fake",
            "--trace-out",
            str(trace_path),
        ]
    )
    assert rc1 == 0
    assert rc2 == 0
    assert len(TraceWriter(trace_path).read_all()) == 1
