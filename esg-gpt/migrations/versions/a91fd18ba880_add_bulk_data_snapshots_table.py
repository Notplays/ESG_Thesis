"""add bulk_data_snapshots table

Revision ID: a91fd18ba880
Revises: f93f89c88d8c
Create Date: 2026-08-31 10:26:36.780516
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a91fd18ba880'
down_revision: Union[str, None] = 'f93f89c88d8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Note: autogenerate also proposed dropping the checkpoint* tables —
    # those belong to LangGraph's Postgres checkpointer, created and
    # managed by langgraph itself outside Alembic/SQLAlchemy models, not
    # actually orphaned. Removed from this migration on purpose.
    op.create_table('bulk_data_snapshots',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('indicator_code', sa.String(length=32), nullable=False),
    sa.Column('year', sa.Integer(), nullable=False),
    sa.Column('values', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('coverage_ratio', sa.Float(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_bulk_data_snapshots_created_at'), 'bulk_data_snapshots', ['created_at'], unique=False)
    op.create_index(op.f('ix_bulk_data_snapshots_indicator_code'), 'bulk_data_snapshots', ['indicator_code'], unique=False)
    op.create_index(op.f('ix_bulk_data_snapshots_year'), 'bulk_data_snapshots', ['year'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_bulk_data_snapshots_year'), table_name='bulk_data_snapshots')
    op.drop_index(op.f('ix_bulk_data_snapshots_indicator_code'), table_name='bulk_data_snapshots')
    op.drop_index(op.f('ix_bulk_data_snapshots_created_at'), table_name='bulk_data_snapshots')
    op.drop_table('bulk_data_snapshots')
