"""Tests for MarkdownChunker structural guarantees and exact character offsets."""

from __future__ import annotations

from contextd.chunkers.markdown import MarkdownChunker
from contextd.chunkers.registry import build_default_registry
from contextd.core.types import DocumentInput


def test_markdown_heading_stack_and_exact_offsets() -> None:
    md = (
        "# Root\n\n"
        "Intro paragraph.\n\n"
        "## Section A\n\n"
        "Detail A1.\n\n"
        "### Sub A1\n\n"
        "Leaf detail.\n\n"
        "## Section B\n\n"
        "Detail B1.\n"
    )
    doc = DocumentInput(tenant_id="t1", source_path="guide.md", content=md)
    chunks = MarkdownChunker().chunk(doc, max_tokens=20, overlap_tokens=4)
    assert chunks
    for c in chunks:
        assert doc.content[c.start_char : c.end_char] == c.content

    headings = [c.heading_path for c in chunks]
    assert ("Root",) in headings
    assert ("Root", "Section A", "Sub A1") in headings
    assert ("Root", "Section B") in headings


def test_fenced_code_block_atomicity_and_hash_comment_ignored() -> None:
    code_lines = "\n".join(f"x_{i} = {i}  # not a heading" for i in range(18))
    md = (
        "# Setup\n\n"
        "```python\n"
        "# comment inside fence should not change heading\n"
        f"{code_lines}\n"
        "```\n\n"
        "After fence paragraph.\n"
    )
    doc = DocumentInput(tenant_id="t1", source_path="code.md", content=md)
    chunks = MarkdownChunker().chunk(doc, max_tokens=120, overlap_tokens=10)
    code_chunks = [c for c in chunks if "```python" in c.content]
    assert len(code_chunks) == 1
    assert code_chunks[0].content.endswith("```")
    assert code_chunks[0].heading_path == ("Setup",)
    for c in chunks:
        assert doc.content[c.start_char : c.end_char] == c.content


def test_oversized_paragraph_splits_with_exact_slices() -> None:
    long_para = " ".join(f"word{i}" for i in range(180))
    doc = DocumentInput(tenant_id="t1", source_path="long.md", content=f"# Big\n\n{long_para}\n")
    chunks = MarkdownChunker().chunk(doc, max_tokens=40, overlap_tokens=8)
    assert len(chunks) >= 3
    for c in chunks:
        assert doc.content[c.start_char : c.end_char] == c.content


def test_chunker_registry_lookup() -> None:
    reg = build_default_registry()
    assert reg.names() == ["markdown"]
    assert reg.get("markdown").name == "markdown"
