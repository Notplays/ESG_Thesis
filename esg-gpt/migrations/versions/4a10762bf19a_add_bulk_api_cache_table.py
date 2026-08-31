"""add bulk_api_cache table

Revision ID: 4a10762bf19a
Revises: a91fd18ba880
Create Date: 2026-08-31 11:02:53.986370
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '4a10762bf19a'
down_revision: Union[str, None] = 'a91fd18ba880'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('bulk_api_cache',
    sa.Column('cache_key', sa.String(length=1024), nullable=False),
    sa.Column('indicator_code', sa.String(length=32), nullable=False),
    sa.Column('country_selector', sa.String(length=1024), nullable=False),
    sa.Column('response', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('cache_key')
    )
    op.create_index(op.f('ix_bulk_api_cache_country_selector'), 'bulk_api_cache', ['country_selector'], unique=False)
    op.create_index(op.f('ix_bulk_api_cache_indicator_code'), 'bulk_api_cache', ['indicator_code'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_bulk_api_cache_indicator_code'), table_name='bulk_api_cache')
    op.drop_index(op.f('ix_bulk_api_cache_country_selector'), table_name='bulk_api_cache')
    op.drop_table('bulk_api_cache')
