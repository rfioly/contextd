"""Reserved Provider protocol adapter placeholder for local ONNX runtime.

Active retrieval backends in contextd are `bailian` (API) and `fake` (deterministic test stub).
This module validates optional `[local]` dependencies (`pip install contextd[local]`) and model
directories, and raises `OptionalDependencyError` if inference is requested without a custom
runtime wiring.
"""

from __future__ import annotations

from collections.abc import Sequence
from importlib import import_module
from pathlib import Path
from typing import ClassVar


class OptionalDependencyError(RuntimeError):
    """Raised when optional `[local]` dependencies or reserved ONNX runtime are unavailable."""


def _require_onnx() -> tuple[object, object]:
    try:
        ort = import_module("onnxruntime")
        tok = import_module("tokenizers")
        return ort, tok
    except ImportError as exc:
        raise OptionalDependencyError(
            "Local ONNX provider requires optional dependencies: pip install 'contextd[local]'"
        ) from exc


class OnnxLocalEmbedder:
    """Reserved Embedder adapter placeholder; active backends are `bailian` and `fake`."""

    name: ClassVar[str] = "onnx_local"
    dimension: ClassVar[int] = 1024

    def __init__(self, model_dir: str | Path) -> None:
        _require_onnx()
        path = Path(model_dir)
        if not path.exists():
            raise OptionalDependencyError(f"ONNX embed model dir not found: {path}")
        self._model_dir = path

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise OptionalDependencyError(
            f"ONNX embedding inference is a reserved placeholder ({self._model_dir}); "
            "use provider='bailian' or provider='fake'"
        )


class OnnxLocalReranker:
    """Reserved Reranker adapter placeholder; active backends are `bailian` and `fake`."""

    name: ClassVar[str] = "onnx_local"

    def __init__(self, model_dir: str | Path) -> None:
        _require_onnx()
        path = Path(model_dir)
        if not path.exists():
            raise OptionalDependencyError(f"ONNX rerank model dir not found: {path}")
        self._model_dir = path

    async def rerank(
        self,
        query: str,
        docs: Sequence[str],
        *,
        top_n: int,
    ) -> list[tuple[int, float]]:
        raise OptionalDependencyError(
            f"ONNX rerank inference is a reserved placeholder ({self._model_dir}); "
            "use provider='bailian' or provider='fake'"
        )
