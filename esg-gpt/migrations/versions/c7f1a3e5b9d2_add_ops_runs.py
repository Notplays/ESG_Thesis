"""add ops_runs

Hand-written, as every migration here: autogenerate proposes dropping the
four checkpoint_* tables, which belong to LangGraph's AsyncPostgresSaver.

One row per run of a host job (backup, restore_test), written by the script
when it ends. Grafana alerts on the ABSENCE of a recent successful row, so a
script that dies half-way is caught as well as one that reports failure
(ADR 415).

Revision ID: c7f1a3e5b9d2
Revises: b4e8c2d6f0a1
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7f1a3e5b9d2"
down_revision: str | None = "b4e8c2d6f0a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ops_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("job", sa.String(32), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "finished_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_ops_runs_job_finished_at", "ops_runs", ["job", "finished_at"])


def downgrade() -> None:
    op.drop_index("ix_ops_runs_job_finished_at", table_name="ops_runs")
    op.drop_table("ops_runs")
