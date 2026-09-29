"""add role to indicator_catalog

Separa os indicadores ESG curados dos DENOMINADORES de apoio (ADR 177). Sem
isto o job mensal apaga os denominadores: `ingest_indicator_catalog` trata
`scripts/esg_indicators.json` como o catálogo desejado completo e elimina
qualquer linha ausente dele.

Escrita à mão, como as anteriores: o alembic propõe largar as quatro tabelas
checkpoint_* em cada corrida, porque pertencem ao AsyncPostgresSaver do
LangGraph, que as cria e migra sozinho.

Revision ID: c9e1a4b70d32
Revises: e7c04a92f18b
Create Date: 2026-09-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9e1a4b70d32"
down_revision: str | None = "e7c04a92f18b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default garante que as 80 linhas existentes ficam `esg` sem um
    # UPDATE à parte — e que uma inserção que esqueça a coluna não cria uma
    # linha de papel indefinido.
    op.add_column(
        "indicator_catalog",
        sa.Column("role", sa.String(length=16), nullable=False, server_default="esg"),
    )
    op.create_index("ix_indicator_catalog_role", "indicator_catalog", ["role"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_indicator_catalog_role", table_name="indicator_catalog")
    op.drop_column("indicator_catalog", "role")
