# Stage 7 Verification Report (`v1.0.0`)

Date: 2026-12-08

## 1. Local Static Checks & Unit/Integration Tests

- **Backend (`make ci`)**:
  - `alembic upgrade head` & `alembic check`: `No new upgrade operations detected.`
  - `ruff check src tests scripts migrations`: All checks passed
  - `ruff format --check src tests scripts migrations`: All formatted
  - `mypy`: `Success: no issues found in 50 source files`
  - `pytest -q`: `34 passed`
- **Frontend (`web/`)**:
  - `npm run typecheck` (`vue-tsc --noEmit`): 0 errors
  - `npm run test` (`vitest run`): 3 files, `6 passed`
  - `npm run build`: `dist/assets/index-DMJ1uwEn.js` `128.67 kB │ gzip: 48.10 kB`

## 2. Load Test & Pool Deadlock Fix (`scripts/load_test.py`)

- **Before (`pool_size=5, max_overflow=10` + request-scoped `Db` deadlock)**: `10` conc `0%` errors (`19.63 QPS`); `20` conc `61.0%` errors; `50` conc `96.0%` errors.
- **After (short-lived sessions in `get_tenant`/`retrieve_context`/`run_diagnostics` + `pool_size=15, max_overflow=30`, ADR-012)**:
  - Ingest (`fake`): `20 docs / 204 chunks` in `0.450s` (**`452.84 chunks/s`**, 0 errors)
  - Retrieve (`fake`, 200 reqs): `@10` `19.17 QPS` (`P50 525.49ms`, 0% err) · `@20` `18.58 QPS` (`P50 1061.91ms`, 0% err) · `@50` `17.45 QPS` (`P50 2750.14ms`, 0% err)
  - Retrieve (`bailian` free-tier `text-embedding-v4` + `qwen3-rerank`): `20@5` **`6.33 QPS`** (`P50 706.88ms`, `P95 955.00ms`, 0% err)

## 3. Visual Assets

- `docs/images/architecture.png` (`65.5 KB`)
- `docs/images/demo.gif` (`254.7 KB`)

## 4. Security & Authorship Audit

- All commits authored by `rfioly <187165360+rfioly@users.noreply.github.com>`.
- Zero `.env`, API keys (`sk-`), or local secret paths committed.

## 5. GitHub Actions CI (`rfioly/contextd`)

- Run URL: https://github.com/rfioly/contextd/actions/runs/47951002915 (`completed` / `success`)
  - `python` job: `success` (45s)
  - `web` job: `success` (27s)
