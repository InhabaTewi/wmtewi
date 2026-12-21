"""add admin operations audit log

Revision ID: 20261007_0017
Revises: 20261006_0016
Create Date: 2026-10-07
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261007_0017"
down_revision = "20261006_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_operation_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action", sa.String(length=96), nullable=False),
        sa.Column("target", sa.String(length=96), nullable=False),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column("request_id", sa.String(length=128), nullable=True),
        sa.Column("confirmation_matched", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("redacted_summary", sa.String(length=512), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_admin_operation_audit_events_actor_user_id", "admin_operation_audit_events", ["actor_user_id"])
    op.create_index("ix_admin_operation_audit_events_action", "admin_operation_audit_events", ["action"])
    op.create_index("ix_admin_operation_audit_events_target", "admin_operation_audit_events", ["target"])
    op.create_index("ix_admin_operation_audit_events_request_id", "admin_operation_audit_events", ["request_id"])
    op.create_index("ix_admin_operation_audit_events_created_at", "admin_operation_audit_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("admin_operation_audit_events")