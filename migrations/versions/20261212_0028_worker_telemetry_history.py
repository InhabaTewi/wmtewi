"""Add opt-in Worker telemetry samples.

Revision ID: 20261212_0028
Revises: 20261211_0027
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212_0028"
down_revision = "20261211_0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "worker_telemetry_samples",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("worker_id", sa.String(128), sa.ForeignKey("worker_nodes.worker_id"), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("gpu_utilization_percent", sa.Float(), nullable=True),
        sa.Column("gpu_temperature_c", sa.Float(), nullable=True),
        sa.Column("vram_used_mb", sa.Integer(), nullable=True),
        sa.Column("vram_total_mb", sa.Integer(), nullable=True),
        sa.Column("current_task_id", sa.String(128), nullable=True),
    )
    op.create_index("ix_worker_telemetry_samples_worker_time", "worker_telemetry_samples", ["worker_id", "observed_at"])
    op.create_index("ix_worker_telemetry_samples_observed_at", "worker_telemetry_samples", ["observed_at"])


def downgrade() -> None:
    op.drop_index("ix_worker_telemetry_samples_observed_at", table_name="worker_telemetry_samples")
    op.drop_index("ix_worker_telemetry_samples_worker_time", table_name="worker_telemetry_samples")
    op.drop_table("worker_telemetry_samples")
