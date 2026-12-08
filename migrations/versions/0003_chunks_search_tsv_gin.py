"""Add tsvector search_tsv column and GIN index on chunks."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chunks", sa.Column("search_tsv", postgresql.TSVECTOR(), nullable=True))
    op.execute(
        "UPDATE chunks SET search_tsv = to_tsvector('simple', search_tokens) "
        "WHERE search_tsv IS NULL"
    )
    op.create_index(
        "ix_chunks_search_tsv_gin",
        "chunks",
        ["search_tsv"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_chunks_search_tsv_gin", table_name="chunks")
    op.drop_column("chunks", "search_tsv")
