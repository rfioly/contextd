"""Configuration loaded from environment variables with CONTEXTD_ prefix."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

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
    cors_origins: tuple[str, ...] = Field(
        default=("http://127.0.0.1:5174", "http://localhost:5174"),
        description="Allowed CORS origins for the diagnostic web console",
    )

    # --- Providers & Retrieval (Stage 2) ---
    provider: Literal["fake", "bailian", "onnx_local"] = Field(default="fake")
    bailian_api_key: str = Field(default="")
    bailian_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        min_length=1,
    )
    bailian_embed_model: str = Field(default="text-embedding-v4", min_length=1)
    bailian_embed_dim: int = Field(default=1024, ge=64, le=4096)
    bailian_rerank_url: str = Field(
        default="https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
        min_length=1,
    )
    bailian_rerank_model: str = Field(default="qwen3-rerank", min_length=1)
    strict_free_tier: bool = Field(
        default=False,
        description="Reject Bailian models outside verified free-tier whitelist",
    )
    provider_request_budget: float = Field(default=30.0, gt=0)
    provider_max_retries: int = Field(default=2, ge=0, le=5)
    onnx_embed_model_dir: str = Field(default="")
    onnx_rerank_model_dir: str = Field(default="")
    rrf_k: int = Field(default=60, ge=1)

    @property
    def is_dev_salt(self) -> bool:
        """Return True if the default development salt has not been overridden."""
        return self.api_key_salt == "dev-only-salt-change-me"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton; tests may call cache_clear()."""
    return Settings()
