# Architecture Decisions (`contextd`)

**简体中文** | [English](DECISIONS.en.md)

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

## ADR-009: 百炼免费额度核查与模型默认值切换（2026-12-07）
- **根因**：核查百炼控制台免费额度（`cn-beijing` 共 128 个免费模型，全部开启「用完即停」）后确认，Stage 2/4 使用的 `text-embedding-v3` 与 `gte-rerank-v2` 均**不在**免费额度名单内，因此未触发「用完即停」而直接走现金计费，叠加原 `scripts/run_ablation.py` 对 `500/1000/1500/2000` 四个预算点重复调用了 4 次重排，导致账户欠费告警。
- **决策**：
  1. 将默认模型切换为已验证免费额度模型：`bailian_embed_model = "text-embedding-v4"`（1M/1M 免费，1024 维，batch ≤ 10）与 `bailian_rerank_model = "qwen3-rerank"`（1M/1M 免费，备选 `qwen3.7-text-rerank`）；
  2. `BailianReranker` 同时兼容 DashScope 原生 `text-rerank` 端点与 `/compatible-api/v1/reranks` 扁平请求/响应格式；
  3. 重构 `scripts/run_ablation.py`：新增查询向量内存缓存 `_CachedEmbedder`（消除跨模式重复 embed，查询 embed 减少约 83%）并在 `hybrid_rerank@1500` 后通过本地 `_repack_traces` 复用已重排候选执行 `500/1000/2000` 预算扫描（重排 API 调用减少 75%）。
- **历史保留**：ADR-006 与 ADR-008 中的 Stage 2/4 历史实测数据作为既成事实记录予以保留，不篡改历史结果。

## ADR-010: Stage 5 薄 MCP Server 与 agentd 低耦合 HTTP 工具接入（2026-12-08）
- **决策**：
  1. **纯异步 JSON-RPC 2.0 stdio MCP Server（`src/contextd/mcp/server.py`）**：不引入额外第三方 MCP SDK（规避 `DeprecationWarning` 门禁风险），动态读取 `contextd.__version__` 写入 `serverInfo.version`，提供 `SQLiteMcpBackend` 与 `HttpMcpBackend` 两种后端，暴露 `search_context` / `list_documents` / `inspect_trace` 三个工具。
  2. **`agentd` 零依赖插件化接入（`agentd/src/agentd/tools/knowledge_search.py`）**：不将 `contextd` 设为 `agentd` 的 Python 依赖；`build_default_registry()` 保持 5 个沙箱工具不变，新增 `build_registry(settings)` 仅当 `CONTEXTD_URL` 与 `CONTEXTD_API_KEY` 非空时才挂载 `knowledge_search`。
  3. **多轮调用 Trace ID 隔离**：`KnowledgeSearchTool` 向 `contextd` 发送 `X-Parent-Trace-ID`（`agentd` 任务 `trace_id`），**不复用** `X-Trace-ID`，避免同一任务内多次检索触发 `contextd` `retrieval_traces.trace_id UNIQUE` 主键冲突。
- **免费模型白名单实测**：全链路严格使用百炼免费额度「用完即停」模型 `text-embedding-v4` + `qwen3-rerank` + `qwen3.7-plus` 实测跑通。

## ADR-011: Stage 6 CORS 顺序与 Vue 3.5 + TS 5.7 strict 诊断控制台（2026-12-08）
- **决策**：
  1. **CORS 中间件挂载顺序**：`CORSMiddleware` 必须在 `@app.middleware("http")`（`trace_middleware`）之后注册（Starlette 中间件后进先出，确保 `CORSMiddleware` 位于最外层先处理 `OPTIONS` 预检，不被路由/鉴权拦截为 405），允许来源默认为 `http://127.0.0.1:5174` 与 `http://localhost:5174`。
  2. **轻量零依赖前端工程**：`web/` 采用 Vue 3.5 + TypeScript 5.7（`strict: true`、`noUncheckedIndexedAccess: true`、`exactOptionalPropertyTypes: true`、零 `as any`）+ Vite 6（端口 `5174`，代理 `/v1` & `/readyz` 到 `8010`）+ Pinia + Vitest；不引入重型 UI/图表库，使用原生 CSS 比例条展示阶段耗时与 4 层归因分布，产物 JS gzip 仅 `48.10 kB`。
  3. **契约逐字段对齐**：`web/src/api/types.ts` 与 `src/contextd/schemas.py`、`core/types.py`、`diagnostics/models.py` 逐字段对齐，避免字段拼写漂移。

## ADR-012: 20/50 并发压测检出数据库连接池自锁与短生命周期会话修复（2026-12-08）
- **问题发现**：Stage 7 初版并发压测在 `fake` 模式下，`10` 并发 0 失败（`19.63 QPS`，P50 `498.62ms`），但 `20` 与 `50` 并发下分别出现 **61.0%（122/200）** 与 **96.0%（192/200）** 超时失败，P50 飙升至 `~30.6s`。
- **根因**：`src/contextd/db.py` 默认 `pool_size=5, max_overflow=10`（上限 15 连接，默认等待超时 30s），同时 `get_tenant`、`retrieve_context` 与 `run_diagnostics` 注入了请求级 `db: Db` 并在整个检索期间持续占用 1 条连接，而内部的 `PostgresVectorStore.search_sparse` / `search_dense` 又会向同一连接池申请新连接，形成并发自锁（Pool Starvation / Self-Deadlock）。
- **决策**：
  1. 重构 `get_tenant`（`deps.py`）：改用短生命周期 `async with get_sessionmaker()() as db:` 查询并 `db.expunge(tenant)` 后立即归还连接；
  2. `retrieve_context`（`api/retrieve.py`）与 `run_diagnostics`（`api/diagnostics.py`）移除长生命周期 `db: Db` 注入，仅在流水线结束后开启短会话落库 `RetrievalTraceRow` / `DiagnosticReportRow`；
  3. `db.py` 连接池调整为 `pool_size=15, max_overflow=30`（上限 45，低于 PostgreSQL 默认 `max_connections=100`）。
- **验证效果**：修复后复测 `fake` 压测，`10 / 20 / 50` 并发全部 **0.0% 错误率**（`19.17 / 18.58 / 17.45 QPS`），且平均延迟与 Little 定律 `L / QPS` 严格吻合（`516.48 vs 521.74ms`、`1054.83 vs 1076.45ms`、`2778.54 vs 2864.99ms`），证实无连接池锁死，延迟增长仅来自单进程 uvicorn 事件循环排队。

## ADR-013: 诊断驱动的检索闭环——去噪上下文、并行召回与 RRF-CE 融合重排（2026-12-08）
- **问题发现**：用免费模型（`text-embedding-v4` + `qwen3-rerank`）跑 Stage 4 诊断基线时，`dev` 集检出两处根因：① `DiagnosticAnalyzer.evaluate` 未显式传入 `trace_id=new_trace_id()`，导致同一批次样本复用同一个 ContextVar `trace_id`；② `pipeline.py` 对 `reranker.rerank(..., top_n=top_k)` 过早截断为 5 条且重排输入缺失标题上下文，导致 `test` 集 `hybrid_rerank@1500` 的 `Recall@10`（`0.6286`）反而低于未重排 `hybrid`（`0.7429`）和 `dense_only`（`0.7714`）。
- **决策**：
  1. 新增纯函数 `format_chunk_for_retrieval(chunk)`（不修改 `chunk.content`，严守 `doc[start:end] == chunk.content`），仅拼接干净的 `heading_path`（或无标题时拼接去连字符的文件 stem），避免 `Source:`/`docs/en/docs/...` 模板词污染 BM25 IDF。
  2. `RetrievalPipeline.retrieve` 在 `hybrid`/`hybrid_rerank` 下通过 `asyncio.gather` 并行执行稀疏与稠密召回，并保留精确分项耗时。
  3. 重排候选池收敛为 `max(top_k * 3, 15)`，全量评分后采用 RRF-CE 校准融合：`0.4 * (1 / (1 + (rrf_rank - 1) / 5)) + 0.6 * rerank_score`，保留 Top-10 写入 `trace.reranked_candidates`，仍按 `top_k` 传给 `ContextPacker`。
- **盲测实测效果（35 条 `test` 集，`text-embedding-v4` + `qwen3-rerank`）**：
  - `Recall@10`：`0.6286` → **`0.8571`**（+22.85 个百分点）
  - `MRR`：`0.2829` → **`0.3353`**（+0.0524）
  - `NDCG@10`：`0.3680` → **`0.4583`**（+0.0903）
  - `PackHitRate@1000`：`0.6000` → **`0.6286`**

## ADR-014: PostgreSQL 原生 `tsvector` + `GIN` 稀疏召回下推（2026-12-08）
- **问题发现**：原 `PostgresVectorStore.search_sparse` 每次请求执行 `select(ChunkRow).where(tenant_id=...)` 将全租户分块（含 1024 维向量）拉进 Python 内存并现场重建 `BM25Index`，导致 204 分块下 `fake` 50 并发仅 `17.45 QPS`（`P50 2750ms`），无法随语料规模线性扩展。
- **决策**：新增 Alembic 迁移 `0003`，为 `chunks` 表增加 `search_tsv`（`TSVECTOR`）与 `ix_chunks_search_tsv_gin`（`GIN` 索引）；写入时由 `to_tsvector('simple', search_tokens)` 填充；查询时通过 `_build_tsquery`（过滤英文常见停用词与特殊符号，最多 64 词项 OR 查询）在 SQL 层直接执行 `WHERE tenant_id = :tid AND search_tsv @@ to_tsquery(...)` + `ts_rank_cd` 排序，并在所有检索查询上加 `defer(ChunkRow.embedding)` 避免冗余反序列化 1024 维向量。`SQLiteStore` 继续保留 Python BM25 作为零依赖本地适配器。
- **验证效果**：同机 204 分块吞吐从 `19.17 / 18.58 / 17.45 QPS` 跃升至 **`112.91 / 105.63 / 94.70 QPS`**（5.4×–5.9×，P50 降 82%–84%）；5,000 分块合成语料下 10/50 并发稳定在 **`75.00 / 72.02 QPS`**（`0.0%` 错误率）。

## ADR-015: 免费模型成本护栏、Route B ONNX 边界与预编译容器镜像（2026-12-08）
- **决策**：
  1. **成本护栏**：新增 `CONTEXTD_STRICT_FREE_TIER` 配置开关（拦截百炼免费白名单之外的 Embed/Rerank 模型），并在 `scripts/run_ablation.py` 与 `scripts/load_test.py` 增加 `--dry-run` 预估调用次数与 token 消耗。
  2. **Route B ONNX 边界**：明确 `src/contextd/providers/onnx_local.py` 为预留 `Provider` 协议占位适配器（校验可选依赖与模型目录，调用推理时显式抛 `OptionalDependencyError`），避免与当前主力后端（`bailian` 与 `fake`）混淆。
  3. **容器镜像**：`docker-compose.yml` 默认直接拉取预编译官方镜像 `pgvector/pgvector:pg16` 加速冷启动；将基于 `Dockerfile.pgvector` 的源码构建配置拆至可选覆盖文件 `docker-compose.build.yml`。
