# contextd

[简体中文](README.md) | **English**

Diagnosable hybrid retrieval and context packing engine (`pgvector` + BM25 + RRF + Rerank + `ContextPacker` + 4-layer funnel error attribution).

[Architecture](docs/DECISIONS.md) · [Load Test](docs/LOADTEST.md) · [Acceptance](docs/ACCEPTANCE.md) · [Changelog](CHANGELOG.md)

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

- **Enforce tenant isolation at SQL boundaries**: `PostgresVectorStore` and `SQLiteStore` filter `tenant_id` inside every sparse/dense/chunk query rather than post-filtering Top-K vector results.
- **Pack context with explicit drop accountability**: `ContextPacker` applies min-score gating, 2-gram Jaccard deduplication, hard `max_tokens` budgeting without mid-sentence truncation, Prefix-Cache sorting, and records `duplicate` / `budget_exceeded` / `below_score_threshold` for every dropped chunk.
- **Pinpoint failures across 4 deterministic funnel layers**: `DiagnosticAnalyzer` decomposes misses against exact ground-truth spans into `chunk_miss`, `recall_miss`, `rerank_drop`, and `budget_drop`.
- **Bridge runtimes and regression gates**: Exposes FastAPI `/v1/*`, Prometheus `/metrics`, thin JSON-RPC 2.0 MCP (`search_context` / `list_documents` / `inspect_trace`), optional `agentd` `knowledge_search` integration, and deterministic `trace2eval build` export.

## Measured Benchmarks

### 1. Frozen FastAPI Docs Ablation (`test` split, 35 blind queries, 2026-12-07)

Corpus: `fastapi/fastapi@0124309e` (20 official Markdown files, 60 span-anchored samples: 25 `dev` / 35 `test`; run with Bailian `text-embedding-v3` & `gte-rerank-v2` prior to switching defaults to free-tier `text-embedding-v4` & `qwen3-rerank` in ADR-009).

| Config | MaxTokens | Recall@5 | MRR | NDCG@10 | PackHitRate | Avg ms | Avg Packed Tokens | Breakdown (`ok/chunk/recall/rerank/budget`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only` | 1500 | 0.5143 | 0.3063 | 0.3901 | 0.5143 | 9.49 | 986.7 | `18 / 0 / 6 / 11 / 0` |
| `dense_only` | 1500 | 0.5429 | 0.3045 | 0.3693 | 0.5429 | 317.76 | 955.4 | `19 / 0 / 9 / 7 / 0` |
| `hybrid` (RRF `k=60`) | 1500 | 0.5714 | 0.3031 | 0.3986 | 0.5714 | 302.65 | 981.7 | `20 / 0 / 4 / 11 / 0` |
| `hybrid_rerank` | 1500 | **0.6286** | **0.3338** | **0.4068** | **0.6286** | 592.65 | 938.2 | `22 / 0 / 4 / 9 / 0` |
| `hybrid_rerank` | 500 | 0.6286 | 0.3338 | 0.4068 | 0.3714 | 563.89 | **439.0** | `13 / 0 / 4 / 9 / 9` |

### 2. Concurrency & Throughput (`scripts/load_test.py`, 2026-12-08)

| Workload | Requests / Concurrency | Error Rate | Throughput | P50 / P95 (ms) | Notes |
| --- | --- | --- | --- | --- | --- |
| Ingest (`fake`, 20 docs / 204 chunks) | 20 / 1 | 0.0% | **452.84 chunks/s** | — | `0.450 s` total |
| Retrieve (`fake`, `hybrid_rerank`) | 200 @ 10 | 0.0% | **19.17 QPS** | 525.49 / 674.48 | Little's Law `521.74 ms` |
| Retrieve (`fake`, `hybrid_rerank`) | 200 @ 50 | **0.0%** | **17.45 QPS** | 2750.14 / 3705.04 | Fixed pool deadlock (ADR-012) |
| Retrieve (`bailian` free-tier: `text-embedding-v4` + `qwen3-rerank`) | 20 @ 5 | **0.0%** | **6.33 QPS** | 706.88 / 955.00 | Live DashScope API |

## Ecosystem Integration

- **[agentd](https://github.com/rfioly/agentd)**: Mounts `knowledge_search` optionally when `CONTEXTD_URL` and `CONTEXTD_API_KEY` are set, passing `X-Parent-Trace-ID` so multi-turn tasks never collide on `contextd` trace IDs.
- **[trace2eval](https://github.com/rfioly/trace2eval)**: `scripts/export_trace2eval.py` converts `RetrievalTrace` JSONL deterministically for regression gating.
- **[ue5-editor-agent](https://github.com/rfioly/ue5-editor-agent)**: Shares thin stdio MCP conventions (`serverInfo.version` derived from package `__version__`).

## Documentation

- [docs/DECISIONS.md](docs/DECISIONS.md) — Architecture Decision Records (`ADR-001` .. `ADR-012`)
- [docs/LOADTEST.md](docs/LOADTEST.md) — Full concurrency, queueing, and budget compression measurements
- [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) — Stage-by-stage verification evidence and explicit scope boundaries
- [CHANGELOG.md](CHANGELOG.md) — Version history (`v0.1.0-stage0` → `v1.0.0`)
