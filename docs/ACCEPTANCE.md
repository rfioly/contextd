# 验收记录与边界说明 (`contextd v1.1.0`)

**简体中文** | [English](ACCEPTANCE.en.md)

每个阶段均遵循「实现 → 真跑命令/实测记录 → 写入 `STAGE*-VERIFY.md` → `DECISIONS.md` 留痕」闭环。

## 阶段验收总览

| 阶段 | Tag | 核心验收证据 |
| --- | --- | --- |
| Stage 0 | `v0.1.0-stage0` | WSL 骨架、多阶段 `Dockerfile.pgvector`（`pgvector v0.8.0` on `postgres:16-alpine`）、`/healthz` & `/readyz`（`8010`）实测通过（[STAGE0-1-VERIFY.md](../STAGE0-1-VERIFY.md)） |
| Stage 1 | `v0.2.0-stage1` | `MarkdownChunker` 切片偏移不变量（`doc[start:end] == chunk`）、`SQLiteStore` BM25（`k1=1.5, b=0.75`）+ 多租户隔离，`10 passed`（[STAGE0-1-VERIFY.md](../STAGE0-1-VERIFY.md)） |
| Stage 2 | `v0.3.0-stage2` | 百炼/ONNX/Fake 三驱动、RRF（`k=60`）、`ContextPacker`（2-gram Jaccard 去重 + `dropped_reason` + Prefix-Cache 排布）、`TraceWriter` JSONL，`22 passed`（[STAGE2-VERIFY.md](../STAGE2-VERIFY.md)） |
| Stage 3 | `v0.4.0-stage3` | PG 16 + `pgvector` HNSW cosine、Alembic `0001` 零漂移、SQL `WHERE tenant_id` 强隔离、Bearer Key 鉴权、游标分页与 Prometheus `/metrics`，`25 passed`（[STAGE3-VERIFY.md](../STAGE3-VERIFY.md)） |
| Stage 4 | `v0.5.0-stage4` | 4 层确定性归因诊断器、Alembic `0002`、冻结 `fastapi/fastapi@0124309e`（20 篇 / 60 样本）盲测消融（`hybrid_rerank@1500` `Recall@5=0.6286`）与 `trace2eval` 门禁，`28 passed`（[STAGE4-VERIFY.md](../STAGE4-VERIFY.md)） |
| Stage 5 | `v0.6.0-stage5` | 纯异步 JSON-RPC 2.0 stdio MCP Server、`agentd` 零依赖可选 `knowledge_search` 工具、`text-embedding-v4` + `qwen3-rerank` + `qwen3.7-plus` 跨服端到端跑通与双边 `trace2eval build`，`33 passed` / `agentd 176 passed`（[STAGE5-VERIFY.md](../STAGE5-VERIFY.md)） |
| Stage 6 | `v0.7.0-stage6` | CORS（位于 `trace_middleware` 之后）+ Vue 3.5 / TS 5.7 strict 控制台（JS gzip `48.10 kB`，Vitest `6 passed`）、`ego-browser` 四视图实测全通，`34 passed`（[STAGE6-VERIFY.md](../STAGE6-VERIFY.md)） |
| Stage 7 | `v1.0.0` | 连接池并发自锁修复（`20/50` 并发从 `61%/96%` 错误降至 `0%`）、`docs/LOADTEST.md`、`docs/images/{architecture.png,demo.gif}`、双 Job GitHub Actions CI（[STAGE7-VERIFY.md](../STAGE7-VERIFY.md)） |
| v1.1.0 | `v1.1.0` | `agentd` `31f4e47` 同步上云；免费模型 `text-embedding-v4` + `qwen3-rerank` 盲测 `Recall@10` `0.6286→0.8571` / `MRR` `0.2829→0.3353`；PG `tsvector` GIN (`0003`) 5.9× 提速及 5,000 分块 `75 QPS`；`CONTEXTD_STRICT_FREE_TIER` 与 `--dry-run` 护栏；Vue 401/分页测试（Vitest `9 passed`） |

## 已验证边界

- 单机 Docker Compose（`pgvector v0.8.0` on PostgreSQL 16 + FastAPI 8010 + Vite 5174）下完整入库、混合检索、重排、预算裁剪、4 层归因与跨服联动。
- SQL 层多租户硬隔离、Bearer API Key 鉴权、游标分页与 422 边界校验。
- `fake` 模式下 `10/20/50` 并发 200 请求全量压测（`0%` 错误），以及百炼免费额度模型 `text-embedding-v4` + `qwen3-rerank` 下 `20@5` 并发实测（`0%` 错误）。

## 未覆盖边界（明确不做 / 留待 v2）

- 未做 Kubernetes / 多机分布式水平扩展与读写分离压测。
- `onnx_local`（`src/contextd/providers/onnx_local.py`）为预留 `Provider` 协议占位适配器（Route B），未内置离线 ONNX 权重推理管线；生产与评测默认使用 `bailian` 与 `fake`。
- 未做 24 小时混沌长稳浸泡测试。
- v2 规划特性未纳入 v1.0.0：文档级细粒度 ACL、Query Rewrite、Semantic Cache、跨会话长期记忆压缩。
