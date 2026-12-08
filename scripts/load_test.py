"""Async load & throughput benchmark for contextd HTTP API."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
from pathlib import Path
from typing import Any

import httpx

from contextd.diagnostics.analyzer import chunk_matches_span
from contextd.diagnostics.models import EvalSample
from contextd.schemas import RetrieveResponse


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return round(sorted_vals[idx], 2)


def _load_bench() -> tuple[list[tuple[str, str]], list[EvalSample]]:
    bench_dir = Path("benchmarks")
    manifest = json.loads((bench_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    commit = str(manifest["commit"])
    cache_dir = bench_dir / ".cache" / f"fastapi_{commit[:8]}"
    docs: list[tuple[str, str]] = []
    for rel in manifest["files"]:
        fp = cache_dir / rel
        if fp.exists():
            docs.append((str(rel), fp.read_text(encoding="utf-8")))
    samples = [
        EvalSample.model_validate_json(line)
        for line in (bench_dir / "samples.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    test_samples = [s for s in samples if s.split == "test"]
    return docs, test_samples


async def _ingest_docs(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    docs: list[tuple[str, str]],
) -> dict[str, Any]:
    t0 = time.perf_counter()
    total_chunks = 0
    errors = 0
    for rel, content in docs:
        resp = await client.post(
            "/v1/documents",
            headers=headers,
            json={"source_path": rel, "content": content},
        )
        if resp.status_code >= 400:
            errors += 1
        else:
            total_chunks += int(resp.json().get("chunk_count", 0))
    wall_s = max(1e-6, time.perf_counter() - t0)
    return {
        "docs": len(docs),
        "chunks": total_chunks,
        "errors": errors,
        "wall_s": round(wall_s, 3),
        "chunks_per_s": round(total_chunks / wall_s, 2),
    }


async def _run_concurrent_retrieve(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    queries: list[str],
    *,
    total_requests: int,
    concurrency: int,
) -> dict[str, Any]:
    sem = asyncio.Semaphore(concurrency)
    latencies_ms: list[float] = []
    errors = 0

    async def one(idx: int) -> None:
        nonlocal errors
        q = queries[idx % len(queries)]
        async with sem:
            t0 = time.perf_counter()
            try:
                resp = await client.post(
                    "/v1/retrieve",
                    headers=headers,
                    json={"query": q, "mode": "hybrid_rerank", "top_k": 5, "max_tokens": 1500},
                )
                if resp.status_code >= 400:
                    errors += 1
                else:
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            except Exception:
                errors += 1

    t_start = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(total_requests)))
    wall_s = max(1e-6, time.perf_counter() - t_start)
    latencies_ms.sort()
    qps = total_requests / wall_s
    avg_ms = sum(latencies_ms) / max(1, len(latencies_ms))
    littles_expected_ms = (concurrency / max(1e-6, qps)) * 1000.0
    return {
        "requests": total_requests,
        "concurrency": concurrency,
        "errors": errors,
        "error_rate": round(errors / max(1, total_requests), 4),
        "wall_s": round(wall_s, 3),
        "qps": round(qps, 2),
        "avg_ms": round(avg_ms, 2),
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "p99_ms": _percentile(latencies_ms, 99),
        "littles_law_ms": round(littles_expected_ms, 2),
    }


async def _run_budget_sweep(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    samples: list[EvalSample],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for max_tok in (500, 1000, 2000, 4000):
        cand_sum = 0
        pack_sum = 0
        hits = 0
        for s in samples:
            resp = await client.post(
                "/v1/retrieve",
                headers=headers,
                json={
                    "query": s.query,
                    "mode": "hybrid_rerank",
                    "top_k": 5,
                    "max_tokens": max_tok,
                },
            )
            resp.raise_for_status()
            parsed = RetrieveResponse.model_validate(resp.json())
            cand_sum += parsed.token_stats.candidate_tokens_total
            pack_sum += parsed.token_stats.packed_tokens_total
            packed_chunks = [p.chunk for p in parsed.packed_chunks]
            if all(
                any(chunk_matches_span(ch, sp) for ch in packed_chunks) for sp in s.expected_spans
            ):
                hits += 1
        n = max(1, len(samples))
        avg_cand = cand_sum / n
        avg_pack = pack_sum / n
        save_pct = (1.0 - (avg_pack / avg_cand)) * 100.0 if avg_cand > 0 else 0.0
        results.append(
            {
                "max_tokens": max_tok,
                "samples": len(samples),
                "avg_candidate_tokens": round(avg_cand, 2),
                "avg_packed_tokens": round(avg_pack, 2),
                "avg_saved_pct": round(save_pct, 2),
                "pack_hit_rate": round(hits / n, 4),
            }
        )
    return results


def _build_synthetic_docs(target_chunks: int) -> list[tuple[str, str]]:
    """Build synthetic multi-section Markdown docs yielding ~target_chunks chunks."""
    chunks_per_doc = 25
    doc_count = max(1, (target_chunks + chunks_per_doc - 1) // chunks_per_doc)
    docs: list[tuple[str, str]] = []
    for d in range(doc_count):
        sections = [
            f"## Topic {d}-{s}\n\n"
            f"FastAPI dependency injection CORSMiddleware pgvector GIN search {d}-{s}. "
            + ("Synthetic benchmark payload sentence for throughput testing. " * 6)
            for s in range(chunks_per_doc)
        ]
        docs.append((f"_scale_synthetic/doc_{d:04d}.md", "\n\n".join(sections)))
    return docs


async def _cleanup_synthetic_docs(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    prefixes: set[str],
) -> int:
    deleted = 0
    cursor: str | None = None
    while True:
        params: dict[str, str | int] = {"limit": 100}
        if cursor:
            params["cursor"] = cursor
        resp = await client.get("/v1/documents", headers=headers, params=params)
        if resp.status_code >= 400:
            break
        body = resp.json()
        for item in body.get("items", []):
            if item.get("source_path") in prefixes:
                dr = await client.delete(f"/v1/documents/{item['doc_id']}", headers=headers)
                if dr.status_code < 400:
                    deleted += 1
        cursor = body.get("next_cursor")
        if not cursor:
            break
    return deleted


async def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    docs, test_samples = _load_bench()
    queries = [s.query for s in test_samples] or ["FastAPI dependency injection"]
    headers = {"Authorization": f"Bearer {args.api_key}"}

    limits = httpx.Limits(max_connections=100, max_keepalive_connections=50)
    async with httpx.AsyncClient(
        base_url=args.url.rstrip("/"),
        timeout=httpx.Timeout(args.budget),
        limits=limits,
    ) as client:
        if args.scale_chunks > 0:
            syn_docs = _build_synthetic_docs(args.scale_chunks)
            syn_paths = {rel for rel, _ in syn_docs}
            try:
                ingest_res = await _ingest_docs(client, headers, syn_docs)
                scale_runs = [
                    await _run_concurrent_retrieve(
                        client,
                        headers,
                        queries,
                        total_requests=200,
                        concurrency=conc,
                    )
                    for conc in (10, 50)
                ]
            finally:
                cleaned = await _cleanup_synthetic_docs(client, headers, syn_paths)
            return {
                "mode": "scale",
                "target_chunks": args.scale_chunks,
                "ingest": ingest_res,
                "cleaned_docs": cleaned,
                "concurrency_sweep": scale_runs,
            }

        ingest_res = await _ingest_docs(client, headers, docs)
        if args.mode == "bailian":
            cloud_res = await _run_concurrent_retrieve(
                client,
                headers,
                queries[:10],
                total_requests=20,
                concurrency=5,
            )
            return {"mode": "bailian", "ingest": ingest_res, "retrieve_20_at_5": cloud_res}

        concurrency_runs = []
        for conc in (10, 20, 50):
            concurrency_runs.append(
                await _run_concurrent_retrieve(
                    client,
                    headers,
                    queries,
                    total_requests=200,
                    concurrency=conc,
                )
            )
        budget_curve = await _run_budget_sweep(client, headers, test_samples)
        return {
            "mode": "fake",
            "ingest": ingest_res,
            "concurrency_sweep": concurrency_runs,
            "budget_curve": budget_curve,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load test contextd HTTP API")
    parser.add_argument("--url", default="http://127.0.0.1:8010")
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--mode", choices=["fake", "bailian"], default="fake")
    parser.add_argument("--budget", type=float, default=60.0)
    parser.add_argument("--out", default="")
    parser.add_argument("--scale-chunks", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        docs, test_samples = _load_bench()
        if args.mode == "bailian":
            est_retrieve = 20
        else:
            est_retrieve = 200 * 3 + len(test_samples) * 4
        estimate = {
            "dry_run": True,
            "mode": args.mode,
            "ingest_docs": len(docs),
            "test_samples": len(test_samples),
            "estimated_http_requests": len(docs) + est_retrieve,
        }
        print(json.dumps(estimate, ensure_ascii=False, indent=2))
        return 0
    summary = asyncio.run(run_benchmark(args))
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
