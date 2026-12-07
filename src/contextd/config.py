"""Configuration loaded from environment variables with CONTEXTD_ prefix."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Frozen runtime settings for contextd."""

    model_config = SettingsConfigDict(
        env_prefix="CONTEXTD_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    database_url: str = Field(
        default="postgresql+asyncpg://contextd:contextd@127.0.0.1:5433/contextd",
        description="SQLAlchemy async DSN",
    )
    log_level: str = Field(default="INFO")
    api_key_salt: str = Field(default="dev-only-salt-change-me")
    api_host: str = Field(default="127.0.0.1")
    api_port: int = Field(default=8010, ge=1, le=65535)
    readyz_budget: float = Field(default=2.0, gt=0)

    @property
    def is_dev_salt(self) -> bool:
        """Return True if the default development salt has not been overridden."""
        return self.api_key_salt == "dev-only-salt-change-me"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton; tests may call cache_clear()."""
    return Settings()
