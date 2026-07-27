"""add rich metadata fields to indicator_catalog

Revision ID: 8b128cea54f6
Revises: ecaf1fa06820
Create Date: 2026-07-27 13:10:53.581722
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '8b128cea54f6'
down_revision: Union[str, None] = 'ecaf1fa06820'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ADR 27/30 (docs/decisions.md) — checkpoint_* tables NAO entram aqui:
    # sao geridas pelo proprio AsyncPostgresSaver.setup() do LangGraph
    # (src/tools/checkpointer.py), fora do Base.metadata desta app; o
    # autogenerate tentou apaga-las por nao as reconhecer, removido a mao.
    op.add_column('indicator_catalog', sa.Column('long_definition', sa.String(), nullable=True))
    op.add_column('indicator_catalog', sa.Column('periodicity', sa.String(length=32), nullable=True))
    op.add_column('indicator_catalog', sa.Column('aggregation_method', sa.String(length=64), nullable=True))
    op.add_column('indicator_catalog', sa.Column('development_relevance', sa.String(), nullable=True))
    op.add_column('indicator_catalog', sa.Column('limitations_and_exceptions', sa.String(), nullable=True))
    op.add_column('indicator_catalog', sa.Column('statistical_methodology', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('indicator_catalog', 'statistical_methodology')
    op.drop_column('indicator_catalog', 'limitations_and_exceptions')
    op.drop_column('indicator_catalog', 'development_relevance')
    op.drop_column('indicator_catalog', 'aggregation_method')
    op.drop_column('indicator_catalog', 'periodicity')
    op.drop_column('indicator_catalog', 'long_definition')
