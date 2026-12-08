"""FastAPI dependencies for database sessions and tenant API key auth."""

from __future__ import annotations

from collections.abc import AsyncIterator
from hashlib import sha256
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .db import get_sessionmaker
from .models import ApiKeyRow, TenantRow

_bearer = HTTPBearer(auto_error=False)


def hash_api_key(salt: str, key: str) -> str:
    """Compute SHA-256 hex digest of salted API key."""
    return sha256((salt + key).encode("utf-8")).hexdigest()


async def get_db() -> AsyncIterator[AsyncSession]:
    """Yield an async SQLAlchemy session."""
    async with get_sessionmaker()() as db:
        yield db


Db = Annotated[AsyncSession, Depends(get_db)]


async def get_tenant(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> TenantRow:
    """Authenticate tenant from Bearer API key using a short-lived session."""
    if credentials is not None:
        settings: Settings = request.app.state.settings
        digest = hash_api_key(settings.api_key_salt, credentials.credentials)
        async with get_sessionmaker()() as db:
            tenant = await db.scalar(
                select(TenantRow)
                .join(ApiKeyRow, ApiKeyRow.tenant_id == TenantRow.id)
                .where(ApiKeyRow.key_hash == digest, ApiKeyRow.revoked_at.is_(None))
            )
            if tenant is not None:
                db.expunge(tenant)
                request.state.tenant_id = str(tenant.id)
                return tenant
    raise HTTPException(
        status_code=401,
        detail="Invalid or missing API key",
        headers={"WWW-Authenticate": "Bearer"},
    )


CurrentTenant = Annotated[TenantRow, Depends(get_tenant)]
