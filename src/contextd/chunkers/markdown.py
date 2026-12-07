"""Structure-aware Markdown chunker preserving headings, fenced code blocks and exact offsets."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import ClassVar

from ..core.tokenizer import estimate_tokens
from ..core.types import Chunk, DocumentInput

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})(.*)$")


@dataclass(slots=True)
class _Block:
    heading_path: tuple[str, ...]
    start_char: int
    end_char: int
    is_code: bool
    tokens: int


def _trim_span(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _split_long_span(
    text: str,
    start: int,
    end: int,
    max_tokens: int,
    overlap_tokens: int,
) -> list[tuple[int, int]]:
    """Split an oversized non-code block by lines/sentences with exact character offsets."""
    spans: list[tuple[int, int]] = []
    pos = start
    max_chars = max(40, max_tokens * 3)
    overlap_chars = max(0, overlap_tokens * 3)

    while pos < end:
        candidate_end = min(end, pos + max_chars)
        if candidate_end < end:
            window = text[pos:candidate_end]
            split_rel = -1
            for sep in ("\n\n", "\n", "。", ". ", "！", "! ", "？", "? ", " "):
                idx = window.rfind(sep)
                if idx > max_chars // 3:
                    split_rel = idx + len(sep)
                    break
            if split_rel > 0:
                candidate_end = pos + split_rel

        s, e = _trim_span(text, pos, candidate_end)
        if e > s:
            spans.append((s, e))
        if candidate_end >= end:
            break
        next_pos = max(pos + 1, candidate_end - overlap_chars)
        pos = next_pos
    return spans


def _parse_blocks(content: str) -> list[_Block]:
    """Parse Markdown into structural blocks with heading stacks and fenced code protection."""
    lines = content.splitlines(keepends=True)
    heading_stack: list[tuple[int, str]] = []
    blocks: list[_Block] = []

    offset = 0
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_start = 0

    para_start: int | None = None
    para_end = 0

    def current_heading() -> tuple[str, ...]:
        return tuple(title for _, title in heading_stack)

    def flush_para() -> None:
        nonlocal para_start, para_end
        if para_start is not None:
            s, e = _trim_span(content, para_start, para_end)
            if e > s:
                blocks.append(
                    _Block(
                        heading_path=current_heading(),
                        start_char=s,
                        end_char=e,
                        is_code=False,
                        tokens=estimate_tokens(content[s:e]),
                    )
                )
            para_start = None

    for line in lines:
        line_start = offset
        line_end = offset + len(line)
        offset = line_end
        stripped = line.rstrip("\r\n")

        if not in_fence:
            fence_match = _FENCE_RE.match(stripped)
            if fence_match:
                flush_para()
                marker = fence_match.group(2)
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                fence_start = line_start
                continue

            heading_match = _HEADING_RE.match(stripped)
            if heading_match:
                flush_para()
                level = len(heading_match.group(1))
                title = heading_match.group(2).strip()
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, title))
                s, e = _trim_span(content, line_start, line_end)
                if e > s:
                    blocks.append(
                        _Block(
                            heading_path=current_heading(),
                            start_char=s,
                            end_char=e,
                            is_code=False,
                            tokens=estimate_tokens(content[s:e]),
                        )
                    )
                continue

            if not stripped.strip():
                flush_para()
                continue

            if para_start is None:
                para_start = line_start
            para_end = line_end
        else:
            fence_match = _FENCE_RE.match(stripped)
            if (
                fence_match
                and fence_match.group(2)[0] == fence_char
                and len(fence_match.group(2)) >= fence_len
                and not fence_match.group(3).strip()
            ):
                s, e = _trim_span(content, fence_start, line_end)
                if e > s:
                    blocks.append(
                        _Block(
                            heading_path=current_heading(),
                            start_char=s,
                            end_char=e,
                            is_code=True,
                            tokens=estimate_tokens(content[s:e]),
                        )
                    )
                in_fence = False

    if in_fence:
        s, e = _trim_span(content, fence_start, len(content))
        if e > s:
            blocks.append(
                _Block(
                    heading_path=current_heading(),
                    start_char=s,
                    end_char=e,
                    is_code=True,
                    tokens=estimate_tokens(content[s:e]),
                )
            )
    flush_para()
    return blocks


class MarkdownChunker:
    """Markdown chunker preserving heading hierarchy, fenced code atomicity and exact offsets."""

    name: ClassVar[str] = "markdown"

    def chunk(
        self,
        doc: DocumentInput,
        *,
        max_tokens: int = 400,
        overlap_tokens: int = 40,
    ) -> list[Chunk]:
        if max_tokens < 1:
            raise ValueError("max_tokens must be >= 1")
        if overlap_tokens < 0:
            raise ValueError("overlap_tokens must be >= 0")

        doc_id = doc.doc_id or str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"{doc.tenant_id}:{doc.source_path}")
        )
        blocks = _parse_blocks(doc.content)
        if not blocks:
            return []

        raw_spans: list[tuple[tuple[str, ...], int, int]] = []
        active_heading: tuple[str, ...] | None = None
        active_start = 0
        active_end = 0
        active_tokens = 0

        def flush_active() -> None:
            nonlocal active_heading, active_start, active_end, active_tokens
            if active_heading is not None:
                s, e = _trim_span(doc.content, active_start, active_end)
                if e > s:
                    raw_spans.append((active_heading, s, e))
                active_heading = None
                active_tokens = 0

        for blk in blocks:
            if blk.tokens > max_tokens and (not blk.is_code or blk.tokens > max_tokens * 2):
                flush_active()
                for s, e in _split_long_span(
                    doc.content, blk.start_char, blk.end_char, max_tokens, overlap_tokens
                ):
                    raw_spans.append((blk.heading_path, s, e))
                continue

            if active_heading is None:
                active_heading = blk.heading_path
                active_start = blk.start_char
                active_end = blk.end_char
                active_tokens = blk.tokens
                continue

            if blk.heading_path == active_heading and active_tokens + blk.tokens <= max_tokens:
                active_end = blk.end_char
                active_tokens = estimate_tokens(doc.content[active_start:active_end])
            else:
                flush_active()
                active_heading = blk.heading_path
                active_start = blk.start_char
                active_end = blk.end_char
                active_tokens = blk.tokens

        flush_active()

        chunks: list[Chunk] = []
        for idx, (hpath, s, e) in enumerate(raw_spans):
            text = doc.content[s:e]
            if not text:
                continue
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}::c{idx:04d}",
                    doc_id=doc_id,
                    tenant_id=doc.tenant_id,
                    source_path=doc.source_path,
                    chunk_index=idx,
                    heading_path=hpath,
                    content=text,
                    start_char=s,
                    end_char=e,
                    token_count=max(1, estimate_tokens(text)),
                    metadata=dict(doc.metadata),
                )
            )
        return chunks
