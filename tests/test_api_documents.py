"""API tests for /v1/documents authentication, pagination and cross-tenant 404."""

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
    key_a = f"ctx-test-a-{tid_a.hex[:8]}"
    key_b = f"ctx-test-b-{tid_b.hex[:8]}"
    async with get_sessionmaker()() as db:
        async with db.begin():
            db.add_all(
                [
                    TenantRow(id=tid_a, name=f"api-a-{tid_a.hex[:8]}"),
                    TenantRow(id=tid_b, name=f"api-b-{tid_b.hex[:8]}"),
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


async def test_documents_api_lifecycle_and_isolation() -> None:
    settings = Settings(provider="fake")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        tid_a, key_a, tid_b, key_b = await _seed_two_tenants(settings.api_key_salt)
        try:
            async with httpx.AsyncClient(
                transport=ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 401 without key
                r_unauth = await client.get("/v1/documents")
                assert r_unauth.status_code == 401

                h_a = {"Authorization": f"Bearer {key_a}"}
                h_b = {"Authorization": f"Bearer {key_b}"}

                # Ingest 2 docs for tenant A
                r1 = await client.post(
                    "/v1/documents",
                    headers=h_a,
                    json={
                        "source_path": "doc1.md",
                        "content": "# Doc 1\n\nAlpha content.",
                    },
                )
                assert r1.status_code == 201
                assert r1.json()["skipped"] is False
                doc1_id = r1.json()["doc_id"]

                # Idempotent re-ingest
                r1_dup = await client.post(
                    "/v1/documents",
                    headers=h_a,
                    json={
                        "source_path": "doc1.md",
                        "content": "# Doc 1\n\nAlpha content.",
                    },
                )
                assert r1_dup.status_code == 201
                assert r1_dup.json()["skipped"] is True

                r2 = await client.post(
                    "/v1/documents",
                    headers=h_a,
                    json={"source_path": "doc2.md", "content": "# Doc 2\n\nBeta content."},
                )
                assert r2.status_code == 201

                # Keyset pagination limit=1
                p1 = await client.get("/v1/documents?limit=1", headers=h_a)
                assert p1.status_code == 200
                assert len(p1.json()["items"]) == 1
                cursor = p1.json()["next_cursor"]
                assert cursor is not None

                p2 = await client.get(f"/v1/documents?limit=1&cursor={cursor}", headers=h_a)
                assert p2.status_code == 200
                assert len(p2.json()["items"]) == 1
                assert p2.json()["next_cursor"] is None

                # Malformed cursor -> 422
                bad_c = await client.get("/v1/documents?cursor=not-valid-base64", headers=h_a)
                assert bad_c.status_code == 422

                # Inspect chunks
                r_chunks = await client.get(f"/v1/documents/{doc1_id}/chunks", headers=h_a)
                assert r_chunks.status_code == 200
                assert len(r_chunks.json()["chunks"]) >= 1

                # Cross-tenant inspect and delete -> 404
                assert (
                    await client.get(f"/v1/documents/{doc1_id}/chunks", headers=h_b)
                ).status_code == 404
                assert (
                    await client.delete(f"/v1/documents/{doc1_id}", headers=h_b)
                ).status_code == 404

                # Owner delete -> 204
                assert (
                    await client.delete(f"/v1/documents/{doc1_id}", headers=h_a)
                ).status_code == 204
                assert (
                    await client.get(f"/v1/documents/{doc1_id}/chunks", headers=h_a)
                ).status_code == 404
        finally:
            await _cleanup_tenants([tid_a, tid_b])
