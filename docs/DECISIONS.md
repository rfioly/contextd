# Architecture Decisions (`contextd`)

## ADR-001: 端口与配置隔离（不与 `agentd` 冲突）
- **决策**：PostgreSQL `pgvector` 使用宿主端口 `5433:5432`，FastAPI 使用 `8010`，后续 Vue 控制台使用 `5174`；环境变量统一使用 `CONTEXTD_` 前缀。
- **原因**：本机 WSL 同时运行 `agentd`（占用 `5432`/`8000`/`5173`），避免联调时端口抢占与 `.env` 串台。

## ADR-002: 双存储底座（PostgreSQL `pgvector` + 嵌入式 `SQLiteStore`）
- **决策**：生产服务采用单库 PostgreSQL 16 + `pgvector`；单测与离线评测采用零外部依赖的 `aiosqlite` 适配器，共享 `VectorStore` 协议。
- **原因**：单库可用 SQL 强一致实现 `tenant_id` 隔离，避免多库双写漂移；SQLite 保证离线测试 1 秒内跑完且不依赖容器。

## ADR-003: 协议层与实现层严格解耦
- **决策**：`protocols/__init__.py` 仅导出 `Protocol` 定义，协议常量全部标注 `ClassVar`，异步超时参数统一命名为 `budget`。
- **原因**：规避循环导入、mypy `ClassVar` 冲突及 ruff `ASYNC109` 告警。

## ADR-004: 本地开发采用多阶段 `Dockerfile.pgvector` 编译 `pgvector v0.8.0`
- **决策**：基于本机已缓存的 `postgres:16-alpine` + 清华 Alpine 源多阶段编译 `pgvector v0.8.0`，仅拷贝 `vector.so` 与 `extension/vector*` 至最终镜像；GitHub Actions CI 在海外 runner 仍直接使用官方 `pgvector/pgvector:pg16`。
- **原因**：实测国内三个 Docker 镜像源拉取 `pgvector/pgvector:pg16` 均挂起或限流，且 Alpine 3.24 apk 的 `postgresql-pgvector` 编译依赖 PG 18（ABI 不兼容）。多阶段编译镜像体积与官方一致且不依赖第三方镜像站。

## ADR-005: Stage 1 核心类型、切分偏移不变量与 SQLite BM25 基线
- **决策**：`Chunk` 冗余携带 `source_path`；`MarkdownChunker` 产出的所有片段均保证 `doc.content[start_char:end_char] == content`；`SQLiteStore` 使用确定性 BM25（`k1=1.5, b=0.75`）并以 `(-score, chunk_id)` 解决平局。
- **原因**：`source_path` 让后续 `ContextPacker` 与 4 层错误归因无需二次回表即可直接生成引用与锚点比对；精确切片不变量为 Stage 4 的 `chunk_miss` 诊断提供零误差基线。

## ADR-006: Stage 2 融合参数、Packer 预算语义与百炼批量分片
- **决策**：RRF 默认 `k=60`；`ContextPacker` 不做句中截断，超出 `max_tokens` 时整块记为 `budget_exceeded`，并以 `(source_path, doc_id, chunk_index)` 稳定排序照顾 Prefix Caching；`BailianEmbedder` 按 `10` 条/批分片提交。
- **原因**：整块裁剪与显式 `dropped_reason` 为 Stage 4 `budget_drop` 诊断提供精确可归因边界；阿里云百炼 `text-embedding-v3` 单次批量上限较小，10 条/批可兼顾吞吐与稳定性。

## ADR-007: Stage 3 单库 pgvector HNSW、SQL 强隔离与游标分页
- **决策**：生产存储使用 PostgreSQL 16 + `pgvector` 单库存储 5 张表；`chunks.embedding` 固定 `Vector(1024)` + HNSW cosine 索引，所有查询在 SQL `WHERE tenant_id = :tid` 层过滤；列表端点全部采用 `(created_at, id)` 游标分页；Prometheus 使用独立 `CONTEXTD_REGISTRY`。
- **原因**：单库事务保证文档、切片与向量删除更新强一致；SQL 过滤杜绝向量 Top-K 后过滤导致的多租户数据泄漏与召回数量缩水；独立 Registry 避免测试多 app 实例注册冲突。

## ADR-008: Stage 4 4 层确定性归因与 FastAPI 盲测 `test` 集消融实测
- **基准锁定**：`fastapi/fastapi` commit `0124309edd2a59c8413716739e267c4f4e6e2d14` 下 20 篇官方教程/进阶文档，60 条原文绝对锚点样本（25 `dev` + 35 `test`）。消融数字全部来自未调参的 35 条 `test` 盲测集 + 阿里云百炼 `text-embedding-v3` & `gte-rerank-v2` 真实运行：

| 配置 | 模式 | MaxTokens | Recall@5 | Recall@10 | MRR | NDCG@10 | PackHitRate | 平均耗时(ms) | 平均打包Tokens | 错误分布 (ok/chunk/recall/rerank/budget) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only@1500` | `bm25_only` | 1500 | 0.5143 | 0.6857 | 0.3063 | 0.3901 | 0.5143 | 9.49 | 986.7 | 18/0/6/11/0 |
| `dense_only@1500` | `dense_only` | 1500 | 0.5429 | 0.6000 | 0.3045 | 0.3693 | 0.5429 | 317.76 | 955.4 | 19/0/9/7/0 |
| `hybrid@1500` | `hybrid` | 1500 | 0.5714 | 0.7143 | 0.3031 | 0.3986 | 0.5714 | 302.65 | 981.7 | 20/0/4/11/0 |
| `hybrid_rerank@1500` | `hybrid_rerank` | 1500 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6286 | 592.65 | 938.2 | 22/0/4/9/0 |
| `hybrid_rerank@500` | `hybrid_rerank` | 500 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.3714 | 563.89 | 439.0 | 13/0/4/9/9 |
| `hybrid_rerank@1000` | `hybrid_rerank` | 1000 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6000 | 573.72 | 837.5 | 21/0/4/9/1 |
| `hybrid_rerank@2000` | `hybrid_rerank` | 2000 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6286 | 565.65 | 938.2 | 22/0/4/9/0 |

- **诊断价值**：4 层漏斗能够把“没命中”精准拆解为 `chunk_miss` / `recall_miss` / `rerank_drop` / `budget_drop`（而非笼统归因“RAG 效果差”），可直接指导下一轮是改切分、调召回还是放宽 `max_tokens` 预算。
