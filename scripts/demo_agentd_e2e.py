"""Cross-service E2E demo: contextd ingest -> agentd task -> knowledge_search -> trace verify."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from typing import Any

import httpx

from contextd.core.types import RetrievalTrace
from contextd.tracing.writer import TraceWriter

_SYNTHETIC_DOC = """# Nebula Internal RPC & Lease Protocol

## Service Endpoint & Port
- Internal RPC listening port: `19472` (TCP/mTLS).
- Lease status health path: `/internal/v2/lease-status`.

## Error Codes
- `409` (`LEASE_EPOCH_CONFLICT`): Rejected due to stale fencing epoch.
  Refresh the lease epoch via `/internal/v2/lease-status` before retrying.
- `429` (`TENANT_QUOTA_EXCEEDED`): Caller exceeded per-tenant RPS allowance.
"""


async def run_e2e(
    *,
    contextd_url: str,
    contextd_key: str,
    agentd_url: str,
    agentd_key: str,
    budget: float = 90.0,
    trace_out: str = "",
) -> dict[str, Any]:
    ctx_headers = {"Authorization": f"Bearer {contextd_key}"}
    agd_headers = {"Authorization": f"Bearer {agentd_key}"}

    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0)) as client:
        # 1. Ingest synthetic knowledge doc into contextd
        ingest_resp = await client.post(
            f"{contextd_url.rstrip('/')}/v1/documents",
            headers=ctx_headers,
            json={
                "source_path": "internal/nebula_protocol.md",
                "content": _SYNTHETIC_DOC,
                "metadata": {"suite": "stage5_e2e"},
            },
        )
        if ingest_resp.status_code >= 400:
            raise RuntimeError(
                f"contextd ingest failed HTTP {ingest_resp.status_code}: {ingest_resp.text}"
            )
        ingest_data = ingest_resp.json()

        # 2. Submit task to agentd
        prompt = (
            "请先调用 knowledge_search 工具查询内部知识库，"
            "确认 Nebula 内部协议端口和错误码 409 的含义，"
            "并在最终回答中同时给出精确端口、错误码含义以及 knowledge_search 返回的 trace_id。"
        )
        submit_resp = await client.post(
            f"{agentd_url.rstrip('/')}/v1/tasks",
            headers=agd_headers,
            json={"input": prompt},
        )
        if submit_resp.status_code != 202:
            raise RuntimeError(
                f"agentd submit failed HTTP {submit_resp.status_code}: {submit_resp.text}"
            )
        task_id = str(submit_resp.json()["id"])

        # 3. Poll until terminal status
        deadline = time.monotonic() + budget
        detail: dict[str, Any] = {}
        while time.monotonic() < deadline:
            poll_resp = await client.get(
                f"{agentd_url.rstrip('/')}/v1/tasks/{task_id}",
                headers=agd_headers,
            )
            if poll_resp.status_code >= 400:
                raise RuntimeError(
                    f"agentd poll failed HTTP {poll_resp.status_code}: {poll_resp.text}"
                )
            detail = poll_resp.json()
            if detail.get("status") in {"succeeded", "failed", "cancelled", "timeout"}:
                break
            await asyncio.sleep(0.5)

        if detail.get("status") != "succeeded":
            raise RuntimeError(
                f"agentd task did not succeed: {json.dumps(detail, ensure_ascii=False)}"
            )

        tool_calls = detail.get("tool_calls", [])
        ks_calls = [tc for tc in tool_calls if tc.get("tool_name") == "knowledge_search"]
        if not ks_calls:
            raise RuntimeError(f"knowledge_search was not called! tool_calls={tool_calls}")
        first_ks = ks_calls[0]
        if first_ks.get("status") != "ok":
            raise RuntimeError(f"knowledge_search failed: {first_ks}")

        ks_result = first_ks.get("result") or {}
        contextd_trace_id = str(ks_result.get("trace_id", "")).strip()
        if not contextd_trace_id:
            raise RuntimeError(f"Missing contextd trace_id in tool_call result: {ks_result}")

        output = str(detail.get("output") or "")
        assert "19472" in output, f"Expected port 19472 in output, got: {output}"
        assert "409" in output and "LEASE_EPOCH_CONFLICT" in output, (
            f"Expected 409/LEASE_EPOCH_CONFLICT in output, got: {output}"
        )
        assert contextd_trace_id in output, (
            f"Expected contextd trace_id {contextd_trace_id} in output, got: {output}"
        )

        # 4. Verify retrieval trace persisted in contextd
        tr_resp = await client.get(
            f"{contextd_url.rstrip('/')}/v1/traces/{contextd_trace_id}",
            headers=ctx_headers,
        )
        if tr_resp.status_code != 200:
            raise RuntimeError(
                f"contextd trace lookup failed HTTP {tr_resp.status_code}: {tr_resp.text}"
            )
        trace_obj = RetrievalTrace.model_validate(tr_resp.json())
        if not trace_obj.packed_chunks:
            raise RuntimeError("contextd trace has empty packed_chunks")

        if trace_out:
            TraceWriter(trace_out).append(trace_obj)

        return {
            "ingest": ingest_data,
            "agentd_task_id": task_id,
            "agentd_status": detail["status"],
            "agentd_output": output,
            "tool_calls_count": len(tool_calls),
            "knowledge_search_duration_ms": first_ks.get("duration_ms"),
            "contextd_trace_id": contextd_trace_id,
            "contextd_stage_timings_ms": trace_obj.stage_timings_ms,
            "contextd_token_stats": trace_obj.token_stats.model_dump(mode="json"),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run contextd <-> agentd cross-service E2E")
    parser.add_argument(
        "--contextd-url", default=os.environ.get("CONTEXTD_URL", "http://127.0.0.1:8010")
    )
    parser.add_argument("--contextd-key", default=os.environ.get("CONTEXTD_API_KEY", ""))
    parser.add_argument(
        "--agentd-url", default=os.environ.get("AGENTD_URL", "http://127.0.0.1:8000")
    )
    parser.add_argument("--agentd-key", default=os.environ.get("AGENTD_API_KEY", ""))
    parser.add_argument("--budget", type=float, default=90.0)
    parser.add_argument("--trace-out", default="")
    args = parser.parse_args(argv)
    if not args.contextd_key or not args.agentd_key:
        raise SystemExit(
            "Both --contextd-key (CONTEXTD_API_KEY) and --agentd-key (AGENTD_API_KEY) are required"
        )
    summary = asyncio.run(
        run_e2e(
            contextd_url=args.contextd_url,
            contextd_key=args.contextd_key,
            agentd_url=args.agentd_url,
            agentd_key=args.agentd_key,
            budget=args.budget,
            trace_out=args.trace_out,
        )
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
