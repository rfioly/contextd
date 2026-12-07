"""Deterministic UTF-8 JSONL writer and reader for RetrievalTrace."""

from __future__ import annotations

import json
from pathlib import Path

from ..core.types import RetrievalTrace


class TraceWriter:
    """Appends and reads RetrievalTrace records as deterministic single-line JSONL."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def append(self, trace: RetrievalTrace) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = trace.model_dump(mode="json")
        line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")

    def read_all(self) -> list[RetrievalTrace]:
        if not self._path.exists():
            return []
        traces: list[RetrievalTrace] = []
        for raw in self._path.read_text(encoding="utf-8").splitlines():
            stripped = raw.strip()
            if stripped:
                traces.append(RetrievalTrace.model_validate_json(stripped))
        return traces
