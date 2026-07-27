"""add other_notes to indicator_catalog

Revision ID: c1a3f5e6b8d2
Revises: 5a34c81cbebf
Create Date: 2026-07-27 13:35:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'c1a3f5e6b8d2'
down_revision: Union[str, None] = '5a34c81cbebf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('indicator_catalog', sa.Column('other_notes', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('indicator_catalog', 'other_notes')
