"""Reusable deterministic BM25Okapi scorer."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence

from ..core.tokenizer import tokenize_text


class BM25Index:
    """In-memory deterministic BM25 scorer for tokenized documents."""

    def __init__(
        self,
        docs_tokens: Sequence[Sequence[str]],
        doc_ids: Sequence[str],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        if len(docs_tokens) != len(doc_ids):
            raise ValueError("docs_tokens and doc_ids lengths must match")
        self._docs_tokens = [list(t) for t in docs_tokens]
        self._doc_ids = list(doc_ids)
        self._k1 = k1
        self._b = b
        self._n_docs = len(self._docs_tokens)
        self._avgdl = sum(len(t) for t in self._docs_tokens) / max(1, self._n_docs)
        df: Counter[str] = Counter()
        for tlist in self._docs_tokens:
            for term in set(tlist):
                df[term] += 1
        self._df = df

    def search(self, query: str, *, top_k: int = 20) -> list[tuple[str, float]]:
        if top_k <= 0 or not self._docs_tokens:
            return []
        q_tokens = tokenize_text(query)
        if not q_tokens:
            return []
        q_unique = list(dict.fromkeys(q_tokens))
        scored: list[tuple[float, str]] = []
        for doc_id, tlist in zip(self._doc_ids, self._docs_tokens, strict=True):
            tf = Counter(tlist)
            dl = len(tlist)
            score = 0.0
            for term in q_unique:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                n_q = self._df.get(term, 0)
                idf = math.log((self._n_docs - n_q + 0.5) / (n_q + 0.5) + 1.0)
                denom = f + self._k1 * (1.0 - self._b + self._b * (dl / max(1.0, self._avgdl)))
                score += idf * ((f * (self._k1 + 1.0)) / denom)
            if score > 0.0:
                scored.append((score, doc_id))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [(doc_id, score) for score, doc_id in scored[:top_k]]
