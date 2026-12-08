# contextd

[简体中文](README.md) | **English**

Diagnosable hybrid retrieval and context packing engine (`pgvector` + PostgreSQL `tsvector`/GIN + RRF + Rerank + `ContextPacker` + 4-layer funnel error attribution).

[Architecture](docs/DECISIONS.en.md) · [Load Test](docs/LOADTEST.en.md) · [Acceptance](docs/ACCEPTANCE.en.md) · [Changelog](CHANGELOG.en.md)

![contextd architecture](docs/images/architecture.png)

![contextd console demo](docs/images/demo.gif)

## Quick Start

Requires Python 3.12, Docker with Compose, and Node.js 22 (for the diagnostic console).

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env
make up && make migrate
.venv/bin/python scripts/seed_dev.py
.venv/bin/uvicorn contextd.main:app --host 127.0.0.1 --port 8010
```

Start the Vue 3 diagnostic console (`http://127.0.0.1:5174`):

```bash
cd web && npm ci && npm run dev
```

Or run the thin MCP stdio server locally against SQLite or a running API:

```bash
.venv/bin/contextd mcp --db contextd.db --provider fake
```

## Highlights

- **Enforce tenant isolation at SQL boundaries**: `PostgresVectorStore` and `SQLiteStore` filter `tenant_id` inside every sparse (PG native `tsvector` + GIN), dense (`pgvector` HNSW), and chunk query rather than post-filtering Top-K vector results.
- **Pack context with explicit drop accountability**: `ContextPacker` applies min-score gating, 2-gram Jaccard deduplication, hard `max_tokens` budgeting without mid-sentence truncation, Prefix-Cache sorting, and records `duplicate` / `budget_exceeded` / `below_score_threshold` for every dropped chunk.
- **Pinpoint failures and close the optimization loop**: `DiagnosticAnalyzer` decomposes misses against exact ground-truth spans into `chunk_miss`, `recall_miss`, `rerank_drop`, and `budget_drop`, driving clean heading context, parallel recall, and RRF-CE fusion (ADR-013).
- **Cost guardrails & ecosystem bridges**: Supports `CONTEXTD_STRICT_FREE_TIER=true` model whitelist enforcement and `--dry-run` estimators; exposes FastAPI `/v1/*`, Prometheus `/metrics`, stdio JSON-RPC 2.0 MCP, optional `agentd` `knowledge_search`, and `trace2eval build` export. Active backends are `bailian` and `fake` (`onnx_local` is a reserved placeholder).

## Measured Benchmarks (`v1.1.0`)

### 1. Frozen FastAPI Docs Ablation (`test` split, 35 blind queries, free-tier `text-embedding-v4` + `qwen3-rerank`)

Corpus: `fastapi/fastapi@0124309e` (20 official Markdown files, 60 span-anchored samples: 25 `dev` / 35 `test`). After `dev`-guided retrieval fixes (ADR-013), `hybrid_rerank@1500` on blind `test` improved `Recall@10` from `0.6286` to **`0.8571`** (+22.85pp), `MRR` from `0.2829` to **`0.3353`**, and `NDCG@10` from `0.3680` to **`0.4583`**.

| Config | MaxTokens | Recall@5 | Recall@10 | MRR | NDCG@10 | PackHitRate | Avg ms | Avg Packed Tokens | Breakdown (`ok/chunk/recall/rerank/budget`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only` | 1500 | 0.4571 | 0.6286 | 0.2804 | 0.3535 | 0.4571 | 8.82 | 995.2 | `16 / 0 / 6 / 13 / 0` |
| `dense_only` | 1500 | **0.6571** | 0.8000 | 0.3372 | 0.4457 | **0.6571** | 303.71 | 901.3 | `23 / 0 / 5 / 7 / 0` |
| `hybrid` (RRF `k=60`) | 1500 | 0.5429 | 0.8286 | **0.3404** | 0.4496 | 0.5429 | 79.79 | 944.1 | `19 / 0 / 3 / 13 / 0` |
| `hybrid_rerank` (RRF-CE) | 1500 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.6286 | 378.83 | 960.8 | `22 / 0 / 3 / 10 / 0` |
| `hybrid_rerank` (RRF-CE) | 1000 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.6286 | 378.60 | 832.7 | `22 / 0 / 3 / 10 / 0` |
| `hybrid_rerank` (RRF-CE) | 500 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.3714 | 378.29 | **435.7** | `13 / 0 / 3 / 10 / 9` |

### 2. Concurrency & Scale Benchmarks (`scripts/load_test.py`, 2026-12-08)

| Workload | Requests / Concurrency | Error Rate | Throughput | P50 / P95 (ms) | Notes |
| --- | --- | --- | --- | --- | --- |
| Retrieve (`fake`, 204 chunks, PG GIN) | 200 @ 10 | 0.0% | **112.91 QPS** | **83.53** / 115.38 | 5.89× vs v1.0.0 (19.17 QPS) |
| Retrieve (`fake`, 204 chunks, PG GIN) | 200 @ 50 | **0.0%** | **94.70 QPS** | **496.45** / 685.35 | 5.43× vs v1.0.0 (17.45 QPS, ADR-014) |
| Scale (`fake`, **5,000 chunks**, PG GIN) | 200 @ 10 | **0.0%** | **75.00 QPS** | **121.33** / 204.17 | 200 docs ingest at 458.73 chunks/s |
| Scale (`fake`, **5,000 chunks**, PG GIN) | 200 @ 50 | **0.0%** | **72.02 QPS** | **649.17** / 915.64 | Auto-cleaned synthetic corpus |
| Retrieve (`bailian` free-tier: `text-embedding-v4` + `qwen3-rerank`) | 20 @ 5 | **0.0%** | **6.33 QPS** | 706.88 / 955.00 | Live DashScope API |

## Ecosystem Integration

- **[agentd](https://github.com/rfioly/agentd)**: Mounts `knowledge_search` optionally when `CONTEXTD_URL` and `CONTEXTD_API_KEY` are set, passing `X-Parent-Trace-ID` so multi-turn tasks never collide on `contextd` trace IDs.
- **[trace2eval](https://github.com/rfioly/trace2eval)**: `scripts/export_trace2eval.py` converts `RetrievalTrace` JSONL deterministically for regression gating.
- **[ue5-editor-agent](https://github.com/rfioly/ue5-editor-agent)**: Shares thin stdio MCP conventions (`serverInfo.version` derived from package `__version__`).

## Documentation

- [docs/DECISIONS.en.md](docs/DECISIONS.en.md) — Architecture Decision Records (`ADR-001` .. `ADR-015`)
- [docs/LOADTEST.en.md](docs/LOADTEST.en.md) — Concurrency, 5,000-chunk scale, and budget compression measurements
- [docs/ACCEPTANCE.en.md](docs/ACCEPTANCE.en.md) — Stage-by-stage verification evidence and explicit scope boundaries
- [CHANGELOG.en.md](CHANGELOG.en.md) — Version history (`v0.1.0-stage0` → `v1.1.0`)
