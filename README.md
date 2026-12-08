# contextd

**简体中文** | [English](README.en.md)

可诊断的混合检索与上下文打包引擎（`pgvector` + PostgreSQL `tsvector`/GIN + RRF + Rerank + `ContextPacker` + 四层漏斗归因）。

[架构决策](docs/DECISIONS.md) · [压测报告](docs/LOADTEST.md) · [验收记录](docs/ACCEPTANCE.md) · [更新日志](CHANGELOG.md)

![contextd 架构图](docs/images/architecture.png)

![contextd 控制台演示](docs/images/demo.gif)

## 快速开始

需要 Python 3.12、Docker 与 Compose 插件，以及 Node.js 22（用于诊断控制台）。

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env
make up && make migrate
.venv/bin/python scripts/seed_dev.py
.venv/bin/uvicorn contextd.main:app --host 127.0.0.1 --port 8010
```

启动 Vue 3 诊断控制台（`http://127.0.0.1:5174`）：

```bash
cd web && npm ci && npm run dev
```

或在本地以 stdio 模式启动轻量 MCP 服务（直连 SQLite 或已运行的 API）：

```bash
.venv/bin/contextd mcp --db contextd.db --provider fake
```

## 核心特性

- **SQL 层强制多租户隔离**：`PostgresVectorStore` 与 `SQLiteStore` 在每一条稀疏（PostgreSQL 原生 `tsvector` + GIN）/ 稠密（`pgvector` HNSW）/ 分块查询内部直接过滤 `tenant_id`，避免对向量 Top-K 结果做后过滤。
- **可追责的上下文打包**：`ContextPacker` 执行最低分阈值过滤、2-gram Jaccard 去重、不截断句中的硬 `max_tokens` 预算控制与 Prefix-Cache 排序，并为每个被丢弃的分块显式记录 `duplicate` / `budget_exceeded` / `below_score_threshold`。
- **四层确定性漏斗归因与提分闭环**：`DiagnosticAnalyzer` 对照精确的 ground-truth span，将未命中原因拆解为 `chunk_miss`、`recall_miss`、`rerank_drop` 与 `budget_drop`，并据此完成去噪标题上下文、并行召回与 RRF-CE 融合重排优化（ADR-013）。
- **成本护栏与跨运行时桥接**：支持 `CONTEXTD_STRICT_FREE_TIER=true` 免费模型白名单拦截与 `--dry-run` 调用预估；提供 FastAPI `/v1/*`、Prometheus `/metrics`、轻量 JSON-RPC 2.0 MCP、`agentd` `knowledge_search` 集成与 `trace2eval build` 导出。Active 后端为 `bailian` 与 `fake`（`onnx_local` 为预留协议占位适配器）。

## 实测基准（`v1.1.0`）

### 1. FastAPI 冻结文档消融实验（`test` 集，35 条盲测查询，免费默认模型 `text-embedding-v4` + `qwen3-rerank`）

语料：`fastapi/fastapi@0124309e`（20 篇官方 Markdown 文档，60 条 span 锚定样本：25 条 `dev` / 35 条 `test`）。经由 `dev` 诊断修复（ADR-013）后，`hybrid_rerank@1500` 在盲测 `test` 集上 `Recall@10` 从 `0.6286` 提升至 **`0.8571`**（+22.85 个百分点），`MRR` 从 `0.2829` 提升至 **`0.3353`**，`NDCG@10` 从 `0.3680` 提升至 **`0.4583`**。

| 配置 | MaxTokens | Recall@5 | Recall@10 | MRR | NDCG@10 | PackHitRate | 平均耗时 (ms) | 平均打包 Token | 漏斗拆解 (`ok/chunk/recall/rerank/budget`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only` | 1500 | 0.4571 | 0.6286 | 0.2804 | 0.3535 | 0.4571 | 8.82 | 995.2 | `16 / 0 / 6 / 13 / 0` |
| `dense_only` | 1500 | **0.6571** | 0.8000 | 0.3372 | 0.4457 | **0.6571** | 303.71 | 901.3 | `23 / 0 / 5 / 7 / 0` |
| `hybrid` (RRF `k=60`) | 1500 | 0.5429 | 0.8286 | **0.3404** | 0.4496 | 0.5429 | 79.79 | 944.1 | `19 / 0 / 3 / 13 / 0` |
| `hybrid_rerank` (RRF-CE) | 1500 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.6286 | 378.83 | 960.8 | `22 / 0 / 3 / 10 / 0` |
| `hybrid_rerank` (RRF-CE) | 1000 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.6286 | 378.60 | 832.7 | `22 / 0 / 3 / 10 / 0` |
| `hybrid_rerank` (RRF-CE) | 500 | 0.6286 | **0.8571** | 0.3353 | **0.4583** | 0.3714 | 378.29 | **435.7** | `13 / 0 / 3 / 10 / 9` |

### 2. 并发与规模化压测（`scripts/load_test.py`，2026-12-08）

| 负载场景 | 请求数 / 并发 | 错误率 | 吞吐量 | P50 / P95 (ms) | 备注 |
| --- | --- | --- | --- | --- | --- |
| 检索（`fake`，204 分块，PG GIN） | 200 @ 10 | 0.0% | **112.91 QPS** | **83.53** / 115.38 | 较 v1.0.0（19.17 QPS）提升 5.89× |
| 检索（`fake`，204 分块，PG GIN） | 200 @ 50 | **0.0%** | **94.70 QPS** | **496.45** / 685.35 | 较 v1.0.0（17.45 QPS）提升 5.43×（ADR-014） |
| 规模压测（`fake`，**5,000 分块**，PG GIN） | 200 @ 10 | **0.0%** | **75.00 QPS** | **121.33** / 204.17 | 200 篇合成文档入库 458.73 chunks/s |
| 规模压测（`fake`，**5,000 分块**，PG GIN） | 200 @ 50 | **0.0%** | **72.02 QPS** | **649.17** / 915.64 | 自动清理合成文档 |
| 检索（`bailian` 免费额度：`text-embedding-v4` + `qwen3-rerank`） | 20 @ 5 | **0.0%** | **6.33 QPS** | 706.88 / 955.00 | 实时 DashScope API |

## 生态集成

- **[agentd](https://github.com/rfioly/agentd)**：配置 `CONTEXTD_URL` 与 `CONTEXTD_API_KEY` 后可选挂载 `knowledge_search` 工具，并透传 `X-Parent-Trace-ID`，确保多轮任务不会在 `contextd` trace ID 上发生冲突。
- **[trace2eval](https://github.com/rfioly/trace2eval)**：`scripts/export_trace2eval.py` 可将 `RetrievalTrace` JSONL 确定性导出为回归评测门禁数据。
- **[ue5-editor-agent](https://github.com/rfioly/ue5-editor-agent)**：共用轻量 stdio MCP 约定（`serverInfo.version` 动态读取包内 `__version__`）。

## 文档导航

- [docs/DECISIONS.md](docs/DECISIONS.md) — 架构决策记录（`ADR-001` .. `ADR-015`）
- [docs/LOADTEST.md](docs/LOADTEST.md) — 完整并发、5,000 分块规模化与预算压缩压测数据
- [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) — 分阶段验收证据与明确范围边界
- [CHANGELOG.md](CHANGELOG.md) — 版本变更记录（`v0.1.0-stage0` → `v1.1.0`）
