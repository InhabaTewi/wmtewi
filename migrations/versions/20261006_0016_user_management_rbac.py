"""add user roles and user-management audit log

Revision ID: 20261006_0016
Revises: 20261004_0015
"""

import sqlalchemy as sa
from alembic import op

revision = "20261006_0016"
down_revision = "20261004_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.String(length=32), nullable=False, server_default="viewer"))
    op.execute("UPDATE users SET role = 'admin' WHERE is_admin = true")
    op.create_index("ix_users_role", "users", ["role"])
    op.create_table(
        "user_management_audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("target_user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["target_user_id"], ["users.id"]),
    )
    op.create_index("ix_user_management_audit_events_actor_user_id", "user_management_audit_events", ["actor_user_id"])
    op.create_index("ix_user_management_audit_events_target_user_id", "user_management_audit_events", ["target_user_id"])
    op.create_index("ix_user_management_audit_events_action", "user_management_audit_events", ["action"])


def downgrade() -> None:
    op.drop_index("ix_user_management_audit_events_action", table_name="user_management_audit_events")
    op.drop_index("ix_user_management_audit_events_target_user_id", table_name="user_management_audit_events")
    op.drop_index("ix_user_management_audit_events_actor_user_id", table_name="user_management_audit_events")
    op.drop_table("user_management_audit_events")
    op.drop_index("ix_users_role", table_name="users")
    op.drop_column("users", "role")