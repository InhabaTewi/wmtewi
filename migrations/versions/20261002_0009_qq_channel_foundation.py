"""add QQ channel event deduplication

Revision ID: 20261002_0009
Revises: 20261002_0008
Create Date: 2026-10-02 00:00:00
"""

import sqlalchemy as sa
from alembic import op


revision = "20261002_0009"
down_revision = "20261002_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("raw_event_id", sa.String(length=256), nullable=False),
        sa.Column("channel_user_key", sa.String(length=256), nullable=False),
        sa.Column("channel_session_key", sa.String(length=256), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("chat_session_id", sa.String(length=256), nullable=False),
        sa.Column("message_id", sa.String(length=256)),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reply_content", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["chat_session_id"], ["sessions.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("channel", "raw_event_id", name="uq_channel_events_channel_raw_event_id"),
    )
    op.create_index("ix_channel_events_channel", "channel_events", ["channel"])
    op.create_index("ix_channel_events_channel_user_key", "channel_events", ["channel_user_key"])
    op.create_index("ix_channel_events_channel_session_key", "channel_events", ["channel_session_key"])
    op.create_index("ix_channel_events_user_id", "channel_events", ["user_id"])
    op.create_index("ix_channel_events_chat_session_id", "channel_events", ["chat_session_id"])
    op.create_index("ix_channel_events_message_id", "channel_events", ["message_id"])
    op.create_index("ix_channel_events_status", "channel_events", ["status"])


def downgrade() -> None:
    op.drop_index("ix_channel_events_status", table_name="channel_events")
    op.drop_index("ix_channel_events_message_id", table_name="channel_events")
    op.drop_index("ix_channel_events_chat_session_id", table_name="channel_events")
    op.drop_index("ix_channel_events_user_id", table_name="channel_events")
    op.drop_index("ix_channel_events_channel_session_key", table_name="channel_events")
    op.drop_index("ix_channel_events_channel_user_key", table_name="channel_events")
    op.drop_index("ix_channel_events_channel", table_name="channel_events")
    op.drop_table("channel_events")