"""add QQ outbound delivery state

Revision ID: 20261002_0010
Revises: 20261002_0009
Create Date: 2026-10-02 00:00:00
"""

import sqlalchemy as sa
from alembic import op


revision = "20261002_0010"
down_revision = "20261002_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("channel_events", sa.Column("outbound_status", sa.String(length=32)))
    op.add_column("channel_events", sa.Column("outbound_sent_at", sa.DateTime(timezone=True)))
    op.add_column("channel_events", sa.Column("outbound_error_code", sa.String(length=64)))
    op.create_index("ix_channel_events_outbound_status", "channel_events", ["outbound_status"])


def downgrade() -> None:
    op.drop_index("ix_channel_events_outbound_status", table_name="channel_events")
    op.drop_column("channel_events", "outbound_error_code")
    op.drop_column("channel_events", "outbound_sent_at")
    op.drop_column("channel_events", "outbound_status")