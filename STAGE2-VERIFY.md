# STAGE 2 验收报告 (`contextd`)

- **Tag**：`v0.3.0-stage2`（基线 `v0.2.0-stage1`）
- **环境**：WSL `Ubuntu-24.04` (`/home/rfioly/contextd`)，Python 3.12.3

## 自动化全检 (`make check`)

```text
.venv/bin/ruff check src tests
All checks passed!
.venv/bin/ruff format --check src tests
42 files already formatted
.venv/bin/mypy
Success: no issues found in 34 source files
.venv/bin/pytest -q
......................                                                   [100%]
22 passed in 0.48s
```

## 离线 CLI 冒烟 (`--provider fake`)

- `contextd ingest docs --db /tmp/ctx_stage2_fake.db --provider fake` → 1 file, 7 chunks
- `contextd query "端口隔离与双存储决策" --mode hybrid_rerank --max-tokens 800` → 5 packed, `total_ms = 5.365ms`

## 阿里云百炼真实 API 端到端实测 (`--provider bailian`, zero-proxy)

### 1. 文档入库 (`text-embedding-v3`, dim=1024)
```json
{
  "files_found": 1,
  "ingested": 1,
  "skipped": 0,
  "chunks_total": 7,
  "provider": "bailian"
}
```

### 2. 混合检索 + 重排 + 预算压缩 (`gte-rerank-v2`, `max_tokens=260`)
```json
{
  "trace_id": "c357a141b74749fb87e3b261c61f3724",
  "mode": "hybrid_rerank",
  "packed_count": 3,
  "dropped_count": 2,
  "dropped_reasons": [
    "budget_exceeded",
    "budget_exceeded"
  ],
  "token_stats": {
    "candidate_tokens_total": 448,
    "packed_tokens_total": 233,
    "saved_tokens": 215,
    "compression_ratio": 0.5201
  },
  "stage_timings_ms": {
    "sparse_ms": 1.87,
    "embed_ms": 222.195,
    "dense_ms": 2.881,
    "fusion_ms": 0.06,
    "rerank_ms": 212.985,
    "pack_ms": 0.554,
    "total_ms": 440.602
  },
  "citations": [
    "[DECISIONS.md | Architecture Decisions (`contextd`) | chars 0..37]",
    "[DECISIONS.md | Architecture Decisions (`contextd`) > ADR-001: 端口与配置隔离（不与 `agentd` 冲突） | chars 39..264]",
    "[DECISIONS.md | Architecture Decisions (`contextd`) > ADR-004: 本地开发采用多阶段 `Dockerfile.pgvector` 编译 `pgvector v0.8.0` | chars 676..1072]"
  ]
}
```

### 3. Trace JSONL 关键字段核验
- `trace_id`: `c357a141b74749fb87e3b261c61f3724`
- `sparse_candidates`: 3 条
- `dense_candidates`: 7 条
- `fused_candidates`: 7 条
- `reranked_candidates`: 5 条
- `packed_chunks`: 3 条（`packed_tokens_total=233`，`compression_ratio = packed_tokens_total / candidate_tokens_total = 0.5201`）
- `dropped_chunks`: 2 条（reasons: ['budget_exceeded', 'budget_exceeded']）

## 已冻结 Stage 2 接口契约

- `build_providers(settings: Settings) -> tuple[Embedder, Reranker]`
- `BailianEmbedder`（10 条/批分片，429/5xx 退避重试） & `BailianReranker`
- `DeterministicFakeEmbedder(dim=1024)` & `LexicalFakeReranker`
- `reciprocal_rank_fusion(ranked_lists, *, k=60, weights=None, top_k=None) -> list[ScoredChunk]`
- `ContextPacker.pack(...) -> PackResult`（`compression_ratio = packed_tokens_total / candidate_tokens_total`）
- `RetrievalPipeline.retrieve(...) -> tuple[PackResult, RetrievalTrace]`
- `TraceWriter(path).append(trace)` / `read_all()`
