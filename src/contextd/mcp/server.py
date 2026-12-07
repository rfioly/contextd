"""Pure-async JSON-RPC 2.0 MCP server for contextd (stdio + HTTP/SQLite backends)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Literal, Protocol, cast

import httpx

from .. import __version__
from ..config import Settings
from ..core.types import RetrievalMode
from ..providers.factory import build_providers
from ..retrieval.pipeline import RetrievalPipeline
from ..stores.sqlite_store import SQLiteStore

_SUPPORTED_MODES: tuple[str, ...] = ("bm25_only", "dense_only", "hybrid", "hybrid_rerank")


class McpBackend(Protocol):
    """Backend abstraction for MCP tool execution."""

    async def search_context(
        self,
        query: str,
        *,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        max_tokens: int = 1500,
    ) -> dict[str, Any]: ...

    async def list_documents(self, *, limit: int = 20) -> dict[str, Any]: ...

    async def inspect_trace(self, trace_id: str) -> dict[str, Any]: ...

    async def aclose(self) -> None: ...


class SQLiteMcpBackend:
    """Local SQLite backend for offline MCP usage and tests."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        tenant: str = "default",
        provider: Literal["fake", "bailian", "onnx_local"] = "fake",
    ) -> None:
        self._tenant = tenant
        self._store = SQLiteStore(db_path)
        settings = Settings(provider=provider)
        embedder, reranker = build_providers(settings)
        self._pipeline = RetrievalPipeline(self._store, embedder, reranker, rrf_k=settings.rrf_k)

    async def search_context(
        self,
        query: str,
        *,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        max_tokens: int = 1500,
    ) -> dict[str, Any]:
        pack_res, trace = await self._pipeline.retrieve(
            self._tenant,
            query,
            mode=mode,
            top_k=top_k,
            max_tokens=max_tokens,
        )
        await self._store.save_trace(trace)
        return {
            "trace_id": trace.trace_id,
            "mode": trace.mode,
            "context_text": pack_res.context_text,
            "citations": [p.citation for p in pack_res.packed_chunks],
            "packed_count": len(pack_res.packed_chunks),
            "dropped_count": len(pack_res.dropped_chunks),
            "token_stats": trace.token_stats.model_dump(mode="json"),
        }

    async def list_documents(self, *, limit: int = 20) -> dict[str, Any]:
        items = await self._store.list_documents(self._tenant, limit=limit)
        return {"items": items, "count": len(items)}

    async def inspect_trace(self, trace_id: str) -> dict[str, Any]:
        trace = await self._store.get_trace(self._tenant, trace_id)
        if trace is None:
            raise LookupError(f"Trace not found: {trace_id}")
        return trace.model_dump(mode="json")

    async def aclose(self) -> None:
        await self._store.close()


class HttpMcpBackend:
    """HTTP backend proxying MCP calls to a running contextd FastAPI server."""

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        budget: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = api_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(budget),
            transport=transport,
        )

    async def search_context(
        self,
        query: str,
        *,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        max_tokens: int = 1500,
    ) -> dict[str, Any]:
        resp = await self._client.post(
            f"{self._base_url}/v1/retrieve",
            headers=self._headers,
            json={
                "query": query,
                "mode": mode,
                "top_k": top_k,
                "max_tokens": max_tokens,
            },
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"contextd retrieve failed HTTP {resp.status_code}: {resp.text[:300]}"
            )
        data = cast(dict[str, Any], resp.json())
        packed = data.get("packed_chunks", [])
        citations = [
            p.get("citation", "") for p in packed if isinstance(p, dict) and p.get("citation")
        ]
        return {
            "trace_id": data.get("trace_id", ""),
            "mode": data.get("mode", mode),
            "context_text": data.get("context_text", ""),
            "citations": citations,
            "packed_count": len(packed),
            "dropped_count": len(data.get("dropped_chunks", [])),
            "token_stats": data.get("token_stats", {}),
        }

    async def list_documents(self, *, limit: int = 20) -> dict[str, Any]:
        resp = await self._client.get(
            f"{self._base_url}/v1/documents",
            headers=self._headers,
            params={"limit": max(1, min(limit, 100))},
        )
        if resp.status_code >= 400:
            raise RuntimeError(
                f"contextd list_documents failed HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return cast(dict[str, Any], resp.json())

    async def inspect_trace(self, trace_id: str) -> dict[str, Any]:
        resp = await self._client.get(
            f"{self._base_url}/v1/traces/{trace_id}",
            headers=self._headers,
        )
        if resp.status_code == 404:
            raise LookupError(f"Trace not found: {trace_id}")
        if resp.status_code >= 400:
            raise RuntimeError(
                f"contextd inspect_trace failed HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return cast(dict[str, Any], resp.json())

    async def aclose(self) -> None:
        await self._client.aclose()


_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "name": "search_context",
        "description": ("Search contextd knowledge base and return packed context with trace_id."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "description": "Search query text."},
                "mode": {
                    "type": "string",
                    "enum": list(_SUPPORTED_MODES),
                    "default": "hybrid_rerank",
                },
                "top_k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 5},
                "max_tokens": {"type": "integer", "minimum": 1, "maximum": 32000, "default": 1500},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_documents",
        "description": "List ingested documents for the active contextd tenant.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "inspect_trace",
        "description": "Inspect retrieval trace timings, scores and dropped_chunks reasons.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "trace_id": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Retrieval trace ID.",
                },
            },
            "required": ["trace_id"],
            "additionalProperties": False,
        },
    },
]


def _jsonrpc_ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


class ContextdMcpServer:
    """Thin MCP JSON-RPC 2.0 dispatcher."""

    def __init__(self, backend: McpBackend) -> None:
        self._backend = backend

    async def handle_request(self, message: dict[str, Any]) -> dict[str, Any] | None:
        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        # JSON-RPC notifications (no id) never produce a response.
        if req_id is None:
            return None

        if not isinstance(method, str):
            return _jsonrpc_error(req_id, -32600, "Invalid Request: missing method")

        if method == "initialize":
            return _jsonrpc_ok(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "contextd", "version": __version__},
                },
            )
        if method == "ping":
            return _jsonrpc_ok(req_id, {})
        if method == "tools/list":
            return _jsonrpc_ok(req_id, {"tools": _TOOLS_SCHEMA})
        if method == "tools/call":
            if not isinstance(params, dict):
                return _jsonrpc_error(req_id, -32602, "Invalid params")
            return await self._handle_tool_call(req_id, params)
        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    async def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        tool_name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(tool_name, str) or not isinstance(args, dict):
            return _jsonrpc_error(req_id, -32602, "Invalid tool call params")

        try:
            if tool_name == "search_context":
                query = args.get("query")
                if not isinstance(query, str) or not query.strip():
                    return _jsonrpc_error(req_id, -32602, "Missing required argument: query")
                mode_raw = str(args.get("mode", "hybrid_rerank"))
                if mode_raw not in _SUPPORTED_MODES:
                    return _jsonrpc_error(req_id, -32602, f"Unsupported mode: {mode_raw}")
                top_k = int(args.get("top_k", 5))
                max_tokens = int(args.get("max_tokens", 1500))
                data = await self._backend.search_context(
                    query,
                    mode=cast(RetrievalMode, mode_raw),
                    top_k=top_k,
                    max_tokens=max_tokens,
                )
            elif tool_name == "list_documents":
                limit = int(args.get("limit", 20))
                data = await self._backend.list_documents(limit=limit)
            elif tool_name == "inspect_trace":
                trace_id = args.get("trace_id")
                if not isinstance(trace_id, str) or not trace_id.strip():
                    return _jsonrpc_error(req_id, -32602, "Missing required argument: trace_id")
                data = await self._backend.inspect_trace(trace_id)
            else:
                return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}")
        except Exception as exc:
            err_payload = {"error": str(exc)}
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [
                        {"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}
                    ],
                    "structuredContent": err_payload,
                    "isError": True,
                },
            )

        return _jsonrpc_ok(
            req_id,
            {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data,
                "isError": False,
            },
        )

    async def handle_line(self, raw_line: str) -> str | None:
        stripped = raw_line.strip()
        if not stripped:
            return None
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return json.dumps(
                _jsonrpc_error(None, -32700, f"Parse error: {exc}"), ensure_ascii=False
            )
        if not isinstance(payload, dict):
            return json.dumps(_jsonrpc_error(None, -32600, "Invalid Request"), ensure_ascii=False)
        resp = await self.handle_request(payload)
        if resp is None:
            return None
        return json.dumps(resp, ensure_ascii=False)


async def serve_stdio(server: ContextdMcpServer) -> None:
    """Serve newline-delimited JSON-RPC 2.0 MCP requests over stdin/stdout."""
    while True:
        raw_line = await asyncio.to_thread(sys.stdin.readline)
        if not raw_line:
            break
        reply = await server.handle_line(raw_line)
        if reply is not None:
            sys.stdout.write(reply + "\n")
            sys.stdout.flush()
