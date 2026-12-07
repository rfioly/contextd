"""Budget-aware ContextPacker with 2-gram Jaccard dedup and drop reason tracking."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from ..core.tokenizer import estimate_tokens
from ..core.types import Chunk, DroppedChunk, PackedChunk, ScoredChunk


def _char_bigrams(text: str) -> set[str]:
    norm = " ".join(text.split()).lower()
    if not norm:
        return set()
    if len(norm) == 1:
        return {norm}
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def jaccard_similarity(a: str, b: str) -> float:
    """Compute character 2-gram Jaccard similarity safely without zero division."""
    sa = _char_bigrams(a)
    sb = _char_bigrams(b)
    if not sa and not sb:
        return 1.0
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def format_citation(chunk: Chunk) -> str:
    """Format stable human/LLM-readable citation header for a chunk."""
    heading = " > ".join(chunk.heading_path) if chunk.heading_path else "root"
    return f"[{chunk.source_path} | {heading} | chars {chunk.start_char}..{chunk.end_char}]"


class PackResult(BaseModel):
    """Output of ContextPacker including packed chunks, dropped reasons and final text."""

    model_config = ConfigDict(frozen=True)

    context_text: str
    packed_chunks: list[PackedChunk] = Field(default_factory=list)
    dropped_chunks: list[DroppedChunk] = Field(default_factory=list)
    candidate_tokens_total: int = 0
    packed_tokens_total: int = 0
    saved_tokens: int = 0
    compression_ratio: float = 0.0


class ContextPacker:
    """Selects, deduplicates and orders candidate chunks within a hard token budget."""

    def __init__(
        self,
        *,
        system_header: str = "# Retrieved Context\nUse citations in brackets when answering.",
    ) -> None:
        self._system_header = system_header.strip()

    def pack(
        self,
        candidates: Sequence[ScoredChunk],
        *,
        max_tokens: int = 1500,
        min_score: float | None = None,
        dedup_threshold: float = 0.75,
        prefix_cache_order: bool = True,
    ) -> PackResult:
        if max_tokens < 1:
            raise ValueError("max_tokens must be >= 1")

        selected: list[ScoredChunk] = []
        dropped: list[DroppedChunk] = []
        used_chunk_tokens = 0
        candidate_tokens_total = sum(c.chunk.token_count for c in candidates)

        for cand in candidates:
            chunk = cand.chunk
            if min_score is not None and cand.score < min_score:
                dropped.append(
                    DroppedChunk(
                        chunk_id=chunk.chunk_id,
                        doc_id=chunk.doc_id,
                        source_path=chunk.source_path,
                        heading_path=chunk.heading_path,
                        score=cand.score,
                        token_count=chunk.token_count,
                        reason="below_score_threshold",
                    )
                )
                continue

            is_dup = any(
                jaccard_similarity(chunk.content, kept.chunk.content) >= dedup_threshold
                for kept in selected
            )
            if is_dup:
                dropped.append(
                    DroppedChunk(
                        chunk_id=chunk.chunk_id,
                        doc_id=chunk.doc_id,
                        source_path=chunk.source_path,
                        heading_path=chunk.heading_path,
                        score=cand.score,
                        token_count=chunk.token_count,
                        reason="duplicate",
                    )
                )
                continue

            if used_chunk_tokens + chunk.token_count > max_tokens:
                dropped.append(
                    DroppedChunk(
                        chunk_id=chunk.chunk_id,
                        doc_id=chunk.doc_id,
                        source_path=chunk.source_path,
                        heading_path=chunk.heading_path,
                        score=cand.score,
                        token_count=chunk.token_count,
                        reason="budget_exceeded",
                    )
                )
                continue

            selected.append(cand)
            used_chunk_tokens += chunk.token_count

        if prefix_cache_order:
            ordered = sorted(
                selected,
                key=lambda item: (
                    item.chunk.source_path,
                    item.chunk.doc_id,
                    item.chunk.chunk_index,
                ),
            )
        else:
            ordered = list(selected)

        packed_chunks: list[PackedChunk] = []
        sections: list[str] = [self._system_header] if self._system_header else []
        for idx, item in enumerate(ordered, start=1):
            citation = format_citation(item.chunk)
            sections.append(f"{citation}\n{item.chunk.content}")
            packed_chunks.append(
                PackedChunk(
                    chunk=item.chunk,
                    rank=idx,
                    score=item.score,
                    citation=citation,
                    stage_scores=dict(item.stage_scores),
                )
            )

        context_text = "\n\n".join(sections)
        saved_tokens = max(0, candidate_tokens_total - used_chunk_tokens)
        compression_ratio = (
            round(used_chunk_tokens / candidate_tokens_total, 4)
            if candidate_tokens_total > 0
            else 0.0
        )
        # Keep token_stats strictly tied to chunk token accounting (<= max_tokens)
        _ = estimate_tokens(context_text)

        return PackResult(
            context_text=context_text,
            packed_chunks=packed_chunks,
            dropped_chunks=dropped,
            candidate_tokens_total=candidate_tokens_total,
            packed_tokens_total=used_chunk_tokens,
            saved_tokens=saved_tokens,
            compression_ratio=compression_ratio,
        )
