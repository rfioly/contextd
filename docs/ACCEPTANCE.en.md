# Acceptance Record & Explicit Scope (`contextd v1.1.0`)

[简体中文](ACCEPTANCE.md) | **English**

Each stage followed the closed loop: implementation -> real command/live verification -> `STAGE*-VERIFY.md` -> `DECISIONS.md` ADR.

## Stage Summary

| Stage | Tag | Core Verification Evidence |
| --- | --- | --- |
| Stage 0 | `v0.1.0-stage0` | WSL skeleton, multi-stage `Dockerfile.pgvector`, `/healthz` & `/readyz` on `8010` ([STAGE0-1-VERIFY.md](../STAGE0-1-VERIFY.md)) |
| Stage 1 | `v0.2.0-stage1` | `MarkdownChunker` exact char-offset invariant (`doc[start:end] == chunk`), `SQLiteStore` BM25 (`k1=1.5, b=0.75`), `10 passed` ([STAGE0-1-VERIFY.md](../STAGE0-1-VERIFY.md)) |
| Stage 2 | `v0.3.0-stage2` | Bailian/ONNX/Fake providers, RRF (`k=60`), `ContextPacker` (2-gram Jaccard dedup, `dropped_reason`, Prefix-Cache ordering), `22 passed` ([STAGE2-VERIFY.md](../STAGE2-VERIFY.md)) |
| Stage 3 | `v0.4.0-stage3` | PG 16 + `pgvector` HNSW cosine, Alembic `0001`, SQL `WHERE tenant_id` isolation, Bearer auth, cursor pagination, Prometheus `/metrics`, `25 passed` ([STAGE3-VERIFY.md](../STAGE3-VERIFY.md)) |
| Stage 4 | `v0.5.0-stage4` | 4-layer deterministic diagnostics, Alembic `0002`, frozen `fastapi/fastapi@0124309e` ablation + `trace2eval` gate, `28 passed` ([STAGE4-VERIFY.md](../STAGE4-VERIFY.md)) |
| Stage 5 | `v0.6.0-stage5` | Async JSON-RPC 2.0 stdio MCP server, optional `agentd` `knowledge_search`, live free-tier E2E (`text-embedding-v4` + `qwen3-rerank` + `qwen3.7-plus`), `33 passed` ([STAGE5-VERIFY.md](../STAGE5-VERIFY.md)) |
| Stage 6 | `v0.7.0-stage6` | CORS (`trace_middleware` ordering) + Vue 3.5 / TS 5.7 strict console (`48.10 kB` gzip, Vitest `6 passed`, `ego-browser` 4-view walkthrough), `34 passed` ([STAGE6-VERIFY.md](../STAGE6-VERIFY.md)) |
| Stage 7 | `v1.0.0` | Fixed pool self-deadlock (`20/50` conc `61%/96%` -> `0%` errors), `docs/LOADTEST.md`, visuals, dual-job GitHub Actions CI ([STAGE7-VERIFY.md](../STAGE7-VERIFY.md)) |
| **v1.1.0** | `v1.1.0` | Synced `agentd` `31f4e47`; free-tier `text-embedding-v4` + `qwen3-rerank` blind `test` `Recall@10` `0.6286→0.8571` / `MRR` `0.2829→0.3353`; PG `tsvector` GIN (`0003`) 5.9× QPS & 5,000-chunk `75 QPS`; `strict_free_tier` & `--dry-run`; Vue error/pagination Vitest (`9 passed`) |

## Verified Scope

- Single-node Docker Compose (`pgvector/pgvector:pg16` + FastAPI 8010 + Vite 5174) full ingest, hybrid retrieval, reranking, budget packing, 4-layer diagnostics, and `agentd`/`trace2eval` integration.
- SQL-enforced multi-tenant isolation, Bearer API key auth, cursor pagination, and 422 validation.
- 204-chunk (`112.91 / 105.63 / 94.70 QPS`) and 5,000-chunk (`75.00 / 72.02 QPS`) load tests with `0.0%` errors, plus live Bailian free-tier `20@5` (`6.33 QPS`, `0.0%` errors).

## Explicitly Out of Scope (Deferred to v2)

- Multi-node Kubernetes horizontal scaling and read/write replica splitting.
- 24-hour chaos soak testing.
- `onnx_local` (`src/contextd/providers/onnx_local.py`) is a reserved `Provider` protocol placeholder (Route B); active retrieval backends are `bailian` and `fake`.
- v2 roadmap items: document-level ACLs, Query Rewrite, Semantic Cache, and cross-session long-term memory compression.
