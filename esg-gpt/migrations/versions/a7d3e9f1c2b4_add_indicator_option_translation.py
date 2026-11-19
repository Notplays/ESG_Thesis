"""add indicator_option_translation

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

The translation of a clarification option is display-only and depends only on
the catalog's English text and the translation prompt — so it is kept
permanently, keyed by both (ADR 328).

Revision ID: a7d3e9f1c2b4
Revises: c9e1a4b70d32
Create Date: 2026-11-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e9f1c2b4"
down_revision: str | None = "c9e1a4b70d32"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "indicator_option_translation",
        sa.Column("indicator_code", sa.String(32), primary_key=True),
        sa.Column("locale", sa.String(16), primary_key=True),
        sa.Column("prompt_version", sa.String(64), primary_key=True),
        sa.Column("source_hash", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("indicator_option_translation")
