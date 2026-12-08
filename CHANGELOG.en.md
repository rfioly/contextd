# Changelog

[简体中文](CHANGELOG.md) | **English**

All notable changes to `contextd` are documented in this file.

## [1.1.0] - 2026-12-08
- **Diagnostic-driven retrieval loop (ADR-013)**: Fixed shared ContextVar `trace_id` in `DiagnosticAnalyzer.evaluate`; added clean heading/stem contextual text (`format_chunk_for_retrieval`), parallel `asyncio.gather` sparse+dense recall, and RRF-CE fusion (`0.4 * rrf_prior + 0.6 * rerank_score`, retaining Top-10 candidates). On blind `test` (free-tier `text-embedding-v4` + `qwen3-rerank`), `hybrid_rerank@1500` improved `Recall@10` from `0.6286` to `0.8571` and `MRR` from `0.2829` to `0.3353`.
- **PostgreSQL `tsvector` + GIN sparse pushdown (ADR-014)**: Added Alembic `0003` (`chunks.search_tsv` + `ix_chunks_search_tsv_gin`), SQL `@@` + `ts_rank_cd`, and `defer(ChunkRow.embedding)`. Same-host throughput jumped `5.4×–5.9×` (`112.91 / 105.63 / 94.70 QPS` at 204 chunks) and sustained `75.00 / 72.02 QPS` (`0.0%` errors) at 5,000 chunks.
- **Cost guardrails, prebuilt image & Route B ONNX boundary (ADR-015)**: Added `CONTEXTD_STRICT_FREE_TIER` whitelist enforcement, `--dry-run` in `run_ablation.py` & `load_test.py`, prebuilt `pgvector/pgvector:pg16` default in `docker-compose.yml` (with `docker-compose.build.yml` override), and explicit placeholder boundary in `onnx_local.py`.
- **Console hardening & bilingual docs**: Added network failure `ApiError(0)` mapping, `.chunk-pre` overflow bounds, `ErrorAndPagination.test.ts` (Vitest `9 passed`), and Chinese-first + `.en.md` pairs across `README`, `CHANGELOG`, and `docs/*`.

## [1.0.0] - 2026-12-08
- Fix connection pool self-deadlock under 20/50 concurrency by using short-lived sessions in `get_tenant`, `retrieve_context`, and `run_diagnostics`, plus `pool_size=15, max_overflow=30` (ADR-012).
- Add `scripts/load_test.py` and verified benchmark report in `docs/LOADTEST.md` (fake `452.84 chunks/s`, 0% error up to 50 concurrency; Bailian `text-embedding-v4` + `qwen3-rerank` `20@5` at `6.33 QPS`, `P50=706.88ms`, 0% error).
- Add dual-job GitHub Actions CI (`.github/workflows/ci.yml`: Python `pgvector` + Web `vue-tsc`/`vitest`/`vite build`).
- Add `README.md`, `docs/ACCEPTANCE.md`, `docs/images/architecture.png`, `docs/images/demo.gif`, and MIT `LICENSE`.

## [0.7.0-stage6] - 2026-12-08
- Add FastAPI `CORSMiddleware` ordered outside `trace_middleware` (`tests/test_cors.py`).
- Add standalone Vue 3.5 + TypeScript 5.7 (`strict: true`) + Pinia diagnostic console (`web/`) with Documents/Chunks inspector, Retrieval Waterfall, Trace Diff, and 4-layer Diagnostics Views (`vue-tsc` 0 errors, Vitest 6 passed, JS gzip `48.10 kB`).

## [0.6.0-stage5] - 2026-12-08
- Add pure-async JSON-RPC 2.0 stdio MCP server (`src/contextd/mcp/server.py`) and `contextd mcp` CLI command (`SQLiteMcpBackend` + `HttpMcpBackend`, dynamic `serverInfo.version`).
- Integrate optional zero-dependency `knowledge_search` tool in `agentd` and verify live cross-service E2E with free-tier Bailian models (`text-embedding-v4`, `qwen3-rerank`, `qwen3.7-plus`) + `trace2eval build`.

## [0.5.0-stage4] - 2026-12-07
- Add deterministic 4-layer funnel diagnostic analyzer (`chunk_miss`, `recall_miss`, `rerank_drop`, `budget_drop`, `ok`), `diagnostic_reports` table (`alembic` `0002`), and `trace2eval` export bridge.
- Benchmark on frozen `fastapi/fastapi@0124309e` dev/test split (`hybrid_rerank@1500` `Recall@5=0.6286`, `MRR=0.3338`, `PackHitRate=0.6286`); later switched Bailian defaults to free-tier `text-embedding-v4` + `qwen3-rerank` with ablation embedding cache & local budget sweep (ADR-009).

## [0.4.0-stage3] - 2026-12-07
- Add PostgreSQL 16 + `pgvector` HNSW storage (`PostgresVectorStore`), Alembic `0001`, Bearer API key auth, FastAPI `/v1/{documents,retrieve,traces}` endpoints, cursor pagination, and isolated Prometheus `/metrics`.

## [0.3.0-stage2] - 2026-12-07
- Add Bailian/ONNX/Fake providers, RRF fusion (`k=60`), `ContextPacker` (2-gram Jaccard dedup, `dropped_reason`, Prefix-Cache ordering), `RetrievalPipeline`, JSONL `TraceWriter`, and `contextd` CLI.

## [0.2.0-stage1] - 2026-12-07
- Add `core/types.py`, bilingual `tokenizer`, `MarkdownChunker`, and `SQLiteStore` with deterministic BM25 (`k1=1.5, b=0.75`).

## [0.1.0-stage0] - 2026-12-07
- Initialize project skeleton, multi-stage `Dockerfile.pgvector`, `docker-compose.yml`, and FastAPI `/healthz` + `/readyz` probes.
