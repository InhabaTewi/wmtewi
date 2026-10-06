"""add memory workspace edit audit

Revision ID: 20261003_0013
Revises: 20261003_0012
"""

import sqlalchemy as sa
from alembic import op

revision = "20261003_0013"
down_revision = "20261003_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("memory_workspace_revisions", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("view_type", sa.String(32), nullable=False), sa.Column("record_id", sa.String(256), nullable=False), sa.Column("revision_number", sa.Integer(), nullable=False), sa.Column("before_snapshot", sa.JSON(), nullable=False), sa.Column("after_snapshot", sa.JSON(), nullable=False), sa.Column("changed_fields", sa.JSON(), nullable=False), sa.Column("record_hash_before", sa.String(64), nullable=False), sa.Column("record_hash_after", sa.String(64), nullable=False), sa.Column("edited_by_user_id", sa.Uuid()), sa.Column("edited_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("reason", sa.String(512)), sa.Column("metadata", sa.JSON(), nullable=False), sa.ForeignKeyConstraint(["edited_by_user_id"], ["users.id"]), sa.UniqueConstraint("view_type", "record_id", "revision_number", name="uq_memory_workspace_revision"))
    op.create_index("ix_memory_workspace_revisions_view_type", "memory_workspace_revisions", ["view_type"])
    op.create_index("ix_memory_workspace_revisions_record_id", "memory_workspace_revisions", ["record_id"])
    op.create_table("memory_workspace_audit_events", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("action", sa.String(32), nullable=False), sa.Column("view_type", sa.String(32), nullable=False), sa.Column("record_id", sa.String(256)), sa.Column("actor_user_id", sa.Uuid()), sa.Column("scope", sa.String(256)), sa.Column("session_id", sa.String(256)), sa.Column("card_id", sa.String(128)), sa.Column("result", sa.String(32), nullable=False), sa.Column("reason", sa.String(512)), sa.Column("changed_fields", sa.JSON(), nullable=False), sa.Column("request_id", sa.String(128)), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]))
    op.create_index("ix_memory_workspace_audit_events_action", "memory_workspace_audit_events", ["action"])
    op.create_index("ix_memory_workspace_audit_events_view_type", "memory_workspace_audit_events", ["view_type"])
    op.create_index("ix_memory_workspace_audit_events_record_id", "memory_workspace_audit_events", ["record_id"])
    op.create_index("ix_memory_workspace_audit_events_result", "memory_workspace_audit_events", ["result"])


def downgrade() -> None:
    op.drop_table("memory_workspace_audit_events")
    op.drop_table("memory_workspace_revisions")