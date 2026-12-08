# 更新日志

**简体中文** | [English](CHANGELOG.en.md)

`contextd` 的所有重要变更均记录于此。

## [1.1.0] - 2026-12-08
- **诊断驱动检索闭环（ADR-013）**：修复 `DiagnosticAnalyzer.evaluate` 复用 ContextVar `trace_id` 的缺陷；新增去噪标题上下文 `format_chunk_for_retrieval`、并行 `asyncio.gather` 稀疏+稠密召回及 RRF-CE 融合重排（`0.4 * rrf_prior + 0.6 * rerank_score`，保留 Top-10）。免费模型 `text-embedding-v4` + `qwen3-rerank` 盲测 `test` 集 `Recall@10` 从 `0.6286` 升至 `0.8571`，`MRR` 从 `0.2829` 升至 `0.3353`。
- **PostgreSQL `tsvector` + `GIN` 稀疏召回下推（ADR-014）**：新增 Alembic `0003`、`ts_rank_cd` 排序与 `defer(ChunkRow.embedding)`，204 分块并发吞吐提升 `5.4×–5.9×`（`112.91 / 105.63 / 94.70 QPS`），5,000 分块压测稳定 `75.00 / 72.02 QPS`（`0.0%` 错误）。
- **成本护栏、预编译镜像与 ONNX 边界（ADR-015）**：新增 `CONTEXTD_STRICT_FREE_TIER` 白名单拦截、`--dry-run` 预估、`pgvector/pgvector:pg16` 默认镜像与 `onnx_local.py` 占位边界说明。
- **前端加固与全套双语文档**：补充断连 `ApiError(0)` 提示、`.chunk-pre` 溢出滚动、`ErrorAndPagination.test.ts`（Vitest `9 passed`），以及全套中英文互切文档。

## [1.0.0] - 2026-12-08
- 修复 20/50 并发连接池自锁，重构 `get_tenant`、`retrieve_context`、`run_diagnostics` 为短会话并调优 `pool_size=15, max_overflow=30`（ADR-012）。
- 新增 `scripts/load_test.py` 与 `docs/LOADTEST.md` 压测报告，双 Job GitHub Actions CI、架构图与演示 GIF。

## [0.7.0-stage6] - 2026-12-08
- 新增 CORS 中间件（位于 `trace_middleware` 之外）与独立 Vue 3.5 + TypeScript 5.7 strict 诊断控制台（`web/`）。

## [0.6.0-stage5] - 2026-12-08
- 新增纯异步 JSON-RPC 2.0 stdio MCP Server（`contextd mcp`）与 `agentd` 可选 `knowledge_search` 集成，完成免费模型跨服端到端联调。

## [0.5.0-stage4] - 2026-12-07
- 新增四层确定性漏斗归因诊断器、Alembic `0002`、`fastapi/fastapi@0124309e` 消融集与 `trace2eval` 导出桥接。

## [0.4.0-stage3] - 2026-12-07
- 新增 PostgreSQL 16 + `pgvector` HNSW 存储、Alembic `0001`、Bearer 鉴权、游标分页与独立 Prometheus `/metrics`。

## [0.3.0-stage2] - 2026-12-07
- 新增百炼/ONNX/Fake 驱动、RRF 融合（`k=60`）、`ContextPacker`、JSONL `TraceWriter` 与 `contextd` CLI。

## [0.2.0-stage1] - 2026-12-07
- 新增 `core/types.py`、中英混合 `tokenizer`、`MarkdownChunker` 与 `SQLiteStore`（BM25 `k1=1.5, b=0.75`）。

## [0.1.0-stage0] - 2026-12-07
- 初始化仓库骨架、多阶段 `Dockerfile.pgvector`、`docker-compose.yml` 与 `/healthz`/`/readyz` 探针。
