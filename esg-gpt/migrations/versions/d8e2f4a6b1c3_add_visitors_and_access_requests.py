"""add visitors and access_requests

Hand-written, as every migration here. Ártemis on the public site by request
(ADR 437): one visitor per approved email, with credit and spend in USD, and
the requests David approves by email. The `visitor` role joins the check on
`users`, so a visitor is a user like any other for the audit and the limits.

Revision ID: d8e2f4a6b1c3
Revises: c7f1a3e5b9d2
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "d8e2f4a6b1c3"
down_revision: str | None = "c7f1a3e5b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLES_OLD = "role IN ('user', 'jury', 'reviewer', 'experimenter')"
_ROLES_NEW = "role IN ('user', 'jury', 'reviewer', 'experimenter', 'visitor')"


def upgrade() -> None:
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint("ck_users_role", "users", _ROLES_NEW)
    op.create_table(
        "visitors",
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.user_id"), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("credit_usd", sa.Numeric(10, 6), nullable=False, server_default="0"),
        sa.Column("spent_usd", sa.Numeric(10, 6), nullable=False, server_default="0"),
        sa.Column("login_token_hash", sa.String(64), nullable=True, unique=True),
        sa.Column("login_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "access_requests",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("review_token_hash", sa.String(64), nullable=True, unique=True),
        sa.Column("review_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_hash", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_access_requests_email", "access_requests", ["email"])
    op.create_index("ix_access_requests_status", "access_requests", ["status"])


def downgrade() -> None:
    op.drop_index("ix_access_requests_status", table_name="access_requests")
    op.drop_index("ix_access_requests_email", table_name="access_requests")
    op.drop_table("access_requests")
    op.drop_table("visitors")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.create_check_constraint("ck_users_role", "users", _ROLES_OLD)
