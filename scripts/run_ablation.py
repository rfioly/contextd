"""Run reproducible ablation benchmark on frozen FastAPI docs dev/test split."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Literal, cast

from contextd.chunkers.markdown import MarkdownChunker
from contextd.config import Settings
from contextd.core.types import DocumentInput, RetrievalMode, RetrievalTrace
from contextd.diagnostics.analyzer import DiagnosticAnalyzer
from contextd.diagnostics.models import DiagnosticReport, EvalSample
from contextd.providers.factory import build_providers
from contextd.retrieval.pipeline import RetrievalPipeline
from contextd.stores.sqlite_store import SQLiteStore
from contextd.tracing.writer import TraceWriter


def _load_manifest_and_samples(
    split: Literal["dev", "test", "all"],
) -> tuple[Path, list[tuple[str, str]], list[EvalSample]]:
    bench_dir = Path("benchmarks")
    manifest = json.loads((bench_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    commit = str(manifest["commit"])
    cache_dir = bench_dir / ".cache" / f"fastapi_{commit[:8]}"
    docs: list[tuple[str, str]] = []
    for rel in manifest["files"]:
        fp = cache_dir / rel
        if not fp.exists():
            raise FileNotFoundError(f"Missing cached doc {fp}; run benchmarks/fetch_docs.py first")
        docs.append((str(rel), fp.read_text(encoding="utf-8")))

    samples: list[EvalSample] = []
    for line in (bench_dir / "samples.jsonl").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        s = EvalSample.model_validate_json(line)
        if split == "all" or s.split == split:
            samples.append(s)
    return cache_dir, docs, samples


async def _run(args: argparse.Namespace) -> dict[str, object]:
    split = cast(Literal["dev", "test", "all"], args.split)
    _, docs, samples = _load_manifest_and_samples(split)

    provider_name = cast(Literal["fake", "bailian", "onnx_local"], args.provider)
    settings = Settings(provider=provider_name)
    embedder, reranker = build_providers(settings)

    db_path = Path(args.db or f"/tmp/contextd_ablation_{provider_name}.db")
    store = SQLiteStore(db_path)
    chunker = MarkdownChunker()
    try:
        for rel, content in docs:
            doc = DocumentInput(tenant_id="bench", source_path=rel, content=content)
            chunks = chunker.chunk(doc, max_tokens=400, overlap_tokens=40)
            existing = await store.list_chunks("bench")
            already = {c.source_path for c in existing}
            if rel in already:
                continue
            embeddings = await embedder.embed([c.content for c in chunks])
            await store.upsert_document(doc, chunks, embeddings)

        pipeline = RetrievalPipeline(store, embedder, reranker, rrf_k=settings.rrf_k)
        analyzer = DiagnosticAnalyzer()

        configs: list[tuple[str, RetrievalMode, int]] = [
            ("bm25_only@1500", "bm25_only", 1500),
            ("dense_only@1500", "dense_only", 1500),
            ("hybrid@1500", "hybrid", 1500),
            ("hybrid_rerank@1500", "hybrid_rerank", 1500),
            ("hybrid_rerank@500", "hybrid_rerank", 500),
            ("hybrid_rerank@1000", "hybrid_rerank", 1000),
            ("hybrid_rerank@2000", "hybrid_rerank", 2000),
        ]

        reports: dict[str, DiagnosticReport] = {}
        all_traces: list[RetrievalTrace] = []
        for label, mode, max_tok in configs:
            rep, traces = await analyzer.evaluate(
                pipeline,
                store,
                "bench",
                samples,
                dataset_name="fastapi_docs_0124309e",
                split=split,
                mode=mode,
                top_k=5,
                candidate_k=20,
                max_tokens=max_tok,
            )
            reports[label] = rep
            if label == "hybrid_rerank@1500":
                all_traces.extend(traces)
    finally:
        await store.close()

    if args.trace_out:
        writer = TraceWriter(args.trace_out)
        for tr in all_traces:
            writer.append(tr)

    summary = {
        label: {
            "mode": rep.mode,
            "max_tokens": rep.max_tokens,
            "total_samples": rep.total_samples,
            "recall_at_5": rep.recall_at_5,
            "recall_at_10": rep.recall_at_10,
            "mrr": rep.mrr,
            "ndcg_at_10": rep.ndcg_at_10,
            "pack_hit_rate": rep.pack_hit_rate,
            "avg_total_ms": rep.avg_total_ms,
            "avg_packed_tokens": rep.avg_packed_tokens,
            "stage_breakdown": rep.stage_breakdown,
        }
        for label, rep in reports.items()
    }
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run contextd ablation benchmark")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--provider", choices=["fake", "bailian"], default="fake")
    parser.add_argument("--db", default="")
    parser.add_argument("--out", default="artifacts/ablation.json")
    parser.add_argument("--trace-out", default="")
    args = parser.parse_args(argv)
    summary = asyncio.run(_run(args))
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
