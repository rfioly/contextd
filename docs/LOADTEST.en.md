# Concurrency & Throughput Report (`contextd v1.1.0`)

[简体中文](LOADTEST.md) | **English**

Date: `2026-12-08`
Environment: WSL2 `Ubuntu-24.04` single-process `uvicorn contextd.main:app` (`127.0.0.1:8010`) + Docker `pgvector/pgvector:pg16` (port `5433`).
Tool: `scripts/load_test.py` (`httpx.AsyncClient` + `asyncio.Semaphore`).

## 1. Document Ingest Throughput

| Provider / Corpus | Docs | Chunks | Errors | Wall Time | Throughput (`chunks/s`) |
| --- | --- | --- | --- | --- | --- |
| `fake` (FastAPI corpus, v1.0.0) | 20 | 204 | 0 | 0.450 s | **452.84** |
| `fake` (FastAPI corpus, v1.1.0 `search_tsv`) | 20 | 204 | 0 | 0.614 s | **332.35** |
| `fake` (Synthetic scale corpus, v1.1.0) | 200 | 5,000 | 0 | 10.900 s | **458.73** |
| `bailian` (`text-embedding-v4`, batch=10) | 20 | 204 | 0 | 16.132 s | **12.65** |

## 2. Retrieval Concurrency: Before vs After PG `tsvector` GIN Pushdown (204 chunks, `fake`, 200 reqs)

| Revision | Concurrency | Error Rate | QPS | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | Little's Law `L/QPS` (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| v1.0.0 initial (`pool=5+10` deadlock) | 10 | 0.0% | 19.63 | 502.99 | 498.62 | 682.11 | 768.47 | 509.49 |
| v1.0.0 initial (`pool=5+10` deadlock) | 20 | **61.0%** | 0.55 | 25296.76 | 30591.87 | 30939.77 | 59911.90 | 36355.83 |
| v1.0.0 initial (`pool=5+10` deadlock) | 50 | **96.0%** | 1.33 | 30609.30 | 30611.85 | 30749.38 | 30749.38 | 37707.17 |
| v1.0.0 fixed (short sessions, Python BM25) | 10 | 0.0% | 19.17 | 516.48 | 525.49 | 674.48 | 735.55 | 521.74 |
| v1.0.0 fixed (short sessions, Python BM25) | 20 | 0.0% | 18.58 | 1054.83 | 1061.91 | 1229.08 | 1408.04 | 1076.45 |
| v1.0.0 fixed (short sessions, Python BM25) | 50 | 0.0% | 17.45 | 2778.54 | 2750.14 | 3705.04 | 4076.35 | 2864.99 |
| **v1.1.0 (PG `tsvector` + GIN + `defer`)** | **10** | **0.0%** | **112.91** | 87.32 | **83.53** | 115.38 | 140.27 | 88.56 |
| **v1.1.0 (PG `tsvector` + GIN + `defer`)** | **20** | **0.0%** | **105.63** | 185.35 | **176.66** | 246.68 | 270.02 | 189.34 |
| **v1.1.0 (PG `tsvector` + GIN + `defer`)** | **50** | **0.0%** | **94.70** | 500.22 | **496.45** | 685.35 | 777.82 | 527.99 |

## 3. 5,000-Chunk Scale Benchmark (`v1.1.0`, 200 synthetic docs, auto-cleaned)

| Corpus Scale | Concurrency | Error Rate | QPS | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | Little's Law `L/QPS` (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 5,000 chunks | **10** | **0.0%** | **75.00** | 129.89 | **121.33** | 204.17 | 230.14 | 133.33 |
| 5,000 chunks | **50** | **0.0%** | **72.02** | 661.43 | **649.17** | 915.64 | 997.10 | 694.23 |

## 4. Live Bailian Cloud Concurrency (Free-Tier `text-embedding-v4` + `qwen3-rerank`)

| Workload | Error Rate | QPS | Avg (ms) | P50 (ms) | P95 (ms) | P99 (ms) | Little's Law `L/QPS` (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 20 reqs @ 5 conc | **0.0%** | **6.33** | 762.29 | 706.88 | 955.00 | 956.90 | 790.31 |

## 5. `ContextPacker` Budget Compression (`v1.1.0` `fake`, 35 `test` samples)

| `max_tokens` | Avg Candidate Tokens | Avg Packed Tokens | Saved % | `PackHitRate` |
| --- | --- | --- | --- | --- |
| 500 | 1054.29 | 430.37 | **59.18%** | 0.1429 |
| 1000 | 1054.29 | 880.49 | **16.49%** | 0.3714 |
| 2000 | 1054.29 | 1054.29 | 0.00% | 0.3714 |
| 4000 | 1054.29 | 1054.29 | 0.00% | 0.3714 |
