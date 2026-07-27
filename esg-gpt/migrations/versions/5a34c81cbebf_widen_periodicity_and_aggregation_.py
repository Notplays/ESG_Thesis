"""widen periodicity and aggregation_method to unbounded text

Revision ID: 5a34c81cbebf
Revises: 8b128cea54f6
Create Date: 2026-07-27 13:22:14.553994
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '5a34c81cbebf'
down_revision: Union[str, None] = '8b128cea54f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ADR 27/30 (docs/decisions.md) — achado ao re-ingerir o catálogo
    # real: aggregation_method para os indicadores WGI (source=3) é uma
    # frase inteira, não a palavra curta assumida ao desenhar o schema em
    # 8b128cea54f6 (String(64)) — StringDataRightTruncation ao vivo em
    # GOV_WGI_CC.EST. periodicity alargado pela mesma cautela, sem
    # evidência exaustiva de que seja sempre curto. compare_type não está
    # configurado em migrations/env.py, por isso --autogenerate não
    # apanhou esta mudança de tamanho — escrito à mão.
    op.alter_column('indicator_catalog', 'periodicity', type_=sa.String(), existing_type=sa.String(length=32))
    op.alter_column('indicator_catalog', 'aggregation_method', type_=sa.String(), existing_type=sa.String(length=64))


def downgrade() -> None:
    op.alter_column('indicator_catalog', 'aggregation_method', type_=sa.String(length=64), existing_type=sa.String())
    op.alter_column('indicator_catalog', 'periodicity', type_=sa.String(length=32), existing_type=sa.String())
