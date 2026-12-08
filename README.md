# contextd

**简体中文** | [English](README.en.md)

可诊断的混合检索与上下文打包引擎（`pgvector` + BM25 + RRF + Rerank + `ContextPacker` + 四层漏斗归因）。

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

- **SQL 层强制多租户隔离**：`PostgresVectorStore` 与 `SQLiteStore` 在每一条稀疏/稠密/分块查询内部直接过滤 `tenant_id`，避免对向量 Top-K 结果做后过滤。
- **可追责的上下文打包**：`ContextPacker` 执行最低分阈值过滤、2-gram Jaccard 去重、不截断句中的硬 `max_tokens` 预算控制与 Prefix-Cache 排序，并为每个被丢弃的分块显式记录 `duplicate` / `budget_exceeded` / `below_score_threshold`。
- **四层确定性漏斗归因**：`DiagnosticAnalyzer` 对照精确的 ground-truth span，将未命中原因拆解为 `chunk_miss`、`recall_miss`、`rerank_drop` 与 `budget_drop`。
- **运行时与回归评测桥接**：提供 FastAPI `/v1/*`、Prometheus `/metrics`、轻量 JSON-RPC 2.0 MCP（`search_context` / `list_documents` / `inspect_trace`）、可选 `agentd` `knowledge_search` 集成，以及确定性的 `trace2eval build` 导出链路。

## 实测基准

### 1. FastAPI 冻结文档消融实验（`test` 集，35 条盲测查询，2026-12-07）

语料：`fastapi/fastapi@0124309e`（20 篇官方 Markdown 文档，60 条 span 锚定样本：25 条 `dev` / 35 条 `test`；实验运行于百炼 `text-embedding-v3` 与 `gte-rerank-v2`，随后在 ADR-009 中将默认模型切换为免费额度模型 `text-embedding-v4` 与 `qwen3-rerank`）。

| 配置 | MaxTokens | Recall@5 | MRR | NDCG@10 | PackHitRate | 平均耗时 (ms) | 平均打包 Token | 漏斗拆解 (`ok/chunk/recall/rerank/budget`) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only` | 1500 | 0.5143 | 0.3063 | 0.3901 | 0.5143 | 9.49 | 986.7 | `18 / 0 / 6 / 11 / 0` |
| `dense_only` | 1500 | 0.5429 | 0.3045 | 0.3693 | 0.5429 | 317.76 | 955.4 | `19 / 0 / 9 / 7 / 0` |
| `hybrid` (RRF `k=60`) | 1500 | 0.5714 | 0.3031 | 0.3986 | 0.5714 | 302.65 | 981.7 | `20 / 0 / 4 / 11 / 0` |
| `hybrid_rerank` | 1500 | **0.6286** | **0.3338** | **0.4068** | **0.6286** | 592.65 | 938.2 | `22 / 0 / 4 / 9 / 0` |
| `hybrid_rerank` | 500 | 0.6286 | 0.3338 | 0.4068 | 0.3714 | 563.89 | **439.0** | `13 / 0 / 4 / 9 / 9` |

### 2. 并发与吞吐压测（`scripts/load_test.py`，2026-12-08）

| 负载场景 | 请求数 / 并发 | 错误率 | 吞吐量 | P50 / P95 (ms) | 备注 |
| --- | --- | --- | --- | --- | --- |
| 写入入库（`fake`，20 文档 / 204 分块） | 20 / 1 | 0.0% | **452.84 chunks/s** | — | 总耗时 `0.450 s` |
| 检索（`fake`，`hybrid_rerank`） | 200 @ 10 | 0.0% | **19.17 QPS** | 525.49 / 674.48 | 利特尔法则 `521.74 ms` |
| 检索（`fake`，`hybrid_rerank`） | 200 @ 50 | **0.0%** | **17.45 QPS** | 2750.14 / 3705.04 | 修复连接池死锁（ADR-012） |
| 检索（`bailian` 免费额度：`text-embedding-v4` + `qwen3-rerank`） | 20 @ 5 | **0.0%** | **6.33 QPS** | 706.88 / 955.00 | 实时 DashScope API |

## 生态集成

- **[agentd](https://github.com/rfioly/agentd)**：配置 `CONTEXTD_URL` 与 `CONTEXTD_API_KEY` 后可选挂载 `knowledge_search` 工具，并透传 `X-Parent-Trace-ID`，确保多轮任务不会在 `contextd` trace ID 上发生冲突。
- **[trace2eval](https://github.com/rfioly/trace2eval)**：`scripts/export_trace2eval.py` 可将 `RetrievalTrace` JSONL 确定性导出为回归评测门禁数据。
- **[ue5-editor-agent](https://github.com/rfioly/ue5-editor-agent)**：共用轻量 stdio MCP 约定（`serverInfo.version` 动态读取包内 `__version__`）。

## 文档导航

- [docs/DECISIONS.md](docs/DECISIONS.md) — 架构决策记录（`ADR-001` .. `ADR-012`）
- [docs/LOADTEST.md](docs/LOADTEST.md) — 完整并发、排队与预算压缩压测数据
- [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) — 分阶段验收证据与明确范围边界
- [CHANGELOG.md](CHANGELOG.md) — 版本变更记录（`v0.1.0-stage0` → `v1.0.0`）
