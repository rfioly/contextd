"""Embedded async SQLite VectorStore for zero-dependency tests and offline benchmarks."""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import aiosqlite

from ..core.tokenizer import tokenize_text
from ..core.types import (
    Chunk,
    DocumentInput,
    RetrievalTrace,
    ScoredChunk,
    format_chunk_for_retrieval,
)


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b, strict=True):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


class SQLiteStore:
    """Tenant-isolated SQLite store with deterministic BM25 and dense cosine search."""

    name: ClassVar[str] = "sqlite"

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._conn: aiosqlite.Connection | None = None

    async def _ensure_conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            self._conn = await aiosqlite.connect(self._db_path)
            await self._conn.execute("PRAGMA foreign_keys = ON")
            await self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (tenant_id, source_path)
                )
                """
            )
            await self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                    tenant_id TEXT NOT NULL,
                    source_path TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    heading_path_json TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tokens_json TEXT NOT NULL,
                    embedding_json TEXT,
                    start_char INTEGER NOT NULL,
                    end_char INTEGER NOT NULL,
                    token_count INTEGER NOT NULL,
                    metadata_json TEXT NOT NULL
                )
                """
            )
            await self._conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_chunks_tenant_doc ON chunks (tenant_id, doc_id)"
            )
            await self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS retrieval_traces (
                    trace_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    query TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            await self._conn.commit()
        return self._conn

    async def upsert_document(
        self,
        doc: DocumentInput,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float]] | None = None,
    ) -> tuple[str, bool]:
        if embeddings is not None and len(embeddings) != len(chunks):
            raise ValueError("embeddings length must match chunks length")

        conn = await self._ensure_conn()
        content_hash = hashlib.sha256(doc.content.encode("utf-8")).hexdigest()
        cursor = await conn.execute(
            "SELECT doc_id, content_hash FROM documents WHERE tenant_id = ? AND source_path = ?",
            (doc.tenant_id, doc.source_path),
        )
        existing = await cursor.fetchone()
        if existing is not None:
            existing_doc_id = str(existing[0])
            existing_hash = str(existing[1])
            if existing_hash == content_hash:
                return existing_doc_id, True
            doc_id = existing_doc_id
        else:
            doc_id = doc.doc_id or str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"{doc.tenant_id}:{doc.source_path}")
            )

        now_iso = datetime.now(UTC).isoformat()
        await conn.execute("BEGIN")
        try:
            await conn.execute(
                "DELETE FROM chunks WHERE tenant_id = ? AND doc_id = ?",
                (doc.tenant_id, doc_id),
            )
            await conn.execute(
                """
                INSERT INTO documents (
                    doc_id, tenant_id, source_path, content_hash, metadata_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(tenant_id, source_path) DO UPDATE SET
                    content_hash = excluded.content_hash,
                    metadata_json = excluded.metadata_json,
                    created_at = excluded.created_at
                """,
                (
                    doc_id,
                    doc.tenant_id,
                    doc.source_path,
                    content_hash,
                    json.dumps(doc.metadata, ensure_ascii=False),
                    now_iso,
                ),
            )
            for idx, chunk in enumerate(chunks):
                if chunk.tenant_id != doc.tenant_id:
                    raise ValueError("chunk tenant_id mismatch")
                tokens = tokenize_text(format_chunk_for_retrieval(chunk))
                emb_json = json.dumps(list(embeddings[idx])) if embeddings is not None else None
                await conn.execute(
                    """
                    INSERT INTO chunks (
                        chunk_id, doc_id, tenant_id, source_path, chunk_index,
                        heading_path_json, content, tokens_json, embedding_json,
                        start_char, end_char, token_count, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.chunk_id,
                        doc_id,
                        doc.tenant_id,
                        doc.source_path,
                        chunk.chunk_index,
                        json.dumps(list(chunk.heading_path), ensure_ascii=False),
                        chunk.content,
                        json.dumps(tokens, ensure_ascii=False),
                        emb_json,
                        chunk.start_char,
                        chunk.end_char,
                        chunk.token_count,
                        json.dumps(chunk.metadata, ensure_ascii=False),
                    ),
                )
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        return doc_id, False

    async def delete_document(self, tenant_id: str, doc_id: str) -> bool:
        conn = await self._ensure_conn()
        cursor = await conn.execute(
            "DELETE FROM documents WHERE tenant_id = ? AND doc_id = ?",
            (tenant_id, doc_id),
        )
        await conn.commit()
        return cursor.rowcount > 0

    @staticmethod
    def _row_to_chunk(row: tuple[Any, ...]) -> Chunk:
        return Chunk(
            chunk_id=str(row[0]),
            doc_id=str(row[1]),
            tenant_id=str(row[2]),
            source_path=str(row[3]),
            chunk_index=int(row[4]),
            heading_path=tuple(str(x) for x in json.loads(str(row[5]))),
            content=str(row[6]),
            start_char=int(row[7]),
            end_char=int(row[8]),
            token_count=int(row[9]),
            metadata=dict(json.loads(str(row[10]))),
        )

    async def list_chunks(self, tenant_id: str, doc_id: str | None = None) -> list[Chunk]:
        conn = await self._ensure_conn()
        base_sql = (
            "SELECT chunk_id, doc_id, tenant_id, source_path, chunk_index, "
            "heading_path_json, content, start_char, end_char, token_count, metadata_json "
            "FROM chunks WHERE tenant_id = ?"
        )
        params: tuple[Any, ...]
        if doc_id is not None:
            sql = base_sql + " AND doc_id = ? ORDER BY doc_id ASC, chunk_index ASC"
            params = (tenant_id, doc_id)
        else:
            sql = base_sql + " ORDER BY doc_id ASC, chunk_index ASC"
            params = (tenant_id,)
        cursor = await conn.execute(sql, params)
        rows = await cursor.fetchall()
        return [self._row_to_chunk(tuple(r)) for r in rows]

    async def search_sparse(
        self,
        tenant_id: str,
        query: str,
        *,
        top_k: int = 20,
    ) -> list[ScoredChunk]:
        if top_k <= 0:
            return []
        query_tokens = tokenize_text(query)
        if not query_tokens:
            return []

        conn = await self._ensure_conn()
        cursor = await conn.execute(
            "SELECT chunk_id, doc_id, tenant_id, source_path, chunk_index, "
            "heading_path_json, content, start_char, end_char, "
            "token_count, metadata_json, tokens_json "
            "FROM chunks WHERE tenant_id = ?",
            (tenant_id,),
        )
        rows = await cursor.fetchall()
        if not rows:
            return []

        docs_tokens: list[list[str]] = [list(json.loads(str(r[11]))) for r in rows]
        n_docs = len(docs_tokens)
        avgdl = sum(len(t) for t in docs_tokens) / max(1, n_docs)

        df: Counter[str] = Counter()
        for tlist in docs_tokens:
            for term in set(tlist):
                df[term] += 1

        k1 = 1.5
        b = 0.75
        q_unique = list(dict.fromkeys(query_tokens))
        scored: list[tuple[float, str, Chunk]] = []
        for row, tlist in zip(rows, docs_tokens, strict=True):
            tf = Counter(tlist)
            dl = len(tlist)
            score = 0.0
            for term in q_unique:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                n_q = df.get(term, 0)
                idf = math.log((n_docs - n_q + 0.5) / (n_q + 0.5) + 1.0)
                denom = f + k1 * (1.0 - b + b * (dl / max(1.0, avgdl)))
                score += idf * ((f * (k1 + 1.0)) / denom)
            if score > 0.0:
                chunk = self._row_to_chunk(tuple(row[:11]))
                scored.append((score, chunk.chunk_id, chunk))

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [
            ScoredChunk(
                chunk=chunk,
                score=score,
                source="sparse",
                rank=idx + 1,
                stage_scores={"sparse": score},
            )
            for idx, (score, _, chunk) in enumerate(scored[:top_k])
        ]

    async def search_dense(
        self,
        tenant_id: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 20,
    ) -> list[ScoredChunk]:
        if top_k <= 0 or not query_embedding:
            return []
        conn = await self._ensure_conn()
        cursor = await conn.execute(
            "SELECT chunk_id, doc_id, tenant_id, source_path, chunk_index, "
            "heading_path_json, content, start_char, end_char, "
            "token_count, metadata_json, embedding_json "
            "FROM chunks WHERE tenant_id = ? AND embedding_json IS NOT NULL",
            (tenant_id,),
        )
        rows = await cursor.fetchall()
        scored: list[tuple[float, str, Chunk]] = []
        for row in rows:
            emb = [float(x) for x in json.loads(str(row[11]))]
            sim = _cosine_similarity(query_embedding, emb)
            chunk = self._row_to_chunk(tuple(row[:11]))
            scored.append((sim, chunk.chunk_id, chunk))

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [
            ScoredChunk(
                chunk=chunk,
                score=score,
                source="dense",
                rank=idx + 1,
                stage_scores={"dense": score},
            )
            for idx, (score, _, chunk) in enumerate(scored[:top_k])
        ]

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def list_documents(self, tenant_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
        conn = await self._ensure_conn()
        cursor = await conn.execute(
            "SELECT doc_id, source_path, content_hash, metadata_json, created_at "
            "FROM documents WHERE tenant_id = ? ORDER BY created_at DESC, doc_id DESC LIMIT ?",
            (tenant_id, max(1, limit)),
        )
        rows = await cursor.fetchall()
        return [
            {
                "doc_id": str(r[0]),
                "source_path": str(r[1]),
                "content_hash": str(r[2]),
                "metadata": dict(json.loads(str(r[3]))),
                "created_at": str(r[4]),
            }
            for r in rows
        ]

    async def save_trace(self, trace: RetrievalTrace) -> None:
        conn = await self._ensure_conn()
        await conn.execute(
            """
            INSERT INTO retrieval_traces (
                trace_id, tenant_id, query, mode, payload_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(trace_id) DO UPDATE SET payload_json = excluded.payload_json
            """,
            (
                trace.trace_id,
                trace.tenant_id,
                trace.query,
                trace.mode,
                trace.model_dump_json(),
                trace.ts_utc,
            ),
        )
        await conn.commit()

    async def get_trace(self, tenant_id: str, trace_id: str) -> RetrievalTrace | None:
        conn = await self._ensure_conn()
        cursor = await conn.execute(
            "SELECT payload_json FROM retrieval_traces WHERE tenant_id = ? AND trace_id = ?",
            (tenant_id, trace_id),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return RetrievalTrace.model_validate_json(str(row[0]))
