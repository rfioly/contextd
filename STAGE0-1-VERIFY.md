# STAGE 0–1 验收报告 (`contextd`)

- **Tags**：`v0.1.0-stage0`、`v0.2.0-stage1`
- **环境**：WSL `Ubuntu-24.04` (`/home/rfioly/contextd`)，Python 3.12.3
- **PG `pgvector`**：`contextd-pgvector:pg16`（多阶段 `Dockerfile.pgvector` 编译安装 `pgvector 0.8.0`，宿主端口 `5433`）

## 自动化检查 (`make check`)

```text
.venv/bin/ruff check src tests
All checks passed!
.venv/bin/ruff format --check src tests
24 files already formatted
.venv/bin/mypy
Success: no issues found in 20 source files
.venv/bin/pytest -q
..........                                                               [100%]
10 passed in 0.45s
```

## Stage 0 探针实测

- `docker compose exec -T contextd-pgvector psql ...`: `CREATE EXTENSION vector` 返回版本 `0.8.0`
- `GET http://127.0.0.1:8010/healthz` → `200 OK` `{"status":"ok"}`（含 32 位 `X-Trace-Id`）
- `GET http://127.0.0.1:8010/readyz` → `200 OK` `{"status":"ok","checks":{"database":{"ok":true,"detail":"ok"}}}`

## 已冻结 Stage 1 接口契约

- `Chunk`：`chunk_id, doc_id, tenant_id, source_path, chunk_index, heading_path, content, start_char, end_char, token_count, metadata`
- `VectorStore.upsert_document(doc, chunks, embeddings=None) -> tuple[str, bool]`
- `Chunker.chunk(doc, *, max_tokens=400, overlap_tokens=40) -> list[Chunk]`
- `SQLiteStore`：`k1=1.5, b=0.75`，全租户强过滤，同分按 `chunk_id` 升序
