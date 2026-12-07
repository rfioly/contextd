"""Tests for /healthz and /readyz endpoints."""

from __future__ import annotations

import httpx
import pytest
from httpx import ASGITransport

from contextd.api import ops
from contextd.config import Settings
from contextd.main import create_app


async def test_healthz_returns_ok_and_trace_id() -> None:
    app = create_app(Settings(database_url="sqlite+aiosqlite:///:memory:"))
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert len(resp.headers["X-Trace-Id"]) == 32


async def test_readyz_ok_and_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(Settings(database_url="sqlite+aiosqlite:///:memory:"))

    async def fake_ok(budget: float = 2.0) -> tuple[bool, str]:
        return True, "ok"

    monkeypatch.setattr(ops, "probe_db", fake_ok)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        resp_ok = await client.get("/readyz")
    assert resp_ok.status_code == 200
    assert resp_ok.json()["status"] == "ok"

    async def fake_fail(budget: float = 2.0) -> tuple[bool, str]:
        return False, "connection refused"

    monkeypatch.setattr(ops, "probe_db", fake_fail)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        resp_fail = await client.get("/readyz")
    assert resp_fail.status_code == 503
    assert resp_fail.json()["status"] == "degraded"
