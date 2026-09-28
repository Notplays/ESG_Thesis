"""add tools_invoked and answer_regime to question_trace

A evidência da H2 (que ferramentas o agente escolheu chamar) e o regime de
resposta da §5.2, ambos derivados no `report` e nunca declarados (ADR 157).

Escrita à mão, como as anteriores: o alembic propõe largar as quatro tabelas
checkpoint_* em cada corrida, porque pertencem ao AsyncPostgresSaver do
LangGraph, que as cria e migra sozinho.

Revision ID: e7c04a92f18b
Revises: b3d5f81ac207
Create Date: 2026-09-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7c04a92f18b"
down_revision: str | None = "b3d5f81ac207"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "question_trace",
        sa.Column("tools_invoked", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("question_trace", sa.Column("answer_regime", sa.String(length=32), nullable=True))
    op.create_index(
        "ix_question_trace_answer_regime", "question_trace", ["answer_regime"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_question_trace_answer_regime", table_name="question_trace")
    op.drop_column("question_trace", "answer_regime")
    op.drop_column("question_trace", "tools_invoked")
