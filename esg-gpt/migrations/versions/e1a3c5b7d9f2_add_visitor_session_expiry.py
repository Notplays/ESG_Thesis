"""add visitors.session_expires_at

The visitor session expired only in the browser (the cookie's max-age); the
token itself stayed valid on the server. Security review, 2026-12-09.

Revision ID: e1a3c5b7d9f2
Revises: d8e2f4a6b1c3
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1a3c5b7d9f2"
down_revision: str | None = "d8e2f4a6b1c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "visitors", sa.Column("session_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    # Sessions already handed out keep the 30 days their cookie promised.
    op.execute("UPDATE visitors SET session_expires_at = now() + interval '30 days'")


def downgrade() -> None:
    op.drop_column("visitors", "session_expires_at")
