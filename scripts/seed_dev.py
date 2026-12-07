"""Idempotently seed a development tenant and Bearer API key."""

from __future__ import annotations

import argparse
import asyncio
import secrets
import uuid

from sqlalchemy import select

from contextd.config import get_settings
from contextd.db import dispose_all, get_sessionmaker, init_engine
from contextd.deps import hash_api_key
from contextd.models import ApiKeyRow, TenantRow


async def seed_tenant(name: str, api_key: str | None = None) -> tuple[uuid.UUID, str]:
    settings = get_settings()
    init_engine(settings)
    raw_key = api_key or f"ctx-dev-{secrets.token_hex(12)}"
    digest = hash_api_key(settings.api_key_salt, raw_key)
    try:
        async with get_sessionmaker()() as db:
            async with db.begin():
                tenant = await db.scalar(select(TenantRow).where(TenantRow.name == name))
                if tenant is None:
                    tenant = TenantRow(id=uuid.uuid4(), name=name)
                    db.add(tenant)
                    await db.flush()
                existing_key = await db.scalar(
                    select(ApiKeyRow).where(ApiKeyRow.key_hash == digest)
                )
                if existing_key is None:
                    db.add(
                        ApiKeyRow(
                            id=uuid.uuid4(),
                            tenant_id=tenant.id,
                            key_hash=digest,
                            prefix=raw_key[:12],
                        )
                    )
        return tenant.id, raw_key
    finally:
        await dispose_all()


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed development tenant and API key")
    parser.add_argument("--name", default="dev")
    parser.add_argument("--api-key", default="")
    args = parser.parse_args()
    tenant_id, raw_key = asyncio.run(seed_tenant(args.name, args.api_key or None))
    print(f"tenant={tenant_id} api_key={raw_key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
