"""Run reproducible ablation benchmark on frozen FastAPI docs dev/test split."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import perf_counter
from typing import ClassVar, Literal, cast

from contextd.chunkers.markdown import MarkdownChunker
from contextd.config import Settings
from contextd.core.tokenizer import estimate_tokens
from contextd.core.types import (
    Chunk,
    DocumentInput,
    RetrievalMode,
    RetrievalTrace,
    ScoredChunk,
    TokenStats,
    format_chunk_for_retrieval,
)
from contextd.diagnostics.analyzer import DiagnosticAnalyzer, build_report
from contextd.diagnostics.models import DiagnosticReport, EvalSample
from contextd.packing.packer import ContextPacker
from contextd.protocols.provider import Embedder
from contextd.providers.factory import build_providers
from contextd.retrieval.pipeline import RetrievalPipeline
from contextd.stores.sqlite_store import SQLiteStore
from contextd.tracing.writer import TraceWriter


class _CachedEmbedder:
    """In-memory text-keyed embedding cache to avoid redundant API calls across ablation modes."""

    name: ClassVar[str] = "cached"
    dimension: ClassVar[int] = 1024

    def __init__(self, inner: Embedder) -> None:
        self._inner = inner
        self._cache: dict[str, list[float]] = {}

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._cache]
        if missing:
            vecs = await self._inner.embed(missing)
            for t, v in zip(missing, vecs, strict=True):
                self._cache[t] = v
        return [self._cache[t] for t in texts]


def _write_failures(path: Path, failures: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")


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


def _repack_traces(
    traces: Sequence[RetrievalTrace],
    all_chunks: Sequence[Chunk],
    samples: Sequence[EvalSample],
    *,
    dataset_name: str,
    split: Literal["dev", "test", "all"],
    top_k: int,
    max_tokens: int,
) -> DiagnosticReport:
    """Re-run ContextPacker locally on cached reranked/fused candidates without extra API calls."""
    chunk_map: dict[str, Chunk] = {c.chunk_id: c for c in all_chunks}
    packer = ContextPacker()
    repacked_traces: list[RetrievalTrace] = []

    for tr in traces:
        snaps = tr.reranked_candidates if tr.reranked_candidates else tr.fused_candidates
        source_kind: Literal["rerank", "rrf"] = "rerank" if tr.reranked_candidates else "rrf"
        stage_candidates = [
            ScoredChunk(
                chunk=chunk_map[s.chunk_id],
                score=s.score,
                source=source_kind,
                rank=s.rank,
                stage_scores={source_kind: s.score},
            )
            for s in snaps[:top_k]
            if s.chunk_id in chunk_map
        ]

        t0 = perf_counter()
        pack_res = packer.pack(stage_candidates, max_tokens=max_tokens)
        pack_ms = round((perf_counter() - t0) * 1000, 3)

        timings = dict(tr.stage_timings_ms)
        prev_pack = float(timings.get("pack_ms", 0.0))
        prev_total = float(timings.get("total_ms", 0.0))
        base_non_pack = max(0.0, prev_total - prev_pack)
        timings["pack_ms"] = pack_ms
        timings["total_ms"] = round(base_non_pack + pack_ms, 3)

        repacked_traces.append(
            RetrievalTrace(
                trace_id=tr.trace_id,
                tenant_id=tr.tenant_id,
                ts_utc=tr.ts_utc,
                query=tr.query,
                mode=tr.mode,
                top_k=tr.top_k,
                max_tokens=max_tokens,
                sparse_candidates=tr.sparse_candidates,
                dense_candidates=tr.dense_candidates,
                fused_candidates=tr.fused_candidates,
                reranked_candidates=tr.reranked_candidates,
                packed_chunks=pack_res.packed_chunks,
                dropped_chunks=pack_res.dropped_chunks,
                stage_timings_ms=timings,
                token_stats=TokenStats(
                    candidate_tokens_total=pack_res.candidate_tokens_total,
                    packed_tokens_total=pack_res.packed_tokens_total,
                    saved_tokens=pack_res.saved_tokens,
                    compression_ratio=pack_res.compression_ratio,
                ),
            )
        )

    return build_report(
        dataset_name=dataset_name,
        split=split,
        mode="hybrid_rerank",
        top_k=top_k,
        max_tokens=max_tokens,
        samples=samples,
        all_chunks=all_chunks,
        traces=repacked_traces,
    )


async def _run(args: argparse.Namespace) -> dict[str, object]:
    split = cast(Literal["dev", "test", "all"], args.split)
    _, docs, samples = _load_manifest_and_samples(split)

    provider_name = cast(Literal["fake", "bailian", "onnx_local"], args.provider)
    settings = Settings(provider=provider_name)
    raw_embedder, reranker = build_providers(settings)
    embedder = _CachedEmbedder(raw_embedder)

    db_path = Path(args.db or f"artifacts/_ablation_{provider_name}.db")
    store = SQLiteStore(db_path)
    chunker = MarkdownChunker()
    try:
        already = {c.source_path for c in await store.list_chunks("bench")}
        for rel, content in docs:
            if rel in already:
                continue
            doc = DocumentInput(tenant_id="bench", source_path=rel, content=content)
            chunks = chunker.chunk(doc, max_tokens=400, overlap_tokens=40)
            embeddings = await embedder.embed([format_chunk_for_retrieval(c) for c in chunks])
            await store.upsert_document(doc, chunks, embeddings)

        pipeline = RetrievalPipeline(store, embedder, reranker, rrf_k=settings.rrf_k)
        analyzer = DiagnosticAnalyzer()

        base_configs: list[tuple[str, RetrievalMode, int]] = [
            ("bm25_only@1500", "bm25_only", 1500),
            ("dense_only@1500", "dense_only", 1500),
            ("hybrid@1500", "hybrid", 1500),
            ("hybrid_rerank@1500", "hybrid_rerank", 1500),
        ]

        reports: dict[str, DiagnosticReport] = {}
        rerank_base_traces: list[RetrievalTrace] = []
        rerank_base_rep: DiagnosticReport | None = None
        for label, mode, max_tok in base_configs:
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
                rerank_base_traces.extend(traces)
                rerank_base_rep = rep

        all_chunks = await store.list_chunks("bench")
        for max_tok in (500, 1000, 2000):
            reports[f"hybrid_rerank@{max_tok}"] = _repack_traces(
                rerank_base_traces,
                all_chunks,
                samples,
                dataset_name="fastapi_docs_0124309e",
                split=split,
                top_k=5,
                max_tokens=max_tok,
            )
    finally:
        await store.close()

    if args.trace_out:
        writer = TraceWriter(args.trace_out)
        for tr in rerank_base_traces:
            writer.append(tr)

    if args.dump_failures and rerank_base_rep is not None:
        trace_by_id = {tr.trace_id: tr for tr in rerank_base_traces}
        sample_by_id = {s.sample_id: s for s in samples}
        failures: list[dict[str, object]] = []
        for diag in rerank_base_rep.samples:
            if diag.stage == "ok":
                continue
            tr = trace_by_id.get(diag.trace_id)
            smp = sample_by_id.get(diag.sample_id)
            failures.append(
                {
                    "sample_id": diag.sample_id,
                    "query": diag.query,
                    "stage": diag.stage,
                    "detail": diag.detail,
                    "bm25_hit": diag.bm25_hit,
                    "dense_hit": diag.dense_hit,
                    "rrf_hit": diag.rrf_hit,
                    "rerank_hit": diag.rerank_hit,
                    "packed_hit": diag.packed_hit,
                    "first_hit_rank": diag.first_hit_rank,
                    "expected_spans": [
                        {
                            "file_path": sp.file_path,
                            "quote_preview": sp.verbatim_quote[:160],
                        }
                        for sp in (smp.expected_spans if smp else [])
                    ],
                    "fused_top10": [
                        {
                            "rank": c.rank,
                            "source_path": c.source_path,
                            "score": c.score,
                            "chunk_id": c.chunk_id,
                        }
                        for c in (tr.fused_candidates[:10] if tr else [])
                    ],
                    "reranked_top5": [
                        {
                            "rank": c.rank,
                            "source_path": c.source_path,
                            "score": c.score,
                            "chunk_id": c.chunk_id,
                        }
                        for c in (tr.reranked_candidates[:5] if tr else [])
                    ],
                }
            )
        await asyncio.to_thread(_write_failures, Path(args.dump_failures), failures)

    embed_tokens = int(getattr(raw_embedder, "total_usage_tokens", 0))
    rerank_tokens = int(getattr(reranker, "total_usage_tokens", 0))
    print(
        f"[ablation] split={split} provider={provider_name} "
        f"embed_tokens={embed_tokens} rerank_tokens={rerank_tokens}",
        file=sys.stderr,
    )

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
    parser.add_argument("--dump-failures", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.dry_run:
        split = cast(Literal["dev", "test", "all"], args.split)
        _, docs, samples = _load_manifest_and_samples(split)
        chunker = MarkdownChunker()
        chunk_tokens = 0
        chunk_count = 0
        for rel, content in docs:
            chunks = chunker.chunk(
                DocumentInput(tenant_id="bench", source_path=rel, content=content),
                max_tokens=400,
                overlap_tokens=40,
            )
            chunk_count += len(chunks)
            chunk_tokens += sum(estimate_tokens(c.content) for c in chunks)
        query_tokens = sum(estimate_tokens(s.query) for s in samples)
        settings = Settings(provider=cast(Literal["fake", "bailian", "onnx_local"], args.provider))
        estimate = {
            "dry_run": True,
            "split": split,
            "provider": args.provider,
            "strict_free_tier": settings.strict_free_tier,
            "embed_model": settings.bailian_embed_model,
            "rerank_model": settings.bailian_rerank_model,
            "docs": len(docs),
            "chunks": chunk_count,
            "estimated_doc_embed_tokens": chunk_tokens,
            "samples": len(samples),
            "estimated_query_embed_tokens_cached": query_tokens,
            "estimated_rerank_calls": len(samples),
        }
        print(json.dumps(estimate, ensure_ascii=False, indent=2))
        return 0
    summary = asyncio.run(_run(args))
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
