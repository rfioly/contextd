"""VectorStore protocol definition."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, Protocol

from ..core.types import Chunk, DocumentInput, ScoredChunk


class VectorStore(Protocol):
    """Protocol for tenant-isolated document and chunk storage."""

    name: ClassVar[str]

    async def upsert_document(
        self,
        doc: DocumentInput,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float]] | None = None,
    ) -> tuple[str, bool]:
        """Insert or replace document chunks; return (doc_id, skipped_due_to_same_hash)."""
        ...

    async def delete_document(self, tenant_id: str, doc_id: str) -> bool:
        """Delete a document and its chunks within the given tenant."""
        ...

    async def list_chunks(self, tenant_id: str, doc_id: str | None = None) -> list[Chunk]:
        """List chunks scoped strictly to tenant_id."""
        ...

    async def search_sparse(
        self,
        tenant_id: str,
        query: str,
        *,
        top_k: int = 20,
    ) -> list[ScoredChunk]:
        """Run lexical/BM25 search scoped strictly to tenant_id."""
        ...

    async def search_dense(
        self,
        tenant_id: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 20,
    ) -> list[ScoredChunk]:
        """Run dense vector cosine search scoped strictly to tenant_id."""
        ...

    async def close(self) -> None:
        """Release underlying connections."""
        ...
