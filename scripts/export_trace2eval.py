"""CLI wrapper exporting contextd RetrievalTrace JSONL to trace2eval files."""

from __future__ import annotations

import argparse
from pathlib import Path

from contextd.tracing.export_trace2eval import (
    export_run_outputs_jsonl,
    export_traces_jsonl,
)
from contextd.tracing.writer import TraceWriter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export contextd traces for trace2eval")
    parser.add_argument("--in", dest="input_path", required=True, help="Input traces JSONL")
    parser.add_argument("--out", required=True, help="Output trace2eval JSONL")
    parser.add_argument(
        "--outputs-out", default="", help="Optional outputs JSONL for trace2eval run"
    )
    args = parser.parse_args(argv)

    traces = TraceWriter(args.input_path).read_all()
    count = export_traces_jsonl(traces, Path(args.out))
    if args.outputs_out:
        export_run_outputs_jsonl(traces, Path(args.outputs_out))
    print(f"exported={count} out={args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
