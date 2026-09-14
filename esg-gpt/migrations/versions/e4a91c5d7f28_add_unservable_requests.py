"""add unservable_requests to question_trace

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

Revision ID: e4a91c5d7f28
Revises: d1f70b2ae914
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e4a91c5d7f28"
down_revision: str | None = "d1f70b2ae914"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("unservable_requests", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("question_trace", "unservable_requests")
