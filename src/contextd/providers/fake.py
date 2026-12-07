"""Deterministic zero-network embedder and lexical reranker for tests and offline runs."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import ClassVar

from ..core.tokenizer import tokenize_text


class DeterministicFakeEmbedder:
    """Deterministic hash-projection embedder aligned to 1024-dim by default."""

    name: ClassVar[str] = "fake"
    dimension: ClassVar[int] = 1024

    def __init__(self, dim: int = 1024) -> None:
        if dim < 8:
            raise ValueError("dim must be >= 8")
        self.dim = dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = tokenize_text(text)
        if not tokens:
            vec[0] = 1.0
            return vec
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx_a = int.from_bytes(digest[0:4], "big") % self.dim
            idx_b = int.from_bytes(digest[4:8], "big") % self.dim
            sign_a = 1.0 if digest[8] % 2 == 0 else -1.0
            sign_b = 1.0 if digest[9] % 2 == 0 else -1.0
            vec[idx_a] += sign_a
            vec[idx_b] += 0.5 * sign_b
        norm = math.sqrt(sum(x * x for x in vec))
        if norm <= 0.0:
            vec[0] = 1.0
            return vec
        return [x / norm for x in vec]

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class LexicalFakeReranker:
    """Deterministic lexical overlap reranker for offline tests."""

    name: ClassVar[str] = "fake"

    async def rerank(
        self,
        query: str,
        docs: Sequence[str],
        *,
        top_n: int,
    ) -> list[tuple[int, float]]:
        if not docs or top_n <= 0:
            return []
        q_tokens = tokenize_text(query)
        q_set = set(q_tokens)
        q_norm = query.strip().lower()

        scored: list[tuple[float, int]] = []
        for idx, doc in enumerate(docs):
            if not q_set:
                scored.append((0.0, idx))
                continue
            d_tokens = set(tokenize_text(doc))
            overlap = len(q_set & d_tokens) / len(q_set)
            phrase_bonus = 0.25 if q_norm and q_norm in doc.lower() else 0.0
            score = min(1.0, overlap * 0.75 + phrase_bonus)
            scored.append((score, idx))

        scored.sort(key=lambda item: (-item[0], item[1]))
        return [(idx, score) for score, idx in scored[:top_n]]
