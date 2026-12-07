"""Optional local ONNX runtime drivers (requires `pip install contextd[local]`)."""

from __future__ import annotations

from collections.abc import Sequence
from importlib import import_module
from pathlib import Path
from typing import ClassVar


class OptionalDependencyError(RuntimeError):
    """Raised when optional `[local]` dependencies or model files are unavailable."""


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
    """Placeholder wrapper validating local ONNX model directory and optional runtime."""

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
            f"ONNX inference pipeline not configured for {self._model_dir}"
        )


class OnnxLocalReranker:
    """Placeholder wrapper validating local ONNX rerank model directory."""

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
        raise OptionalDependencyError(f"ONNX rerank inference not configured for {self._model_dir}")
