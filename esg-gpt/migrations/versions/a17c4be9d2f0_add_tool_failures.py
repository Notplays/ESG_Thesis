"""add tool_failures to question_trace

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

Revision ID: a17c4be9d2f0
Revises: f2b83d6e1a45
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a17c4be9d2f0"
down_revision: str | None = "f2b83d6e1a45"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("tool_failures", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("question_trace", "tool_failures")
