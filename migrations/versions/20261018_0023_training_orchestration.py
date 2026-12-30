"""Add real QLoRA training orchestration columns and artifact/metrics tables.

Revision ID: 20261018_0023
Revises: 20261016_0022
Create Date: 2026-10-18

Extends ``training_jobs`` with persisted orchestration state (training mode,
worker binding, claim lease, cancellation, timestamps) and adds the
``training_metrics`` and ``adapter_artifacts`` tables for persistent,
source-annotated metrics and controlled adapter registration.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261018_0023"
down_revision = "20261016_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("training_jobs", sa.Column("training_mode", sa.String(16), nullable=True))
    op.add_column("training_jobs", sa.Column("target_worker_id", sa.String(128), nullable=True))
    op.add_column("training_jobs", sa.Column("claimed_by_worker_id", sa.String(128), nullable=True))
    op.add_column("training_jobs", sa.Column("claim_token", sa.String(256), nullable=True))
    op.add_column("training_jobs", sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("error_category", sa.String(64), nullable=True))
    op.create_index("ix_training_jobs_training_mode", "training_jobs", ["training_mode"])
    op.create_index("ix_training_jobs_target_worker_id", "training_jobs", ["target_worker_id"])
    op.create_index("ix_training_jobs_claimed_by_worker_id", "training_jobs", ["claimed_by_worker_id"])
    op.create_index("ix_training_jobs_queued_at", "training_jobs", ["queued_at"])
    op.create_index("ix_training_jobs_lease_expires_at", "training_jobs", ["lease_expires_at"])

    op.create_table(
        "training_metrics",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("training_job_id", sa.Uuid(), sa.ForeignKey("training_jobs.id"), index=True),
        sa.Column("source_worker_id", sa.String(128), index=True),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_steps", sa.Integer(), nullable=True),
        sa.Column("training_loss", sa.Float(), nullable=True),
        sa.Column("validation_loss", sa.Float(), nullable=True),
        sa.Column("learning_rate", sa.Float(), nullable=True),
        sa.Column("gradient_norm", sa.Float(), nullable=True),
        sa.Column("elapsed_seconds", sa.Float(), nullable=True),
        sa.Column("estimated_remaining_seconds", sa.Float(), nullable=True),
        sa.Column("gpu_peak_memory_mb", sa.Float(), nullable=True),
        sa.Column("checkpoint_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("current_status", sa.String(32), nullable=True),
        sa.Column("error_category", sa.String(64), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now(), index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "adapter_artifacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("artifact_id", sa.String(256), nullable=False, index=True, unique=True),
        sa.Column("training_job_id", sa.Uuid(), sa.ForeignKey("training_jobs.id"), index=True),
        sa.Column("model_version_id", sa.Uuid(), sa.ForeignKey("model_versions.id"), index=True),
        sa.Column("base_model_id", sa.String(256), nullable=False, index=True),
        sa.Column("base_model_revision", sa.String(256), nullable=True),
        sa.Column("adapter_type", sa.String(32), nullable=False, server_default="lora"),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, index=True),
        sa.Column("dataset_version", sa.String(128), nullable=True),
        sa.Column("training_config", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("training_metrics", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("storage_location", sa.String(1024), nullable=True),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="unverified", index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("adapter_artifacts")
    op.drop_table("training_metrics")
    op.drop_index("ix_training_jobs_lease_expires_at", table_name="training_jobs")
    op.drop_index("ix_training_jobs_queued_at", table_name="training_jobs")
    op.drop_index("ix_training_jobs_claimed_by_worker_id", table_name="training_jobs")
    op.drop_index("ix_training_jobs_target_worker_id", table_name="training_jobs")
    op.drop_index("ix_training_jobs_training_mode", table_name="training_jobs")
    op.drop_column("training_jobs", "error_category")
    op.drop_column("training_jobs", "cancel_requested_at")
    op.drop_column("training_jobs", "heartbeat_at")
    op.drop_column("training_jobs", "lease_expires_at")
    op.drop_column("training_jobs", "failed_at")
    op.drop_column("training_jobs", "completed_at")
    op.drop_column("training_jobs", "started_at")
    op.drop_column("training_jobs", "claimed_at")
    op.drop_column("training_jobs", "queued_at")
    op.drop_column("training_jobs", "claim_token")
    op.drop_column("training_jobs", "claimed_by_worker_id")
    op.drop_column("training_jobs", "target_worker_id")
    op.drop_column("training_jobs", "training_mode")
