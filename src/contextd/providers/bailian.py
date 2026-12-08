"""Alibaba Cloud Bailian (DashScope) Embedder and Reranker clients."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, ClassVar

import httpx

_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
_EMBED_BATCH_LIMIT = 10
FREE_TIER_EMBED_MODELS: frozenset[str] = frozenset(
    {
        "text-embedding-v4",
        "qwen3.7-text-embedding",
        "qwen3.7-text-embedding-flash",
    }
)
FREE_TIER_RERANK_MODELS: frozenset[str] = frozenset(
    {
        "qwen3-rerank",
        "qwen3.7-text-rerank",
    }
)


class BailianAPIError(RuntimeError):
    """Raised when Bailian API fails after retries or returns invalid payload."""


class BailianEmbedder:
    """OpenAI-compatible Bailian text-embedding-v4 client with chunked batching and retries."""

    name: ClassVar[str] = "bailian"
    dimension: ClassVar[int] = 1024

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1",
        model: str = "text-embedding-v4",
        dim: int = 1024,
        budget: float = 30.0,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        strict_free_tier: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Bailian API key is required")
        if strict_free_tier and model not in FREE_TIER_EMBED_MODELS:
            raise ValueError(
                f"Model {model!r} is not in verified Bailian free-tier whitelist: "
                f"{sorted(FREE_TIER_EMBED_MODELS)}"
            )
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._dim = dim
        self._budget = budget
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._transport = transport
        self.total_usage_tokens = 0

    async def _post_batch(
        self,
        client: httpx.AsyncClient,
        batch: Sequence[str],
    ) -> list[list[float]]:
        url = f"{self._base_url}/embeddings"
        payload = {
            "model": self._model,
            "input": list(batch),
            "dimensions": self._dim,
            "encoding_format": "float",
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_exc: Exception | None = None
        for attempt in range(self._max_retries + 1):
            try:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code in _RETRYABLE_STATUS and attempt < self._max_retries:
                    await asyncio.sleep(self._backoff_base * (2**attempt))
                    continue
                if resp.status_code >= 400:
                    raise BailianAPIError(
                        f"Bailian embed error HTTP {resp.status_code}: {resp.text[:300]}"
                    )
                body: dict[str, Any] = resp.json()
                data = body.get("data")
                if not isinstance(data, list) or len(data) != len(batch):
                    raise BailianAPIError("Unexpected Bailian embeddings response shape")
                usage = body.get("usage")
                if isinstance(usage, dict):
                    self.total_usage_tokens += int(usage.get("total_tokens", 0))
                ordered = sorted(data, key=lambda item: int(item["index"]))
                return [[float(v) for v in item["embedding"]] for item in ordered]
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(self._backoff_base * (2**attempt))
                    continue
                raise BailianAPIError(f"Bailian embed transport error: {exc}") from exc
        raise BailianAPIError(f"Bailian embed failed: {last_exc}")

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self._budget),
            transport=self._transport,
        ) as client:
            for i in range(0, len(texts), _EMBED_BATCH_LIMIT):
                batch = texts[i : i + _EMBED_BATCH_LIMIT]
                out.extend(await self._post_batch(client, batch))
        return out


class BailianReranker:
    """DashScope text-rerank client supporting native and OpenAI-compatible endpoints."""

    name: ClassVar[str] = "bailian"

    def __init__(
        self,
        api_key: str,
        *,
        rerank_url: str = (
            "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"
        ),
        model: str = "qwen3-rerank",
        budget: float = 30.0,
        max_retries: int = 2,
        backoff_base: float = 0.5,
        strict_free_tier: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Bailian API key is required")
        if strict_free_tier and model not in FREE_TIER_RERANK_MODELS:
            raise ValueError(
                f"Model {model!r} is not in verified Bailian free-tier whitelist: "
                f"{sorted(FREE_TIER_RERANK_MODELS)}"
            )
        self._api_key = api_key
        self._rerank_url = rerank_url
        self._model = model
        self._budget = budget
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._transport = transport
        self.total_usage_tokens = 0

    async def rerank(
        self,
        query: str,
        docs: Sequence[str],
        *,
        top_n: int,
    ) -> list[tuple[int, float]]:
        if not docs or top_n <= 0:
            return []
        capped_n = min(top_n, len(docs))
        is_compat = "/compatible-api/" in self._rerank_url
        if is_compat:
            payload: dict[str, Any] = {
                "model": self._model,
                "query": query,
                "documents": list(docs),
                "top_n": capped_n,
                "return_documents": False,
            }
        else:
            payload = {
                "model": self._model,
                "input": {"query": query, "documents": list(docs)},
                "parameters": {"return_documents": False, "top_n": capped_n},
            }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self._budget),
            transport=self._transport,
        ) as client:
            last_exc: Exception | None = None
            for attempt in range(self._max_retries + 1):
                try:
                    resp = await client.post(self._rerank_url, json=payload, headers=headers)
                    if resp.status_code in _RETRYABLE_STATUS and attempt < self._max_retries:
                        await asyncio.sleep(self._backoff_base * (2**attempt))
                        continue
                    if resp.status_code >= 400:
                        raise BailianAPIError(
                            f"Bailian rerank error HTTP {resp.status_code}: {resp.text[:300]}"
                        )
                    body: dict[str, Any] = resp.json()
                    output = body.get("output")
                    results = (
                        output.get("results") if isinstance(output, dict) else body.get("results")
                    )
                    if not isinstance(results, list):
                        raise BailianAPIError("Unexpected Bailian rerank response shape")
                    usage = body.get("usage")
                    if isinstance(usage, dict):
                        self.total_usage_tokens += int(usage.get("total_tokens", 0))
                    pairs = [
                        (int(item["index"]), float(item["relevance_score"])) for item in results
                    ]
                    pairs.sort(key=lambda pair: (-pair[1], pair[0]))
                    return pairs[:capped_n]
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    if attempt < self._max_retries:
                        await asyncio.sleep(self._backoff_base * (2**attempt))
                        continue
                    raise BailianAPIError(f"Bailian rerank transport error: {exc}") from exc
            raise BailianAPIError(f"Bailian rerank failed: {last_exc}")
