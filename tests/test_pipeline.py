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


async def test_pipeline_contextual_rerank_and_unique_traces() -> None:
    from contextd.core.types import format_chunk_for_retrieval

    class _CapturingReranker:
        name = "capturing"

        def __init__(self) -> None:
            self.seen_docs: list[str] = []

        async def rerank(
            self, query: str, docs: list[str], *, top_n: int
        ) -> list[tuple[int, float]]:
            self.seen_docs = list(docs)
            return [(i, float(len(docs) - i)) for i in range(min(top_n, len(docs)))]

    store = SQLiteStore(":memory:")
    emb = DeterministicFakeEmbedder()
    rr = _CapturingReranker()
    chunker = MarkdownChunker()
    try:
        for idx in range(12):
            doc = DocumentInput(
                tenant_id="t1",
                source_path=f"guides/doc_{idx}.md",
                content=f"# Section {idx}\n\nFastAPI guide item {idx} details.",
            )
            chunks = chunker.chunk(doc)
            vecs = await emb.embed([format_chunk_for_retrieval(c) for c in chunks])
            await store.upsert_document(doc, chunks, vecs)

        pipeline = RetrievalPipeline(store, emb, rr)
        from contextd.core.trace import new_trace_id

        pack1, tr1 = await pipeline.retrieve(
            "t1", "FastAPI guide", top_k=5, max_tokens=2000, trace_id=new_trace_id()
        )
        _, tr2 = await pipeline.retrieve(
            "t1", "FastAPI guide", top_k=5, max_tokens=2000, trace_id=new_trace_id()
        )
        assert tr1.trace_id != tr2.trace_id
        assert len(tr1.reranked_candidates) == 10
        assert len(pack1.packed_chunks) <= 5
        assert rr.seen_docs and "Section " in rr.seen_docs[0]
        assert "Source:" not in rr.seen_docs[0]
        assert tr1.packed_chunks[0].stage_scores.get("rrf_prior") is not None
        assert tr1.packed_chunks[0].stage_scores.get("rerank") is not None
    finally:
        await store.close()
