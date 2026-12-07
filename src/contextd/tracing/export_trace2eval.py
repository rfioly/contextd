"""Deterministic exporter converting RetrievalTrace JSONL to trace2eval format."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..core.types import RetrievalTrace
from ..diagnostics.models import SampleDiagnosis


def trace_to_eval_record(
    trace: RetrievalTrace,
    *,
    diagnosis: SampleDiagnosis | None = None,
) -> dict[str, Any]:
    """Convert one RetrievalTrace into a deterministic trace2eval JSONL object."""
    packed_texts = [f"{p.citation}\n{p.chunk.content}" for p in trace.packed_chunks]
    output_text = "\n\n".join(packed_texts)
    has_output = bool(trace.packed_chunks)

    if diagnosis is not None and diagnosis.stage != "ok":
        status = "failed"
    elif has_output:
        status = "ok"
    else:
        status = "empty"

    record: dict[str, Any] = {
        "id": trace.trace_id,
        "trace_id": trace.trace_id,
        "input": trace.query,
        "output": output_text,
        "status": status,
        "mode": trace.mode,
        "latency_ms": float(trace.stage_timings_ms.get("total_ms", 0.0)),
        "packed_count": len(trace.packed_chunks),
        "dropped_count": len(trace.dropped_chunks),
        "dropped_reasons": [d.reason for d in trace.dropped_chunks],
        "tokens": {
            "candidate_tokens_total": trace.token_stats.candidate_tokens_total,
            "packed_tokens_total": trace.token_stats.packed_tokens_total,
            "total_tokens": trace.token_stats.packed_tokens_total,
        },
    }
    if status != "ok":
        record["feedback"] = "negative"
    if diagnosis is not None:
        record["diagnosis_stage"] = diagnosis.stage
    return record


def export_traces_jsonl(
    traces: Sequence[RetrievalTrace],
    output_path: Path,
    *,
    diagnoses_by_trace: dict[str, SampleDiagnosis] | None = None,
) -> int:
    """Sort deterministically by (ts_utc, trace_id) and write trace2eval JSONL."""
    ordered = sorted(traces, key=lambda t: (t.ts_utc, t.trace_id))
    lines = [
        json.dumps(
            trace_to_eval_record(
                t,
                diagnosis=diagnoses_by_trace.get(t.trace_id) if diagnoses_by_trace else None,
            ),
            ensure_ascii=False,
            sort_keys=True,
        )
        for t in ordered
    ]
    payload = ("\n".join(lines) + "\n") if lines else ""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(payload, encoding="utf-8", newline="\n")
    return len(lines)


def export_run_outputs_jsonl(traces: Sequence[RetrievalTrace], output_path: Path) -> int:
    """Write {id, output} JSONL consumable by `trace2eval run --outputs`."""
    ordered = sorted(traces, key=lambda t: (t.ts_utc, t.trace_id))
    lines = [
        json.dumps(
            {
                "id": t.trace_id,
                "output": "\n\n".join(f"{p.citation}\n{p.chunk.content}" for p in t.packed_chunks),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        for t in ordered
    ]
    payload = ("\n".join(lines) + "\n") if lines else ""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(payload, encoding="utf-8", newline="\n")
    return len(lines)
