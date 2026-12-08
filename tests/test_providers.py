"""Tests for fake, Bailian (mocked) and optional ONNX providers."""

from __future__ import annotations

import json
import math

import httpx
import pytest

from contextd.config import Settings
from contextd.providers.bailian import BailianAPIError, BailianEmbedder, BailianReranker
from contextd.providers.factory import build_providers
from contextd.providers.fake import DeterministicFakeEmbedder, LexicalFakeReranker
from contextd.providers.onnx_local import OnnxLocalEmbedder, OptionalDependencyError


async def test_fake_embedder_deterministic_and_normalized() -> None:
    emb = DeterministicFakeEmbedder()
    assert emb.dimension == 1024
    v1 = await emb.embed(["FastAPI async pooling", "PostgreSQL pgvector"])
    v2 = await emb.embed(["FastAPI async pooling", "PostgreSQL pgvector"])
    assert v1 == v2
    assert len(v1[0]) == 1024
    norm = math.sqrt(sum(x * x for x in v1[0]))
    assert abs(norm - 1.0) < 1e-6


async def test_fake_reranker_orders_relevant_first() -> None:
    rr = LexicalFakeReranker()
    res = await rr.rerank(
        "pgvector cosine",
        ["unrelated billing invoice", "pgvector cosine similarity index"],
        top_n=2,
    )
    assert res[0][0] == 1
    assert res[0][1] > res[1][1]


async def test_bailian_embedder_batches_and_retries_429() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "rate_limit"})
        body = json.loads(request.content.decode("utf-8"))
        items = body["input"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": idx, "embedding": [float(idx + 1), 0.5]} for idx in range(len(items))
                ],
                "usage": {"total_tokens": len(items) * 3},
            },
        )

    emb = BailianEmbedder(
        api_key="test-key",
        dim=2,
        max_retries=2,
        backoff_base=0.001,
        transport=httpx.MockTransport(handler),
    )
    # 12 texts -> 2 batches (10 + 2); first call fails 429 then succeeds
    vecs = await emb.embed([f"doc {i}" for i in range(12)])
    assert len(vecs) == 12
    assert len(calls) == 3
    assert emb.total_usage_tokens == 36


async def test_bailian_reranker_retries_and_empty_boundary() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "qwen3-rerank"
        assert "input" in body and "parameters" in body
        if attempts == 1:
            return httpx.Response(503, text="unavailable")
        return httpx.Response(
            200,
            json={
                "output": {
                    "results": [
                        {"index": 1, "relevance_score": 0.92},
                        {"index": 0, "relevance_score": 0.31},
                    ]
                },
                "usage": {"total_tokens": 18},
            },
        )

    rr = BailianReranker(
        api_key="test-key",
        max_retries=1,
        backoff_base=0.001,
        transport=httpx.MockTransport(handler),
    )
    assert await rr.rerank("q", [], top_n=5) == []
    res = await rr.rerank("q", ["doc0", "doc1"], top_n=2)
    assert res == [(1, 0.92), (0, 0.31)]
    assert rr.total_usage_tokens == 18


async def test_bailian_error_on_401() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "invalid api key"})

    emb = BailianEmbedder(
        api_key="bad",
        max_retries=0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(BailianAPIError):
        await emb.embed(["hello"])


def test_optional_onnx_and_factory() -> None:
    with pytest.raises(OptionalDependencyError):
        OnnxLocalEmbedder("/nonexistent")
    emb, rr = build_providers(Settings(provider="fake"))
    assert emb.name == "fake"
    assert rr.name == "fake"


async def test_bailian_reranker_compatible_api_format() -> None:
    seen_payload: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_payload
        seen_payload = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.91},
                    {"index": 0, "relevance_score": 0.25},
                ],
                "usage": {"total_tokens": 15},
            },
        )

    rr = BailianReranker(
        api_key="test-key",
        rerank_url="https://dashscope.aliyuncs.com/compatible-api/v1/reranks",
        transport=httpx.MockTransport(handler),
    )
    res = await rr.rerank("q", ["doc0", "doc1"], top_n=2)
    assert res == [(1, 0.91), (0, 0.25)]
    assert seen_payload["model"] == "qwen3-rerank"
    assert seen_payload["query"] == "q"
    assert seen_payload["documents"] == ["doc0", "doc1"]
    assert "input" not in seen_payload
    assert rr.total_usage_tokens == 15


def test_settings_bailian_free_tier_defaults() -> None:
    s = Settings()
    assert s.bailian_embed_model == "text-embedding-v4"
    assert s.bailian_rerank_model == "qwen3-rerank"


def test_strict_free_tier_guardrail() -> None:
    import pytest

    BailianEmbedder(api_key="k", model="text-embedding-v3")
    BailianReranker(api_key="k", model="gte-rerank-v2")

    BailianEmbedder(api_key="k", model="text-embedding-v4", strict_free_tier=True)
    BailianReranker(api_key="k", model="qwen3-rerank", strict_free_tier=True)

    with pytest.raises(ValueError, match="free-tier whitelist"):
        BailianEmbedder(api_key="k", model="text-embedding-v3", strict_free_tier=True)
    with pytest.raises(ValueError, match="free-tier whitelist"):
        BailianReranker(api_key="k", model="gte-rerank-v2", strict_free_tier=True)
