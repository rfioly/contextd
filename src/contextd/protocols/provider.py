"""Embedder and Reranker protocol definitions."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, Protocol


class Embedder(Protocol):
    """Protocol for text embedding providers."""

    name: ClassVar[str]
    dimension: ClassVar[int]

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a batch of texts into fixed-dimension float vectors."""
        ...


class Reranker(Protocol):
    """Protocol for cross-encoder / neural reranking providers."""

    name: ClassVar[str]

    async def rerank(
        self,
        query: str,
        docs: Sequence[str],
        *,
        top_n: int,
    ) -> list[tuple[int, float]]:
        """Return (original_index, score) pairs sorted descending."""
        ...
