"""Tests for SQLiteStore tenant isolation, idempotency and deterministic search."""

from __future__ import annotations

from contextd.chunkers.markdown import MarkdownChunker
from contextd.core.types import DocumentInput
from contextd.stores.sqlite_store import SQLiteStore


async def test_sqlite_store_tenant_isolation_and_idempotency() -> None:
    store = SQLiteStore(":memory:")
    chunker = MarkdownChunker()
    try:
        doc_a = DocumentInput(
            tenant_id="tenant_a",
            source_path="auth.md",
            content="# Auth\n\nUse Bearer API keys for authentication.\n",
        )
        doc_b = DocumentInput(
            tenant_id="tenant_b",
            source_path="billing.md",
            content="# Billing\n\nMonthly invoice generation guide.\n",
        )
        chunks_a = chunker.chunk(doc_a)
        chunks_b = chunker.chunk(doc_b)

        doc_id_a1, skipped1 = await store.upsert_document(
            doc_a, chunks_a, [[1.0, 0.0]] * len(chunks_a)
        )
        doc_id_a2, skipped2 = await store.upsert_document(
            doc_a, chunks_a, [[1.0, 0.0]] * len(chunks_a)
        )
        assert doc_id_a1 == doc_id_a2
        assert skipped1 is False
        assert skipped2 is True

        doc_id_b, _ = await store.upsert_document(doc_b, chunks_b, [[0.0, 1.0]] * len(chunks_b))

        assert all(c.tenant_id == "tenant_a" for c in await store.list_chunks("tenant_a"))
        assert await store.search_sparse("tenant_a", "invoice") == []
        assert len(await store.search_sparse("tenant_b", "invoice")) == 1

        assert await store.delete_document("tenant_a", doc_id_b) is False
        assert len(await store.list_chunks("tenant_b")) == len(chunks_b)

        doc_a_v2 = DocumentInput(
            tenant_id="tenant_a",
            source_path="auth.md",
            content="# Auth v2\n\nUse OAuth2 tokens instead of static keys.\n",
        )
        chunks_a2 = chunker.chunk(doc_a_v2)
        doc_id_a3, skipped3 = await store.upsert_document(doc_a_v2, chunks_a2)
        assert doc_id_a3 == doc_id_a1
        assert skipped3 is False
        listed = await store.list_chunks("tenant_a", doc_id_a1)
        assert any("OAuth2" in c.content for c in listed)
        assert not any("Bearer" in c.content for c in listed)
    finally:
        await store.close()


async def test_sqlite_store_dense_tie_breaking() -> None:
    store = SQLiteStore(":memory:")
    chunker = MarkdownChunker()
    try:
        doc = DocumentInput(
            tenant_id="t1",
            source_path="tie.md",
            content="# One\n\nFirst block.\n\n# Two\n\nSecond block.\n",
        )
        chunks = chunker.chunk(doc, max_tokens=10, overlap_tokens=0)
        assert len(chunks) >= 2
        await store.upsert_document(doc, chunks, [[0.6, 0.8]] * len(chunks))
        res = await store.search_dense("t1", [0.6, 0.8], top_k=5)
        assert [r.chunk.chunk_id for r in res] == sorted(c.chunk_id for c in chunks)
        assert res[0].rank == 1
    finally:
        await store.close()
