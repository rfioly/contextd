"""API tests for /v1/retrieve, /v1/traces and Prometheus /metrics."""

from __future__ import annotations

import uuid

import httpx
from httpx import ASGITransport
from sqlalchemy import delete

from contextd.config import Settings
from contextd.db import get_sessionmaker
from contextd.deps import hash_api_key
from contextd.main import create_app
from contextd.models import ApiKeyRow, TenantRow


async def _seed_two_tenants(salt: str) -> tuple[uuid.UUID, str, uuid.UUID, str]:
    tid_a = uuid.uuid4()
    tid_b = uuid.uuid4()
    key_a = f"ctx-ret-a-{tid_a.hex[:8]}"
    key_b = f"ctx-ret-b-{tid_b.hex[:8]}"
    async with get_sessionmaker()() as db:
        async with db.begin():
            db.add_all(
                [
                    TenantRow(id=tid_a, name=f"ret-a-{tid_a.hex[:8]}"),
                    TenantRow(id=tid_b, name=f"ret-b-{tid_b.hex[:8]}"),
                ]
            )
            await db.flush()
            db.add_all(
                [
                    ApiKeyRow(
                        id=uuid.uuid4(),
                        tenant_id=tid_a,
                        key_hash=hash_api_key(salt, key_a),
                        prefix=key_a[:12],
                    ),
                    ApiKeyRow(
                        id=uuid.uuid4(),
                        tenant_id=tid_b,
                        key_hash=hash_api_key(salt, key_b),
                        prefix=key_b[:12],
                    ),
                ]
            )
    return tid_a, key_a, tid_b, key_b


async def _cleanup_tenants(tids: list[uuid.UUID]) -> None:
    async with get_sessionmaker()() as db:
        async with db.begin():
            await db.execute(delete(TenantRow).where(TenantRow.id.in_(tids)))


async def test_retrieve_traces_and_metrics_end_to_end() -> None:
    settings = Settings(provider="fake")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        tid_a, key_a, tid_b, key_b = await _seed_two_tenants(settings.api_key_salt)
        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                h_a = {"Authorization": f"Bearer {key_a}"}
                h_b = {"Authorization": f"Bearer {key_b}"}

                r_in = await client.post(
                    "/v1/documents",
                    headers=h_a,
                    json={
                        "source_path": "pg.md",
                        "max_tokens": 32,
                        "overlap_tokens": 0,
                        "content": (
                            "# Setup\n\nPostgreSQL pgvector HNSW index.\n\n"
                            "# Tuning\n\nAdjust ef_search and budget tokens for precision.\n"
                        ),
                    },
                )
                assert r_in.status_code == 201

                r_ret = await client.post(
                    "/v1/retrieve",
                    headers=h_a,
                    json={
                        "query": "pgvector HNSW index",
                        "mode": "hybrid_rerank",
                        "top_k": 5,
                        "max_tokens": 20,
                    },
                )
                assert r_ret.status_code == 200
                body = r_ret.json()
                trace_id = body["trace_id"]
                assert body["packed_chunks"]
                assert body["dropped_chunks"]
                assert body["token_stats"]["packed_tokens_total"] <= 20

                # Trace list & detail
                r_list = await client.get("/v1/traces", headers=h_a)
                assert r_list.status_code == 200
                assert any(item["trace_id"] == trace_id for item in r_list.json()["items"])

                r_det = await client.get(f"/v1/traces/{trace_id}", headers=h_a)
                assert r_det.status_code == 200
                assert r_det.json()["trace_id"] == trace_id

                # Cross-tenant trace access -> 404
                assert (await client.get(f"/v1/traces/{trace_id}", headers=h_b)).status_code == 404

                # Prometheus metrics
                r_met = await client.get("/metrics")
                assert r_met.status_code == 200
                text = r_met.text
                assert "contextd_retrieve_requests_total" in text
                assert "contextd_stage_duration_seconds" in text
                assert "contextd_dropped_chunks_total" in text
                assert "contextd_context_compression_ratio" in text
        finally:
            await _cleanup_tenants([tid_a, tid_b])
