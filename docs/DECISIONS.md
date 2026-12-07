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
