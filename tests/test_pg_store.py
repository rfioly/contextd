"""Integration tests for PostgresVectorStore against local PostgreSQL pgvector."""

from __future__ import annotations

import uuid

from sqlalchemy import delete

from contextd.chunkers.markdown import MarkdownChunker
from contextd.config import Settings
from contextd.core.types import DocumentInput
from contextd.db import dispose_all, get_sessionmaker, init_engine
from contextd.models import TenantRow
from contextd.providers.fake import DeterministicFakeEmbedder
from contextd.stores.pg_store import PostgresVectorStore


async def _create_temp_tenant(name: str) -> uuid.UUID:
    tid = uuid.uuid4()
    async with get_sessionmaker()() as db:
        async with db.begin():
            db.add(TenantRow(id=tid, name=f"{name}-{tid.hex[:8]}"))
    return tid


async def _cleanup_tenant(tid: uuid.UUID) -> None:
    async with get_sessionmaker()() as db:
        async with db.begin():
            await db.execute(delete(TenantRow).where(TenantRow.id == tid))


async def test_pg_store_isolation_idempotency_and_search() -> None:
    init_engine(Settings())
    tid_a = await _create_temp_tenant("pg_a")
    tid_b = await _create_temp_tenant("pg_b")
    store = PostgresVectorStore(get_sessionmaker())
    chunker = MarkdownChunker()
    emb = DeterministicFakeEmbedder(dim=1024)

    try:
        doc_a = DocumentInput(
            tenant_id=str(tid_a),
            source_path="pg_guide.md",
            content="# Vector Index\n\nPostgreSQL pgvector uses HNSW cosine distance.\n",
        )
        doc_b = DocumentInput(
            tenant_id=str(tid_b),
            source_path="billing.md",
            content="# Billing\n\nInvoice payment gateway configuration.\n",
        )
        chunks_a = chunker.chunk(doc_a)
        chunks_b = chunker.chunk(doc_b)
        vecs_a = await emb.embed([c.content for c in chunks_a])
        vecs_b = await emb.embed([c.content for c in chunks_b])

        doc_id_a1, skipped1 = await store.upsert_document(doc_a, chunks_a, vecs_a)
        doc_id_a2, skipped2 = await store.upsert_document(doc_a, chunks_a, vecs_a)
        assert doc_id_a1 == doc_id_a2
        assert skipped1 is False
        assert skipped2 is True

        doc_id_b, _ = await store.upsert_document(doc_b, chunks_b, vecs_b)

        # Strict SQL tenant isolation
        assert await store.search_sparse(str(tid_a), "invoice") == []
        q_vec = (await emb.embed(["pgvector HNSW cosine"]))[0]
        dense_a = await store.search_dense(str(tid_a), q_vec, top_k=5)
        assert len(dense_a) == len(chunks_a)
        assert all(hit.chunk.tenant_id == str(tid_a) for hit in dense_a)

        # Cross-tenant delete denied
        assert await store.delete_document(str(tid_a), doc_id_b) is False
        assert len(await store.list_chunks(str(tid_b))) == len(chunks_b)

        # Atomic content replacement
        doc_a_v2 = DocumentInput(
            tenant_id=str(tid_a),
            source_path="pg_guide.md",
            content="# Vector Index v2\n\nUse IVFFlat or HNSW for approximate search.\n",
        )
        chunks_a2 = chunker.chunk(doc_a_v2)
        vecs_a2 = await emb.embed([c.content for c in chunks_a2])
        doc_id_a3, skipped3 = await store.upsert_document(doc_a_v2, chunks_a2, vecs_a2)
        assert doc_id_a3 == doc_id_a1
        assert skipped3 is False
        listed = await store.list_chunks(str(tid_a), doc_id_a1)
        assert any("IVFFlat" in c.content for c in listed)
        assert not any("distance" in c.content for c in listed)
    finally:
        await _cleanup_tenant(tid_a)
        await _cleanup_tenant(tid_b)
        await dispose_all()


async def test_pg_store_gin_sparse_cjk_and_special_chars() -> None:
    init_engine(Settings())
    tid_a = await _create_temp_tenant("pg_gin_a")
    tid_b = await _create_temp_tenant("pg_gin_b")
    store = PostgresVectorStore(get_sessionmaker())
    chunker = MarkdownChunker()
    emb = DeterministicFakeEmbedder(dim=1024)

    try:
        doc_a = DocumentInput(
            tenant_id=str(tid_a),
            source_path="zh_guide.md",
            content="# 租户隔离\n\n支持中文检索与 foo_bar 标识符匹配。\n",
        )
        doc_b = DocumentInput(
            tenant_id=str(tid_b),
            source_path="secret.md",
            content="# Secret\n\n租户隔离不应泄露给其他租户。\n",
        )
        ca = chunker.chunk(doc_a)
        cb = chunker.chunk(doc_b)
        await store.upsert_document(doc_a, ca, await emb.embed([c.content for c in ca]))
        await store.upsert_document(doc_b, cb, await emb.embed([c.content for c in cb]))

        hits = await store.search_sparse(str(tid_a), "中文检索 foo:bar & (baz) | !?", top_k=5)
        assert hits
        assert all(h.chunk.tenant_id == str(tid_a) for h in hits)
        assert await store.search_sparse(str(tid_a), "!!! &&& |||", top_k=5) == []
    finally:
        await _cleanup_tenant(tid_a)
        await _cleanup_tenant(tid_b)
        await dispose_all()
