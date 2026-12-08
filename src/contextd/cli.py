"""Command-line interface for offline ingestion and diagnosable retrieval."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
from typing import Literal, cast

from .chunkers.markdown import MarkdownChunker
from .config import Settings
from .core.types import DocumentInput, RetrievalMode, format_chunk_for_retrieval
from .mcp.server import ContextdMcpServer, HttpMcpBackend, McpBackend, SQLiteMcpBackend, serve_stdio
from .providers.factory import build_providers
from .retrieval.pipeline import RetrievalPipeline
from .stores.sqlite_store import SQLiteStore
from .tracing.writer import TraceWriter

ProviderName = Literal["fake", "bailian", "onnx_local"]


def _load_markdown_files(directory: str) -> list[tuple[str, str]]:
    root_dir = Path(directory)
    items: list[tuple[str, str]] = []
    for file_path in sorted(root_dir.rglob("*.md")):
        rel = str(file_path.relative_to(root_dir)).replace("\\", "/")
        items.append((rel, file_path.read_text(encoding="utf-8")))
    return items


async def _cmd_ingest(args: argparse.Namespace) -> dict[str, object]:
    base = Settings(provider=cast(ProviderName, args.provider))
    embedder, _ = build_providers(base)
    store = SQLiteStore(args.db)
    chunker = MarkdownChunker()
    loaded_files = _load_markdown_files(args.directory)

    ingested = 0
    skipped = 0
    chunks_total = 0
    try:
        for rel, text in loaded_files:
            doc = DocumentInput(tenant_id=args.tenant, source_path=rel, content=text)
            chunks = chunker.chunk(doc)
            if not chunks:
                continue
            embeddings = await embedder.embed([format_chunk_for_retrieval(c) for c in chunks])
            _, was_skipped = await store.upsert_document(doc, chunks, embeddings)
            if was_skipped:
                skipped += 1
            else:
                ingested += 1
            chunks_total += len(chunks)
    finally:
        await store.close()

    return {
        "files_found": len(loaded_files),
        "ingested": ingested,
        "skipped": skipped,
        "chunks_total": chunks_total,
        "provider": args.provider,
    }


async def _cmd_query(args: argparse.Namespace) -> dict[str, object]:
    base = Settings(provider=cast(ProviderName, args.provider))
    embedder, reranker = build_providers(base)
    store = SQLiteStore(args.db)
    pipeline = RetrievalPipeline(store, embedder, reranker, rrf_k=base.rrf_k)
    try:
        pack_res, trace = await pipeline.retrieve(
            args.tenant,
            args.text,
            mode=cast(RetrievalMode, args.mode),
            top_k=args.top_k,
            max_tokens=args.max_tokens,
        )
    finally:
        await store.close()

    if args.trace_out:
        TraceWriter(args.trace_out).append(trace)

    return {
        "trace_id": trace.trace_id,
        "mode": trace.mode,
        "packed_count": len(pack_res.packed_chunks),
        "dropped_count": len(pack_res.dropped_chunks),
        "dropped_reasons": [d.reason for d in pack_res.dropped_chunks],
        "token_stats": trace.token_stats.model_dump(),
        "stage_timings_ms": trace.stage_timings_ms,
        "citations": [p.citation for p in pack_res.packed_chunks],
    }


async def _cmd_mcp(args: argparse.Namespace) -> None:
    api_url = str(args.api_url or os.environ.get("CONTEXTD_API_URL", "")).strip()
    api_key = str(args.api_key or os.environ.get("CONTEXTD_API_KEY", "")).strip()
    backend: McpBackend
    if api_url:
        backend = HttpMcpBackend(api_url, api_key)
    else:
        backend = SQLiteMcpBackend(
            args.db,
            tenant=args.tenant,
            provider=cast(ProviderName, args.provider),
        )
    server = ContextdMcpServer(backend)
    try:
        await serve_stdio(server)
    finally:
        await backend.aclose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="contextd")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="Ingest markdown directory into SQLiteStore")
    p_ingest.add_argument("directory", help="Directory containing .md files")
    p_ingest.add_argument("--db", default="contextd.db")
    p_ingest.add_argument("--tenant", default="default")
    p_ingest.add_argument("--provider", choices=["fake", "bailian", "onnx_local"], default="fake")

    p_query = sub.add_parser("query", help="Run retrieval pipeline against SQLiteStore")
    p_query.add_argument("text", help="Query string")
    p_query.add_argument("--db", default="contextd.db")
    p_query.add_argument("--tenant", default="default")
    p_query.add_argument("--provider", choices=["fake", "bailian", "onnx_local"], default="fake")
    p_query.add_argument(
        "--mode",
        choices=["bm25_only", "dense_only", "hybrid", "hybrid_rerank"],
        default="hybrid_rerank",
    )
    p_query.add_argument("--top-k", type=int, default=5)
    p_query.add_argument("--max-tokens", type=int, default=1500)
    p_query.add_argument("--trace-out", default="")
    p_mcp = sub.add_parser("mcp", help="Run thin JSON-RPC 2.0 MCP server over stdio")
    p_mcp.add_argument("--db", default="contextd.db")
    p_mcp.add_argument("--api-url", default="")
    p_mcp.add_argument("--api-key", default="")
    p_mcp.add_argument("--tenant", default="default")
    p_mcp.add_argument("--provider", choices=["fake", "bailian", "onnx_local"], default="fake")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "mcp":
        asyncio.run(_cmd_mcp(args))
        return 0
    if args.command == "ingest":
        out = asyncio.run(_cmd_ingest(args))
    else:
        out = asyncio.run(_cmd_query(args))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
