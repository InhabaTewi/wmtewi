"""Add isolated fixture control tables.

Revision ID: 20261212_0030
Revises: 20261212_0029
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212_0030"
down_revision = "20261212_0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "isolated_control_declarations",
        sa.Column("worker_id", sa.String(128), sa.ForeignKey("worker_nodes.worker_id"), primary_key=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("declared_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "isolated_control_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("worker_id", sa.String(128), sa.ForeignKey("worker_nodes.worker_id"), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("error_category", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("worker_id", "idempotency_key", name="uq_isolated_control_task_key"),
    )
    op.create_index("ix_isolated_control_tasks_worker_id", "isolated_control_tasks", ["worker_id"])
    op.create_table(
        "isolated_control_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("worker_id", sa.String(128), sa.ForeignKey("worker_nodes.worker_id"), nullable=False),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("isolated_control_tasks.id")),
        sa.Column("actor_kind", sa.String(16), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_isolated_control_events_worker_id", "isolated_control_events", ["worker_id"])


def downgrade() -> None:
    op.drop_table("isolated_control_events")
    op.drop_table("isolated_control_tasks")
    op.drop_table("isolated_control_declarations")
