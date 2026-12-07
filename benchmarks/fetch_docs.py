"""Fetch locked FastAPI documentation snapshot listed in benchmarks/MANIFEST.json."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

BENCH_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BENCH_DIR / "MANIFEST.json"


def fetch_locked_docs(*, force: bool = False) -> Path:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    raw_base: str = manifest["raw_base_url"].rstrip("/")
    commit: str = manifest["commit"]
    files: list[str] = manifest["files"]
    cache_dir = BENCH_DIR / ".cache" / f"fastapi_{commit[:8]}"
    cache_dir.mkdir(parents=True, exist_ok=True)

    with httpx.Client(timeout=20.0, follow_redirects=True) as client:
        for rel in files:
            dest = cache_dir / rel
            if dest.exists() and not force:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = f"{raw_base}/{commit}/{rel}"
            resp = client.get(url)
            resp.raise_for_status()
            dest.write_text(resp.text, encoding="utf-8", newline="\n")
    return cache_dir


if __name__ == "__main__":
    out_dir = fetch_locked_docs()
    print(f"cached_docs_dir={out_dir}")
