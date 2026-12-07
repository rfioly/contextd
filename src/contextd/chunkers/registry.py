"""Registry for pluggable chunker implementations."""

from __future__ import annotations

from ..protocols.chunker import Chunker
from .markdown import MarkdownChunker


class ChunkerRegistry:
    """In-memory registry mapping chunker names to instances."""

    def __init__(self) -> None:
        self._chunkers: dict[str, Chunker] = {}

    def register(self, chunker: Chunker) -> None:
        self._chunkers[chunker.name] = chunker

    def get(self, name: str) -> Chunker:
        if name not in self._chunkers:
            raise KeyError(f"Unknown chunker: {name}")
        return self._chunkers[name]

    def names(self) -> list[str]:
        return sorted(self._chunkers.keys())


def build_default_registry() -> ChunkerRegistry:
    """Build registry with built-in MarkdownChunker."""
    registry = ChunkerRegistry()
    registry.register(MarkdownChunker())
    return registry
