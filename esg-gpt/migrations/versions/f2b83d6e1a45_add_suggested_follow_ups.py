"""add suggested_follow_ups to question_trace

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

Revision ID: f2b83d6e1a45
Revises: e4a91c5d7f28
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f2b83d6e1a45"
down_revision: str | None = "e4a91c5d7f28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("suggested_follow_ups", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("question_trace", "suggested_follow_ups")
