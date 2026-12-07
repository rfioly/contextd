# STAGE 3 验收报告 (`contextd`)

- **Tag**：`v0.4.0-stage3`（基线 `v0.3.0-stage2`）
- **环境**：WSL `Ubuntu-24.04` (`/home/rfioly/contextd`)，PostgreSQL 16 + `pgvector 0.8.0`（端口 `5433`），FastAPI（端口 `8010`）

## 自动化迁移与全检 (`make ci`)

```text
.venv/bin/alembic upgrade head
.venv/bin/alembic check
No new upgrade operations detected.
make check
make[1]: Entering directory '/home/rfioly/contextd'
.venv/bin/ruff check src tests scripts migrations
All checks passed!
.venv/bin/ruff format --check src tests scripts migrations
57 files already formatted
.venv/bin/mypy
Success: no issues found in 43 source files
.venv/bin/pytest -q
.........................                                                [100%]
25 passed in 0.92s
make[1]: Leaving directory '/home/rfioly/contextd'
```

## 真实 HTTP 服务端到端实测 (`uvicorn 127.0.0.1:8010`)

- 无 API Key `POST /v1/retrieve` → HTTP `401`
- 租户 A `POST /v1/documents` (`docs/DECISIONS.md`) → `{"doc_id":"9da9e543-964f-5ad2-9838-1ce94c8a6cfd","source_path":"docs/DECISIONS.md","chunk_count":8,"skipped":false}`
- 租户 A `POST /v1/retrieve` (`max_tokens=260`) → `trace_id=68e0c6054fc34e179055f61d921d9616`, `packed=3`, `dropped=2`, `token_stats={'candidate_tokens_total': 463, 'packed_tokens_total': 231, 'saved_tokens': 232, 'compression_ratio': 0.4989}`
- 租户 A `GET /v1/traces/68e0c6054fc34e179055f61d921d9616` → HTTP `200`
- 租户 B 跨租户访问文档 chunks / 删除文档 / 访问 Trace → HTTP `404` / `404` / `404`
- `GET /metrics` 关键指标：
```text
contextd_retrieve_requests_total{mode="hybrid_rerank",status="ok"} 1.0
contextd_retrieve_requests_created{mode="hybrid_rerank",status="ok"} 1.7966566329962158e+09
contextd_stage_duration_seconds_bucket{le="0.005",stage="sparse"} 0.0
contextd_stage_duration_seconds_bucket{le="0.01",stage="sparse"} 0.0
contextd_stage_duration_seconds_bucket{le="0.025",stage="sparse"} 1.0
contextd_stage_duration_seconds_bucket{le="0.05",stage="sparse"} 1.0
contextd_stage_duration_seconds_bucket{le="0.075",stage="sparse"} 1.0
contextd_stage_duration_seconds_bucket{le="0.1",stage="sparse"} 1.0
contextd_stage_duration_seconds_bucket{le="0.25",stage="sparse"} 1.0
contextd_stage_duration_seconds_bucket{le="0.5",stage="sparse"} 1.0
```
