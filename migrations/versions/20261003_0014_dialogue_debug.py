"""add dialogue debug session audit

Revision ID: 20261003_0014
Revises: 20261003_0013
"""

import sqlalchemy as sa
from alembic import op

revision = "20261003_0014"
down_revision = "20261003_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dialogue_debug_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.String(256), nullable=False, unique=True),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(128), nullable=False),
        sa.Column("card_id", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"]),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"]),
    )
    op.create_index("ix_dialogue_debug_sessions_owner_user_id", "dialogue_debug_sessions", ["owner_user_id"])
    op.create_index("ix_dialogue_debug_sessions_scope", "dialogue_debug_sessions", ["scope"])
    op.create_index("ix_dialogue_debug_sessions_card_id", "dialogue_debug_sessions", ["card_id"])
    op.create_table(
        "dialogue_debug_audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("actor_user_id", sa.Uuid()),
        sa.Column("session_id", sa.String(256)),
        sa.Column("scope", sa.String(128)),
        sa.Column("card_id", sa.String(128)),
        sa.Column("result", sa.String(32), nullable=False),
        sa.Column("metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"]),
    )
    op.create_index("ix_dialogue_debug_audit_events_action", "dialogue_debug_audit_events", ["action"])
    op.create_index("ix_dialogue_debug_audit_events_actor_user_id", "dialogue_debug_audit_events", ["actor_user_id"])
    op.create_index("ix_dialogue_debug_audit_events_session_id", "dialogue_debug_audit_events", ["session_id"])
    op.create_index("ix_dialogue_debug_audit_events_result", "dialogue_debug_audit_events", ["result"])


def downgrade() -> None:
    op.drop_table("dialogue_debug_audit_events")
    op.drop_table("dialogue_debug_sessions")