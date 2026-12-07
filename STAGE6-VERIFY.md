# Stage 6 Verification Report (`v0.7.0-stage6`)

Date: 2026-12-08

## 1. Backend Checks (`make ci`)

```text
No new upgrade operations detected.
.venv/bin/ruff check src tests scripts migrations -> All checks passed!
.venv/bin/ruff format --check src tests scripts migrations -> 72 files already formatted
.venv/bin/mypy -> Success: no issues found in 50 source files
.venv/bin/pytest -q -> 34 passed in 1.08s
```
(Includes `tests/test_cors.py` verifying `OPTIONS /v1/retrieve` & `GET /healthz` CORS behavior.)

## 2. Frontend Checks (`web/`)

- `npm run typecheck` (`vue-tsc --noEmit`): 0 errors (`strict: true`, zero `as any`)
- `npm run test` (`vitest run`): **3 test files, 6 passed** (`client.test.ts` 3, `WaterfallView.test.ts` 2, `DiagnosticsView.test.ts` 1)
- `npm run build` (`vue-tsc --noEmit && vite build`):
  - `dist/index.html`: `0.42 kB │ gzip: 0.31 kB`
  - `dist/assets/index-DRwZroWs.css`: `3.60 kB │ gzip: 1.27 kB`
  - `dist/assets/index-DMJ1uwEn.js`: `128.67 kB │ gzip: 48.10 kB`

## 3. Live 4-View Verification (`ego-browser` against `uvicorn:8010` + `vite:5174`)

```json
{
  "readyText": "readyz: ok",
  "chunkCount": 3,
  "denseIncluded": 3,
  "droppedHasBudgetExceeded": true,
  "boxCount": 2,
  "diffVisible": true,
  "filteredRows": 2,
  "replayedVal": "Nebula RPC port"
}
```
Verified end-to-end across `/documents` (ingest & chunk offsets), `/playground` (`dense_only` + `hybrid_rerank@30` triggering `budget_exceeded`), `/traces` (side-by-side 2-trace Diff), and `/diagnostics` (4-layer filter + 1-click Replay back to Playground).
