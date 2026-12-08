"""Factory assembling Embedder and Reranker from Settings."""

from __future__ import annotations

from ..config import Settings
from ..protocols.provider import Embedder, Reranker
from .bailian import BailianEmbedder, BailianReranker
from .fake import DeterministicFakeEmbedder, LexicalFakeReranker
from .onnx_local import OnnxLocalEmbedder, OnnxLocalReranker


def build_providers(settings: Settings) -> tuple[Embedder, Reranker]:
    """Instantiate configured Embedder and Reranker pair."""
    if settings.provider == "fake":
        return (
            DeterministicFakeEmbedder(dim=settings.bailian_embed_dim),
            LexicalFakeReranker(),
        )
    if settings.provider == "bailian":
        return (
            BailianEmbedder(
                api_key=settings.bailian_api_key,
                base_url=settings.bailian_base_url,
                model=settings.bailian_embed_model,
                dim=settings.bailian_embed_dim,
                budget=settings.provider_request_budget,
                max_retries=settings.provider_max_retries,
                strict_free_tier=settings.strict_free_tier,
            ),
            BailianReranker(
                api_key=settings.bailian_api_key,
                rerank_url=settings.bailian_rerank_url,
                model=settings.bailian_rerank_model,
                budget=settings.provider_request_budget,
                max_retries=settings.provider_max_retries,
                strict_free_tier=settings.strict_free_tier,
            ),
        )
    return (
        OnnxLocalEmbedder(settings.onnx_embed_model_dir),
        OnnxLocalReranker(settings.onnx_rerank_model_dir),
    )
