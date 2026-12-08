"""add latency_s to question_trace

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

Seconds from the start of the HTTP request that produced the answer to the
report node (ADR 414). Nullable: rows written before this column have none.

Revision ID: b4e8c2d6f0a1
Revises: a7d3e9f1c2b4
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b4e8c2d6f0a1"
down_revision: str | None = "a7d3e9f1c2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("question_trace", sa.Column("latency_s", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("question_trace", "latency_s")
