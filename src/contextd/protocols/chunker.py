"""Chunker protocol definition."""

from __future__ import annotations

from typing import ClassVar, Protocol

from ..core.types import Chunk, DocumentInput


class Chunker(Protocol):
    """Protocol for document chunking strategies."""

    name: ClassVar[str]

    def chunk(
        self,
        doc: DocumentInput,
        *,
        max_tokens: int = 400,
        overlap_tokens: int = 40,
    ) -> list[Chunk]:
        """Split a DocumentInput into ordered Chunk objects."""
        ...
