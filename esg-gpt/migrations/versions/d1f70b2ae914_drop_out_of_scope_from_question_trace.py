"""drop out_of_scope from question_trace

Written by hand, as every migration in this project: autogenerate proposes
dropping the four checkpoint_* tables, which belong to LangGraph's
AsyncPostgresSaver and are created and migrated by it.

Revision ID: d1f70b2ae914
Revises: c8502eb3b4ae
Create Date: 2026-09-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d1f70b2ae914"
down_revision: str | None = "c8502eb3b4ae"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("question_trace", "out_of_scope")


def downgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("out_of_scope", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
