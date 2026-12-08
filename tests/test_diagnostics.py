"""Tests for 4-layer deterministic diagnostics, IR metrics and /v1/diagnostics API."""

from __future__ import annotations

import uuid

import httpx
from httpx import ASGITransport
from sqlalchemy import delete

from contextd.config import Settings
from contextd.core.types import (
    Chunk,
    DroppedChunk,
    PackedChunk,
    RetrievalTrace,
    StageCandidateSnapshot,
    TokenStats,
)
from contextd.db import get_sessionmaker
from contextd.deps import hash_api_key
from contextd.diagnostics.analyzer import build_report, diagnose_sample
from contextd.diagnostics.models import EvalSample, GroundTruthSpan
from contextd.main import create_app
from contextd.models import ApiKeyRow, TenantRow


def _mk_chunk(cid: str, path: str, text: str, idx: int = 0) -> Chunk:
    return Chunk(
        chunk_id=cid,
        doc_id="doc1",
        tenant_id="t1",
        source_path=path,
        chunk_index=idx,
        content=text,
        start_char=0,
        end_char=len(text),
        token_count=10,
    )


def _mk_snap(c: Chunk, score: float, rank: int) -> StageCandidateSnapshot:
    return StageCandidateSnapshot(
        chunk_id=c.chunk_id,
        doc_id=c.doc_id,
        source_path=c.source_path,
        score=score,
        rank=rank,
    )


def test_four_layer_diagnostic_funnel_exact_classification() -> None:
    c_ok = _mk_chunk("c_ok", "a.md", "Use CORSMiddleware to enable origins.", 0)
    c_recall = _mk_chunk("c_rec", "b.md", "BackgroundTasks run after returning response.", 1)
    c_rerank = _mk_chunk("c_rr", "c.md", "Header parameters use Header() annotation.", 2)
    c_budget = _mk_chunk("c_bud", "d.md", "Cookie parameters use Cookie() annotation.", 3)
    all_chunks = [c_ok, c_recall, c_rerank, c_budget]

    s_ok = EvalSample(
        sample_id="s_ok",
        query="cors",
        split="test",
        expected_spans=[GroundTruthSpan(file_path="a.md", verbatim_quote="CORSMiddleware")],
    )
    s_chunk = EvalSample(
        sample_id="s_chunk",
        query="missing",
        split="test",
        expected_spans=[GroundTruthSpan(file_path="a.md", verbatim_quote="never_indexed_phrase")],
    )
    s_recall = EvalSample(
        sample_id="s_recall",
        query="bg",
        split="test",
        expected_spans=[GroundTruthSpan(file_path="b.md", verbatim_quote="BackgroundTasks")],
    )
    s_rerank = EvalSample(
        sample_id="s_rerank",
        query="header",
        split="test",
        expected_spans=[GroundTruthSpan(file_path="c.md", verbatim_quote="Header()")],
    )
    s_budget = EvalSample(
        sample_id="s_budget",
        query="cookie",
        split="test",
        expected_spans=[GroundTruthSpan(file_path="d.md", verbatim_quote="Cookie()")],
    )

    tr_ok = RetrievalTrace(
        trace_id="t_ok",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:00Z",
        query="cors",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=100,
        sparse_candidates=[_mk_snap(c_ok, 1.0, 1)],
        dense_candidates=[_mk_snap(c_ok, 0.9, 1)],
        fused_candidates=[_mk_snap(c_ok, 0.5, 1)],
        reranked_candidates=[_mk_snap(c_ok, 0.95, 1)],
        packed_chunks=[
            PackedChunk(chunk=c_ok, rank=1, score=0.95, citation="[a.md]", stage_scores={})
        ],
        token_stats=TokenStats(candidate_tokens_total=10, packed_tokens_total=10),
    )
    tr_chunk = RetrievalTrace(
        trace_id="t_chunk",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:01Z",
        query="missing",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=100,
    )
    tr_recall = RetrievalTrace(
        trace_id="t_recall",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:02Z",
        query="bg",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=100,
        sparse_candidates=[_mk_snap(c_ok, 0.5, 1)],
        dense_candidates=[_mk_snap(c_ok, 0.5, 1)],
    )
    tr_rerank = RetrievalTrace(
        trace_id="t_rerank",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:03Z",
        query="header",
        mode="hybrid_rerank",
        top_k=1,
        max_tokens=100,
        sparse_candidates=[_mk_snap(c_rerank, 0.8, 1)],
        reranked_candidates=[_mk_snap(c_ok, 0.9, 1)],
        packed_chunks=[
            PackedChunk(chunk=c_ok, rank=1, score=0.9, citation="[a.md]", stage_scores={})
        ],
    )
    tr_budget = RetrievalTrace(
        trace_id="t_budget",
        tenant_id="t1",
        ts_utc="2026-12-07T00:00:04Z",
        query="cookie",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=5,
        sparse_candidates=[_mk_snap(c_budget, 0.9, 1)],
        reranked_candidates=[_mk_snap(c_budget, 0.9, 1)],
        dropped_chunks=[
            DroppedChunk(
                chunk_id=c_budget.chunk_id,
                doc_id=c_budget.doc_id,
                source_path=c_budget.source_path,
                score=0.9,
                token_count=10,
                reason="budget_exceeded",
            )
        ],
    )

    assert diagnose_sample(s_ok, all_chunks, tr_ok).stage == "ok"
    assert diagnose_sample(s_chunk, all_chunks, tr_chunk).stage == "chunk_miss"
    assert diagnose_sample(s_recall, all_chunks, tr_recall).stage == "recall_miss"
    assert diagnose_sample(s_rerank, all_chunks, tr_rerank).stage == "rerank_drop"
    d_bud = diagnose_sample(s_budget, all_chunks, tr_budget)
    assert d_bud.stage == "budget_drop"
    assert d_bud.dropped_reason == "budget_exceeded"

    rep = build_report(
        dataset_name="unit",
        split="test",
        mode="hybrid_rerank",
        top_k=5,
        max_tokens=100,
        samples=[s_ok, s_chunk, s_recall, s_rerank, s_budget],
        all_chunks=all_chunks,
        traces=[tr_ok, tr_chunk, tr_recall, tr_rerank, tr_budget],
    )
    assert rep.stage_breakdown == {
        "ok": 1,
        "chunk_miss": 1,
        "recall_miss": 1,
        "rerank_drop": 1,
        "budget_drop": 1,
    }
    assert rep.pack_hit_rate == 0.2
    assert 0.0 <= rep.ndcg_at_10 <= 1.0


async def test_diagnostics_api_run_and_tenant_isolation() -> None:
    settings = Settings(provider="fake")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        tid_a = uuid.uuid4()
        tid_b = uuid.uuid4()
        key_a = f"ctx-diag-a-{tid_a.hex[:8]}"
        key_b = f"ctx-diag-b-{tid_b.hex[:8]}"
        async with get_sessionmaker()() as db:
            async with db.begin():
                db.add_all(
                    [
                        TenantRow(id=tid_a, name=f"diag-a-{tid_a.hex[:8]}"),
                        TenantRow(id=tid_b, name=f"diag-b-{tid_b.hex[:8]}"),
                    ]
                )
                await db.flush()
                db.add_all(
                    [
                        ApiKeyRow(
                            id=uuid.uuid4(),
                            tenant_id=tid_a,
                            key_hash=hash_api_key(settings.api_key_salt, key_a),
                            prefix=key_a[:12],
                        ),
                        ApiKeyRow(
                            id=uuid.uuid4(),
                            tenant_id=tid_b,
                            key_hash=hash_api_key(settings.api_key_salt, key_b),
                            prefix=key_b[:12],
                        ),
                    ]
                )

        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                h_a = {"Authorization": f"Bearer {key_a}"}
                h_b = {"Authorization": f"Bearer {key_b}"}

                await client.post(
                    "/v1/documents",
                    headers=h_a,
                    json={
                        "source_path": "cors.md",
                        "content": "# CORS\n\nConfigure CORSMiddleware with allow_origins.\n",
                    },
                )
                r_run = await client.post(
                    "/v1/diagnostics/run",
                    headers=h_a,
                    json={
                        "dataset_name": "smoke",
                        "split": "test",
                        "mode": "hybrid_rerank",
                        "samples": [
                            {
                                "sample_id": "q1",
                                "query": "CORSMiddleware allow_origins",
                                "split": "test",
                                "expected_spans": [
                                    {
                                        "file_path": "cors.md",
                                        "verbatim_quote": "allow_origins",
                                    }
                                ],
                            }
                        ],
                    },
                )
                assert r_run.status_code == 201
                rep_id = r_run.json()["report_id"]
                assert r_run.json()["report"]["pack_hit_rate"] == 1.0

                r_list = await client.get("/v1/diagnostics/reports", headers=h_a)
                assert r_list.status_code == 200
                assert any(item["report_id"] == rep_id for item in r_list.json()["items"])

                assert (
                    await client.get(f"/v1/diagnostics/reports/{rep_id}", headers=h_a)
                ).status_code == 200
                assert (
                    await client.get(f"/v1/diagnostics/reports/{rep_id}", headers=h_b)
                ).status_code == 404
        finally:
            async with get_sessionmaker()() as db:
                async with db.begin():
                    await db.execute(delete(TenantRow).where(TenantRow.id.in_([tid_a, tid_b])))


async def test_diagnostic_analyzer_emits_distinct_trace_ids() -> None:
    from contextd.chunkers.markdown import MarkdownChunker
    from contextd.core.types import DocumentInput, format_chunk_for_retrieval
    from contextd.diagnostics.analyzer import DiagnosticAnalyzer
    from contextd.diagnostics.models import EvalSample, GroundTruthSpan
    from contextd.providers.fake import DeterministicFakeEmbedder, LexicalFakeReranker
    from contextd.retrieval.pipeline import RetrievalPipeline
    from contextd.stores.sqlite_store import SQLiteStore

    store = SQLiteStore(":memory:")
    emb = DeterministicFakeEmbedder()
    rr = LexicalFakeReranker()
    try:
        doc = DocumentInput(
            tenant_id="t1",
            source_path="cors.md",
            content="# CORS\n\nConfigure CORSMiddleware with allow_origins.",
        )
        chunks = MarkdownChunker().chunk(doc)
        vecs = await emb.embed([format_chunk_for_retrieval(c) for c in chunks])
        await store.upsert_document(doc, chunks, vecs)

        samples = [
            EvalSample(
                sample_id="s1",
                query="CORSMiddleware",
                split="dev",
                expected_spans=[
                    GroundTruthSpan(file_path="cors.md", verbatim_quote="CORSMiddleware")
                ],
            ),
            EvalSample(
                sample_id="s2",
                query="allow_origins",
                split="dev",
                expected_spans=[
                    GroundTruthSpan(file_path="cors.md", verbatim_quote="allow_origins")
                ],
            ),
        ]
        rep, traces = await DiagnosticAnalyzer().evaluate(
            RetrievalPipeline(store, emb, rr), store, "t1", samples, split="dev"
        )
        assert len({t.trace_id for t in traces}) == 2
        assert len({s.trace_id for s in rep.samples}) == 2
    finally:
        await store.close()
