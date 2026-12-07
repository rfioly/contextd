"""Prometheus metrics registry and collectors for contextd."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Histogram

CONTEXTD_REGISTRY = CollectorRegistry()

retrieve_requests_total = Counter(
    "contextd_retrieve_requests_total",
    "Total retrieval requests processed by mode and status.",
    labelnames=("mode", "status"),
    registry=CONTEXTD_REGISTRY,
)

stage_duration_seconds = Histogram(
    "contextd_stage_duration_seconds",
    "Latency distribution of each retrieval pipeline stage in seconds.",
    labelnames=("stage",),
    registry=CONTEXTD_REGISTRY,
)

dropped_chunks_total = Counter(
    "contextd_dropped_chunks_total",
    "Total candidate chunks dropped during packing by reason.",
    labelnames=("reason",),
    registry=CONTEXTD_REGISTRY,
)

context_compression_ratio = Histogram(
    "contextd_context_compression_ratio",
    "Distribution of packed_tokens_total / candidate_tokens_total.",
    buckets=(0.1, 0.25, 0.5, 0.75, 0.9, 1.0),
    registry=CONTEXTD_REGISTRY,
)
