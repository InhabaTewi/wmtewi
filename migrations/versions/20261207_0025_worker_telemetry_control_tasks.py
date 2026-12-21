"""Add Worker telemetry and bounded control task queue.

Revision ID: 20261207_0025
Revises: 20261019_0024
Create Date: 2026-12-07
"""

from alembic import op
import sqlalchemy as sa


revision = "20261207_0025"
down_revision = "20261019_0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("worker_nodes", sa.Column("gpu_utilization_percent", sa.Float(), nullable=True))
    op.add_column("worker_nodes", sa.Column("gpu_temperature_c", sa.Float(), nullable=True))
    op.add_column("worker_nodes", sa.Column("capability_statuses", sa.JSON(), nullable=True))
    op.add_column("worker_nodes", sa.Column("current_task_id", sa.String(length=128), nullable=True))
    op.add_column("worker_nodes", sa.Column("service_version", sa.String(length=64), nullable=True))
    op.add_column("worker_nodes", sa.Column("last_error_category", sa.String(length=64), nullable=True))
    op.create_table(
        "worker_control_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("capability", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["worker_id"], ["worker_nodes.worker_id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("worker_id", "idempotency_key", name="uq_worker_control_task_idempotency"),
    )
    op.create_index(op.f("ix_worker_control_tasks_worker_id"), "worker_control_tasks", ["worker_id"])
    op.create_index(op.f("ix_worker_control_tasks_status"), "worker_control_tasks", ["status"])
    op.create_index(op.f("ix_worker_control_tasks_expires_at"), "worker_control_tasks", ["expires_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_worker_control_tasks_expires_at"), table_name="worker_control_tasks")
    op.drop_index(op.f("ix_worker_control_tasks_status"), table_name="worker_control_tasks")
    op.drop_index(op.f("ix_worker_control_tasks_worker_id"), table_name="worker_control_tasks")
    op.drop_table("worker_control_tasks")
    op.drop_column("worker_nodes", "last_error_category")
    op.drop_column("worker_nodes", "service_version")
    op.drop_column("worker_nodes", "current_task_id")
    op.drop_column("worker_nodes", "capability_statuses")
    op.drop_column("worker_nodes", "gpu_temperature_c")
    op.drop_column("worker_nodes", "gpu_utilization_percent")
