"""Add operations alerts and their lifecycle history.

Revision ID: 20261211_0026
Revises: 20261207_0025
"""

from alembic import op
import sqlalchemy as sa

revision = "20261211_0026"
down_revision = "20261207_0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "operations_alerts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("alert_key", sa.String(128), nullable=False, unique=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_operations_alerts_state", "operations_alerts", ["state"])
    op.create_table(
        "operations_alert_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("alert_id", sa.Uuid(), sa.ForeignKey("operations_alerts.id"), nullable=False),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("category", sa.String(64), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_operations_alert_events_alert_id", "operations_alert_events", ["alert_id"])
    op.create_index("ix_operations_alert_events_created_at", "operations_alert_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_operations_alert_events_created_at", table_name="operations_alert_events")
    op.drop_index("ix_operations_alert_events_alert_id", table_name="operations_alert_events")
    op.drop_table("operations_alert_events")
    op.drop_index("ix_operations_alerts_state", table_name="operations_alerts")
    op.drop_table("operations_alerts")
