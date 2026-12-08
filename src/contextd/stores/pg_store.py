"""PostgreSQL + pgvector VectorStore with SQL-enforced multi-tenant isolation."""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import ClassVar

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer

from ..core.tokenizer import tokenize_text
from ..core.types import Chunk, DocumentInput, ScoredChunk, format_chunk_for_retrieval
from ..models import ChunkRow, DocumentRow

_TSQUERY_TERM_RE = re.compile(r"[^A-Za-z0-9_\u4e00-\u9fff]")
_EN_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "how",
        "i",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "what",
        "when",
        "where",
        "which",
        "with",
        "you",
    }
)


def _build_tsquery(query: str) -> str | None:
    """Build a safe OR tsquery string from bilingual query tokens."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in tokenize_text(query):
        term = _TSQUERY_TERM_RE.sub("", raw)
        if term and term not in seen:
            seen.add(term)
            cleaned.append(term)
    if not cleaned:
        return None
    filtered = [t for t in cleaned if t not in _EN_STOPWORDS]
    selected = (filtered or cleaned)[:64]
    return " | ".join(selected)


def _parse_uuid(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _row_to_chunk(row: ChunkRow) -> Chunk:
    return Chunk(
        chunk_id=row.chunk_id,
        doc_id=str(row.doc_id),
        tenant_id=str(row.tenant_id),
        source_path=row.source_path,
        chunk_index=row.chunk_index,
        heading_path=tuple(str(x) for x in row.heading_path),
        content=row.content,
        start_char=row.start_char,
        end_char=row.end_char,
        token_count=row.token_count,
        metadata=dict(row.metadata_json),
    )


class PostgresVectorStore:
    """Tenant-isolated PostgreSQL + pgvector store implementing VectorStore."""

    name: ClassVar[str] = "postgres"

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    async def upsert_document(
        self,
        doc: DocumentInput,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float]] | None = None,
    ) -> tuple[str, bool]:
        if embeddings is not None and len(embeddings) != len(chunks):
            raise ValueError("embeddings length must match chunks length")
        tenant_uuid = _parse_uuid(doc.tenant_id)
        if tenant_uuid is None:
            raise ValueError(f"Invalid tenant UUID: {doc.tenant_id}")

        content_hash = hashlib.sha256(doc.content.encode("utf-8")).hexdigest()
        now = datetime.now(UTC)

        async with self._sessionmaker() as db:
            async with db.begin():
                existing = await db.scalar(
                    select(DocumentRow).where(
                        DocumentRow.tenant_id == tenant_uuid,
                        DocumentRow.source_path == doc.source_path,
                    )
                )
                if existing is not None:
                    if existing.content_hash == content_hash:
                        return str(existing.id), True
                    doc_uuid = existing.id
                    existing.content_hash = content_hash
                    existing.metadata_json = dict(doc.metadata)
                    existing.updated_at = now
                    await db.execute(
                        delete(ChunkRow).where(
                            ChunkRow.tenant_id == tenant_uuid,
                            ChunkRow.doc_id == doc_uuid,
                        )
                    )
                else:
                    parsed_doc = _parse_uuid(doc.doc_id) if doc.doc_id else None
                    doc_uuid = parsed_doc or uuid.uuid5(
                        uuid.NAMESPACE_URL, f"{tenant_uuid}:{doc.source_path}"
                    )
                    db.add(
                        DocumentRow(
                            id=doc_uuid,
                            tenant_id=tenant_uuid,
                            source_path=doc.source_path,
                            content_hash=content_hash,
                            metadata_json=dict(doc.metadata),
                            created_at=now,
                            updated_at=now,
                        )
                    )
                    await db.flush()

                for idx, chunk in enumerate(chunks):
                    if chunk.tenant_id != doc.tenant_id:
                        raise ValueError("chunk tenant_id mismatch")
                    tokens_str = " ".join(tokenize_text(format_chunk_for_retrieval(chunk)))
                    emb_list = [float(v) for v in embeddings[idx]] if embeddings else None
                    db.add(
                        ChunkRow(
                            id=uuid.uuid4(),
                            chunk_id=f"{doc_uuid}::c{chunk.chunk_index:04d}",
                            tenant_id=tenant_uuid,
                            doc_id=doc_uuid,
                            source_path=doc.source_path,
                            chunk_index=chunk.chunk_index,
                            heading_path=list(chunk.heading_path),
                            content=chunk.content,
                            search_tokens=tokens_str,
                            search_tsv=func.to_tsvector("simple", tokens_str),
                            embedding=emb_list,
                            start_char=chunk.start_char,
                            end_char=chunk.end_char,
                            token_count=chunk.token_count,
                            metadata_json=dict(chunk.metadata),
                            created_at=now,
                        )
                    )
        return str(doc_uuid), False

    async def delete_document(self, tenant_id: str, doc_id: str) -> bool:
        tenant_uuid = _parse_uuid(tenant_id)
        doc_uuid = _parse_uuid(doc_id)
        if tenant_uuid is None or doc_uuid is None:
            return False
        async with self._sessionmaker() as db:
            async with db.begin():
                row = await db.scalar(
                    select(DocumentRow).where(
                        DocumentRow.tenant_id == tenant_uuid,
                        DocumentRow.id == doc_uuid,
                    )
                )
                if row is None:
                    return False
                await db.delete(row)
        return True

    async def list_chunks(self, tenant_id: str, doc_id: str | None = None) -> list[Chunk]:
        tenant_uuid = _parse_uuid(tenant_id)
        if tenant_uuid is None:
            return []
        stmt = (
            select(ChunkRow)
            .options(defer(ChunkRow.embedding))
            .where(ChunkRow.tenant_id == tenant_uuid)
        )
        if doc_id is not None:
            doc_uuid = _parse_uuid(doc_id)
            if doc_uuid is None:
                return []
            stmt = stmt.where(ChunkRow.doc_id == doc_uuid)
        stmt = stmt.order_by(ChunkRow.doc_id.asc(), ChunkRow.chunk_index.asc())
        async with self._sessionmaker() as db:
            rows = (await db.scalars(stmt)).all()
        return [_row_to_chunk(r) for r in rows]

    async def search_sparse(
        self,
        tenant_id: str,
        query: str,
        *,
        top_k: int = 20,
    ) -> list[ScoredChunk]:
        if top_k <= 0:
            return []
        tenant_uuid = _parse_uuid(tenant_id)
        if tenant_uuid is None:
            return []
        tsq_str = _build_tsquery(query)
        if tsq_str is None:
            return []

        tsq_expr = func.to_tsquery("simple", tsq_str)
        rank_expr = func.ts_rank_cd(ChunkRow.search_tsv, tsq_expr, 1)
        stmt = (
            select(ChunkRow, rank_expr.label("rank_score"))
            .options(defer(ChunkRow.embedding))
            .where(
                ChunkRow.tenant_id == tenant_uuid,
                ChunkRow.search_tsv.is_not(None),
                ChunkRow.search_tsv.op("@@")(tsq_expr),
            )
            .order_by(rank_expr.desc(), ChunkRow.chunk_id.asc())
            .limit(top_k)
        )
        async with self._sessionmaker() as db:
            rows = (await db.execute(stmt)).all()

        return [
            ScoredChunk(
                chunk=_row_to_chunk(row),
                score=float(rank_score or 0.0),
                source="sparse",
                rank=idx,
                stage_scores={"sparse": float(rank_score or 0.0)},
            )
            for idx, (row, rank_score) in enumerate(rows, start=1)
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
        tenant_uuid = _parse_uuid(tenant_id)
        if tenant_uuid is None:
            return []

        q_vec = [float(x) for x in query_embedding]
        dist_expr = ChunkRow.embedding.cosine_distance(q_vec)
        stmt = (
            select(ChunkRow, dist_expr.label("distance"))
            .options(defer(ChunkRow.embedding))
            .where(ChunkRow.tenant_id == tenant_uuid, ChunkRow.embedding.is_not(None))
            .order_by(dist_expr.asc(), ChunkRow.chunk_id.asc())
            .limit(top_k)
        )
        async with self._sessionmaker() as db:
            results = (await db.execute(stmt)).all()

        out: list[ScoredChunk] = []
        for rank_idx, (row, dist) in enumerate(results, start=1):
            sim = max(0.0, 1.0 - float(dist))
            out.append(
                ScoredChunk(
                    chunk=_row_to_chunk(row),
                    score=sim,
                    source="dense",
                    rank=rank_idx,
                    stage_scores={"dense": sim},
                )
            )
        return out

    async def close(self) -> None:
        return None
