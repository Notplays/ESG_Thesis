"""add created_at to indicator_catalog

Revision ID: f93f89c88d8c
Revises: c1a3f5e6b8d2
Create Date: 2026-08-04 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'f93f89c88d8c'
down_revision: Union[str, None] = 'c1a3f5e6b8d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'indicator_catalog',
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column('indicator_catalog', 'created_at')
