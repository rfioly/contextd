"""Tests for FastAPI CORS middleware ordering and origin enforcement."""

from __future__ import annotations

import httpx

from contextd.config import Settings
from contextd.main import create_app


async def test_cors_preflight_allows_console_origin_and_blocks_unknown() -> None:
    app = create_app(Settings(provider="fake"))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        ok_preflight = await client.options(
            "/v1/retrieve",
            headers={
                "Origin": "http://127.0.0.1:5174",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
        assert ok_preflight.status_code == 200
        assert ok_preflight.headers.get("access-control-allow-origin") == "http://127.0.0.1:5174"

        ok_get = await client.get("/healthz", headers={"Origin": "http://localhost:5174"})
        assert ok_get.status_code == 200
        assert ok_get.headers.get("access-control-allow-origin") == "http://localhost:5174"

        denied = await client.options(
            "/v1/retrieve",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in denied.headers
