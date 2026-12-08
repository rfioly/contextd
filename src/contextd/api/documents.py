"""Tenant-scoped document ingestion, listing, chunk inspection and deletion routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import and_, or_, select

from ..chunkers.markdown import MarkdownChunker
from ..core.types import DocumentInput, format_chunk_for_retrieval
from ..deps import CurrentTenant, Db
from ..models import ChunkRow, DocumentRow
from ..protocols.provider import Embedder
from ..schemas import (
    ChunkOut,
    DocumentChunksResponse,
    DocumentCreateRequest,
    DocumentCreateResponse,
    DocumentOut,
    DocumentPage,
    decode_cursor,
    encode_cursor,
)
from ..stores.pg_store import PostgresVectorStore

router = APIRouter(prefix="/v1/documents", tags=["documents"])


@router.post("", response_model=DocumentCreateResponse, status_code=201)
async def create_document(
    payload: DocumentCreateRequest,
    request: Request,
    tenant: CurrentTenant,
) -> DocumentCreateResponse:
    """Chunk, embed and idempotently store a Markdown document."""
    store: PostgresVectorStore = request.app.state.vector_store
    embedder: Embedder = request.app.state.embedder
    chunker = MarkdownChunker()

    doc = DocumentInput(
        tenant_id=str(tenant.id),
        source_path=payload.source_path,
        content=payload.content,
        metadata=payload.metadata,
    )
    chunks = chunker.chunk(
        doc, max_tokens=payload.max_tokens, overlap_tokens=payload.overlap_tokens
    )
    embeddings = (
        await embedder.embed([format_chunk_for_retrieval(c) for c in chunks]) if chunks else []
    )
    doc_id, skipped = await store.upsert_document(doc, chunks, embeddings)

    if skipped:
        existing_chunks = await store.list_chunks(str(tenant.id), doc_id)
        chunk_count = len(existing_chunks)
    else:
        chunk_count = len(chunks)

    return DocumentCreateResponse(
        doc_id=uuid.UUID(doc_id),
        source_path=payload.source_path,
        chunk_count=chunk_count,
        skipped=skipped,
    )


@router.get("", response_model=DocumentPage)
async def list_documents(
    tenant: CurrentTenant,
    db: Db,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
) -> DocumentPage:
    """List documents for the authenticated tenant using keyset pagination."""
    stmt = select(DocumentRow).where(DocumentRow.tenant_id == tenant.id)
    if cursor is not None:
        c_ts, c_id = decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                DocumentRow.created_at < c_ts,
                and_(DocumentRow.created_at == c_ts, DocumentRow.id < c_id),
            )
        )
    stmt = stmt.order_by(DocumentRow.created_at.desc(), DocumentRow.id.desc()).limit(limit + 1)
    rows = list((await db.scalars(stmt)).all())
    has_more = len(rows) > limit
    page_rows = rows[:limit]
    next_cursor = (
        encode_cursor(page_rows[-1].created_at, page_rows[-1].id)
        if has_more and page_rows
        else None
    )
    return DocumentPage(
        items=[
            DocumentOut(
                doc_id=r.id,
                source_path=r.source_path,
                content_hash=r.content_hash,
                metadata=dict(r.metadata_json),
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in page_rows
        ],
        next_cursor=next_cursor,
    )


@router.get("/{doc_id}/chunks", response_model=DocumentChunksResponse)
async def get_document_chunks(
    doc_id: uuid.UUID,
    tenant: CurrentTenant,
    db: Db,
) -> DocumentChunksResponse:
    """List ordered chunks for a document owned by the authenticated tenant."""
    doc = await db.scalar(
        select(DocumentRow).where(
            DocumentRow.id == doc_id,
            DocumentRow.tenant_id == tenant.id,
        )
    )
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    rows = (
        await db.scalars(
            select(ChunkRow)
            .where(ChunkRow.tenant_id == tenant.id, ChunkRow.doc_id == doc_id)
            .order_by(ChunkRow.chunk_index.asc())
        )
    ).all()
    return DocumentChunksResponse(
        doc_id=doc.id,
        source_path=doc.source_path,
        chunks=[
            ChunkOut(
                chunk_id=r.chunk_id,
                chunk_index=r.chunk_index,
                heading_path=[str(x) for x in r.heading_path],
                content=r.content,
                start_char=r.start_char,
                end_char=r.end_char,
                token_count=r.token_count,
            )
            for r in rows
        ],
    )


@router.delete("/{doc_id}", status_code=204)
async def delete_document(
    doc_id: uuid.UUID,
    request: Request,
    tenant: CurrentTenant,
) -> Response:
    """Delete a tenant document and cascade its chunks."""
    store: PostgresVectorStore = request.app.state.vector_store
    deleted = await store.delete_document(str(tenant.id), str(doc_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found")
    return Response(status_code=204)
