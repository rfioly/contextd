# Stage 5 Verification Report (`v0.6.0-stage5`)

Date: 2026-12-08

## 1. Free-Tier Bailian Smoke Test (`text-embedding-v4` + `qwen3-rerank`)

```text
EMBED_OK dim=1024 count=2 tokens=24 ms=361.23
RERANK_OK url=https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank pairs=[(1, 0.9234953809552394), (0, 0.30510646538908504)] tokens=55 ms=206.93
RERANK_OK url=https://dashscope.aliyuncs.com/compatible-api/v1/reranks pairs=[(1, 0.9234953809552394), (0, 0.30510646538908504)] tokens=55 ms=202.3
```

## 2. Static Checks & Unit Tests

### `contextd` (`make ci`)
```text
No new upgrade operations detected.
.venv/bin/ruff check src tests scripts migrations -> All checks passed!
.venv/bin/ruff format --check src tests scripts migrations -> 71 files already formatted
.venv/bin/mypy -> Success: no issues found in 50 source files
.venv/bin/pytest -q -> 33 passed in 1.11s
```

### `agentd` (`make check`)
```text
.venv/bin/ruff check src tests scripts migrations -> All checks passed!
.venv/bin/ruff format --check src tests -> 72 files already formatted
.venv/bin/mypy -> Success: no issues found in 49 source files
.venv/bin/pytest -q -> 176 passed, 6 skipped in 17.68s
```
(`build_default_registry()` remains 5 tools; all existing 173 tests unchanged and passing.)

## 3. Live Cross-Service E2E (`contextd:8010` + `agentd:8000` + `arq worker`)

Models used (all verified free-tier with `用完即停` enabled):
- `contextd`: `text-embedding-v4` + `qwen3-rerank`
- `agentd`: `qwen3.7-plus` (`https://dashscope.aliyuncs.com/compatible-mode/v1`)

```json
{
  "ingest": {
    "doc_id": "e3ad7e30-4cc6-557a-bcac-a422c7975f58",
    "source_path": "internal/nebula_protocol.md",
    "chunk_count": 3,
    "skipped": false
  },
  "agentd_task_id": "8978c8d2-0285-4c5f-942e-44f5716fb65f",
  "agentd_status": "succeeded",
  "tool_calls_count": 1,
  "knowledge_search_duration_ms": 580,
  "contextd_trace_id": "7971a8e39106430e8417adf0a15adbab",
  "contextd_stage_timings_ms": {
    "pack_ms": 0.131,
    "dense_ms": 6.986,
    "embed_ms": 282.413,
    "total_ms": 544.276,
    "fusion_ms": 0.02,
    "rerank_ms": 237.846,
    "sparse_ms": 16.859
  },
  "contextd_token_stats": {
    "candidate_tokens_total": 104,
    "packed_tokens_total": 104,
    "saved_tokens": 0,
    "compression_ratio": 1.0
  }
}
```

## 4. `trace2eval build` Bridge Verification

```text
=== CONTEXTD EXPORT ===
exported=1 out=/tmp/stage5_ctx_eval_in.jsonl
=== CONTEXTD TRACE2EVAL BUILD ===
read 1 traces from /tmp/stage5_ctx_eval_in.jsonl
generated 0 cases -> /tmp/stage5_ctx_eval_out/cases.jsonl
report -> /tmp/stage5_ctx_eval_out/report.md

=== AGENTD EXPORT ===
exported 1 task(s) -> /tmp/stage5_agd_eval_in.jsonl
=== AGENTD TRACE2EVAL BUILD ===
read 1 traces from /tmp/stage5_agd_eval_in.jsonl
generated 0 cases -> /tmp/stage5_agd_eval_out/cases.jsonl
report -> /tmp/stage5_agd_eval_out/report.md
```
