"""Async SQLAlchemy engine initialization and health probe."""

from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from .config import Settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def init_engine(settings: Settings) -> AsyncEngine:
    """Initialize and cache the async SQLAlchemy engine."""
    global _engine, _sessionmaker
    if _engine is None:
        _engine = create_async_engine(
            settings.database_url,
            echo=False,
            pool_pre_ping=True,
            pool_size=15,
            max_overflow=30,
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    """Return initialized async sessionmaker."""
    if _sessionmaker is None:
        raise RuntimeError("engine not initialized; call init_engine() first")
    return _sessionmaker


async def probe_db(budget: float = 2.0) -> tuple[bool, str]:
    """Probe database connectivity within the given time budget."""
    if _engine is None:
        return False, "engine_not_initialized"
    try:
        async with asyncio.timeout(budget):
            async with _engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return True, "ok"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


async def dispose_all() -> None:
    """Dispose cached async engine."""
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _sessionmaker = None
