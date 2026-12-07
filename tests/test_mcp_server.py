"""Tests for contextd thin JSON-RPC 2.0 MCP server."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

import contextd
from contextd.chunkers.markdown import MarkdownChunker
from contextd.core.types import DocumentInput
from contextd.mcp.server import ContextdMcpServer, HttpMcpBackend, SQLiteMcpBackend
from contextd.providers.fake import DeterministicFakeEmbedder
from contextd.stores.sqlite_store import SQLiteStore


async def test_mcp_initialize_and_tools_list(tmp_path: Path) -> None:
    backend = SQLiteMcpBackend(tmp_path / "mcp.db")
    server = ContextdMcpServer(backend)
    try:
        init_raw = await server.handle_line(
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        )
        assert init_raw is not None
        init_resp = json.loads(init_raw)
        assert init_resp["result"]["serverInfo"]["name"] == "contextd"
        assert init_resp["result"]["serverInfo"]["version"] == contextd.__version__
        assert init_resp["result"]["serverInfo"]["version"] != "0.1.0"

        notif_raw = await server.handle_line(
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        )
        assert notif_raw is None

        ping_raw = await server.handle_line(
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        )
        assert ping_raw is not None and json.loads(ping_raw)["result"] == {}

        list_raw = await server.handle_line(
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        )
        assert list_raw is not None
        tools = json.loads(list_raw)["result"]["tools"]
        names = [t["name"] for t in tools]
        assert names == ["search_context", "list_documents", "inspect_trace"]
        for t in tools:
            assert t["inputSchema"]["type"] == "object"
    finally:
        await backend.aclose()


async def test_mcp_sqlite_end_to_end_and_error_paths(tmp_path: Path) -> None:
    db_path = tmp_path / "mcp_e2e.db"
    store = SQLiteStore(db_path)
    doc = DocumentInput(
        tenant_id="default",
        source_path="ops/nebula.md",
        content="# Nebula\n\nRPC port is 19472.\n\nHTTP 409 means LEASE_EPOCH_CONFLICT.\n",
    )
    chunks = MarkdownChunker().chunk(doc)
    vecs = await DeterministicFakeEmbedder().embed([c.content for c in chunks])
    await store.upsert_document(doc, chunks, vecs)
    await store.close()

    backend = SQLiteMcpBackend(db_path, tenant="default", provider="fake")
    server = ContextdMcpServer(backend)
    try:
        docs_resp = await server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "list_documents", "arguments": {"limit": 10}},
            }
        )
        assert docs_resp is not None
        assert docs_resp["result"]["structuredContent"]["count"] == 1

        search_resp = await server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "search_context",
                    "arguments": {"query": "Nebula 19472", "mode": "hybrid_rerank", "top_k": 3},
                },
            }
        )
        assert search_resp is not None
        sc = search_resp["result"]["structuredContent"]
        assert "19472" in sc["context_text"]
        trace_id = sc["trace_id"]
        assert trace_id

        trace_resp = await server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "inspect_trace", "arguments": {"trace_id": trace_id}},
            }
        )
        assert trace_resp is not None
        tr_data = trace_resp["result"]["structuredContent"]
        assert tr_data["trace_id"] == trace_id
        assert "stage_timings_ms" in tr_data
        assert "dropped_chunks" in tr_data

        # Unknown tool -> JSON-RPC -32602
        unk_tool = await server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "nope", "arguments": {}},
            }
        )
        assert unk_tool is not None and unk_tool["error"]["code"] == -32602

        # Unknown method -> JSON-RPC -32601
        unk_method = await server.handle_request(
            {"jsonrpc": "2.0", "id": 14, "method": "resources/list"}
        )
        assert unk_method is not None and unk_method["error"]["code"] == -32601

        # Malformed JSON -> -32700
        bad_json = await server.handle_line("{not valid")
        assert bad_json is not None and json.loads(bad_json)["error"]["code"] == -32700

        # Missing trace -> isError=True
        missing_tr = await server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "inspect_trace", "arguments": {"trace_id": "missing-id"}},
            }
        )
        assert missing_tr is not None and missing_tr["result"]["isError"] is True
    finally:
        await backend.aclose()


async def test_mcp_http_backend_with_mock_transport() -> None:
    seen: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization", "")))
        if request.url.path == "/v1/documents":
            return httpx.Response(200, json={"items": [{"doc_id": "d1"}], "next_cursor": None})
        if request.url.path == "/v1/retrieve":
            return httpx.Response(
                200,
                json={
                    "trace_id": "tr-http-1",
                    "mode": "hybrid_rerank",
                    "context_text": "[doc.md] port 19472",
                    "packed_chunks": [{"citation": "[doc.md | #1 | chars 0..10]"}],
                    "dropped_chunks": [],
                    "token_stats": {"packed_tokens_total": 12},
                },
            )
        if request.url.path == "/v1/traces/tr-http-1":
            return httpx.Response(200, json={"trace_id": "tr-http-1", "dropped_chunks": []})
        return httpx.Response(404, json={"detail": "not found"})

    backend = HttpMcpBackend(
        "http://127.0.0.1:8010",
        "ctx-secret",
        transport=httpx.MockTransport(handler),
    )
    try:
        docs: dict[str, Any] = await backend.list_documents(limit=5)
        assert len(docs["items"]) == 1
        search = await backend.search_context("port")
        assert search["trace_id"] == "tr-http-1"
        assert search["citations"] == ["[doc.md | #1 | chars 0..10]"]
        trace = await backend.inspect_trace("tr-http-1")
        assert trace["trace_id"] == "tr-http-1"
        assert all(auth == "Bearer ctx-secret" for _, _, auth in seen)
    finally:
        await backend.aclose()
