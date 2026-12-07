# STAGE 4 验收报告 (`contextd`)

- **Tag**：`v0.5.0-stage4`（基线 `v0.4.0-stage3`）
- **Alembic**：`0002 (head)`（`alembic check` 零漂移）
- **基准语料**：`fastapi/fastapi` commit `0124309edd2a59c8413716739e267c4f4e6e2d14`（20 篇 Markdown，60 样本 = 25 `dev` + 35 `test`）

## 自动化全检 (`make ci`)

```text
.venv/bin/alembic upgrade head
.venv/bin/alembic check
No new upgrade operations detected.
make check
make[1]: Entering directory '/home/rfioly/contextd'
.venv/bin/ruff check src tests scripts migrations
All checks passed!
.venv/bin/ruff format --check src tests scripts migrations
67 files already formatted
.venv/bin/mypy
Success: no issues found in 48 source files
.venv/bin/pytest -q
............................                                             [100%]
28 passed in 1.03s
make[1]: Leaving directory '/home/rfioly/contextd'
```

## 阿里云百炼真实 API 盲测 `test` 集（35 条）消融对比

| 配置 | 模式 | MaxTokens | Recall@5 | Recall@10 | MRR | NDCG@10 | PackHitRate | 平均耗时(ms) | 平均打包Tokens | 错误分布 (ok/chunk/recall/rerank/budget) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `bm25_only@1500` | `bm25_only` | 1500 | 0.5143 | 0.6857 | 0.3063 | 0.3901 | 0.5143 | 9.49 | 986.7 | 18/0/6/11/0 |
| `dense_only@1500` | `dense_only` | 1500 | 0.5429 | 0.6000 | 0.3045 | 0.3693 | 0.5429 | 317.76 | 955.4 | 19/0/9/7/0 |
| `hybrid@1500` | `hybrid` | 1500 | 0.5714 | 0.7143 | 0.3031 | 0.3986 | 0.5714 | 302.65 | 981.7 | 20/0/4/11/0 |
| `hybrid_rerank@1500` | `hybrid_rerank` | 1500 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6286 | 592.65 | 938.2 | 22/0/4/9/0 |
| `hybrid_rerank@500` | `hybrid_rerank` | 500 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.3714 | 563.89 | 439.0 | 13/0/4/9/9 |
| `hybrid_rerank@1000` | `hybrid_rerank` | 1000 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6000 | 573.72 | 837.5 | 21/0/4/9/1 |
| `hybrid_rerank@2000` | `hybrid_rerank` | 2000 | 0.6286 | 0.6286 | 0.3338 | 0.4068 | 0.6286 | 565.65 | 938.2 | 22/0/4/9/0 |

## `trace2eval` 跨仓门禁闭环实测

- `export_trace2eval.py`: 导出 35 条 `hybrid_rerank@1500` 查询轨迹
- `trace2eval build`:
```text
read 35 traces from /tmp/ctx_t2e_traces.jsonl
generated 1 cases -> /tmp/ctx_t2e_suite/cases.jsonl
  34 collapsed as near-duplicates
  0 below the minimum score
  0 beyond the case limit
  clustering: threshold 0.60
  clustering: 1 clusters, 1 with more than one row
  clustering: largest cluster holds 35 rows
  clustering: 100% of the log sits in a cluster with others
report -> /tmp/ctx_t2e_suite/report.md
```
- `trace2eval run`:
```text
| Metric | Value |
| --- | --- |
| Cases | 1 |
| Passed | 1 |
| Failed | 0 |
| Pass rate | 100.00% |
| Fallback rate | 0.00% |
| Avg latency | — ms |
| p95 latency | — ms |
| Avg cost | $— |

written -> /tmp/ctx_t2e_m1.json
```
- `trace2eval check`:
```text
baseline
| Metric | Value |
| --- | --- |
| Cases | 1 |
| Passed | 1 |
| Failed | 0 |
| Pass rate | 100.00% |
| Fallback rate | 0.00% |
| Avg latency | — ms |
| p95 latency | — ms |
| Avg cost | $— |

current
| Metric | Value |
| --- | --- |
| Cases | 1 |
| Passed | 1 |
| Failed | 0 |
| Pass rate | 100.00% |
| Fallback rate | 0.00% |
| Avg latency | — ms |
| p95 latency | — ms |
| Avg cost | $— |

regressions
No regressions detected.

PASS: no regressions detected
```
