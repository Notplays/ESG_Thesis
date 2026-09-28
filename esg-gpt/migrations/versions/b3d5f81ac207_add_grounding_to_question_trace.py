"""add grounding to question_trace

A fundamentação da prosa contra os excertos recuperados (§5.2, Fase 4.5).
Coluna própria e não um campo dentro de `verification`: um é determinístico
sobre números, o outro contínuo sobre texto, e a §7.2 reporta-os em métricas
diferentes — juntá-los faria uma query da groundedness ter de desempacotar
duas naturezas do mesmo blob (ADR 156).

Escrita à mão, como as anteriores: o alembic propõe largar as quatro tabelas
checkpoint_* em cada corrida, porque pertencem ao AsyncPostgresSaver do
LangGraph, que as cria e migra sozinho.

Revision ID: b3d5f81ac207
Revises: a17c4be9d2f0
Create Date: 2026-09-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3d5f81ac207"
down_revision: str | None = "a17c4be9d2f0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("grounding", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("question_trace", "grounding")
