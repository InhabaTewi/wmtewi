"""add real model evaluation platform tables

Revision ID: 20261014_0019
Revises: 20261008_0018
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261014_0019"
down_revision = "20261008_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eval_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("eval_name", sa.String(256), nullable=False),
        sa.Column("model_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("model_version_label", sa.String(256), nullable=True),
        sa.Column("dataset_id", sa.String(256), nullable=False),
        sa.Column("eval_type", sa.String(32), nullable=False),
        sa.Column("eval_mode", sa.String(32), nullable=False, server_default="raw_model"),
        sa.Column("status", sa.String(32), nullable=False, server_default="created"),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("pass_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fail_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("warnings", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("report_path", sa.String(512), nullable=True),
        sa.Column("comparison_group", sa.String(256), nullable=True),
        sa.Column("dispatch_meta", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"]),
    )
    op.create_index("ix_eval_runs_model_version_id", "eval_runs", ["model_version_id"])
    op.create_index("ix_eval_runs_dataset_id", "eval_runs", ["dataset_id"])
    op.create_index("ix_eval_runs_status", "eval_runs", ["status"])
    op.create_index("ix_eval_runs_comparison_group", "eval_runs", ["comparison_group"])

    op.create_table(
        "eval_case_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("eval_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("case_index", sa.Integer(), nullable=False),
        sa.Column("input", sa.Text(), nullable=False),
        sa.Column("expected", sa.Text(), nullable=True),
        sa.Column("rubric", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("actual_response", sa.Text(), nullable=True),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("token_usage", sa.JSON(), nullable=True),
        sa.Column("inference_provider", sa.String(64), nullable=True),
        sa.Column("fallback_used", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error_category", sa.String(64), nullable=True),
        sa.Column("evaluation_method", sa.String(32), nullable=True),
        sa.Column("inference_job_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("manual_score", sa.Float(), nullable=True),
        sa.Column("manual_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["eval_run_id"], ["eval_runs.id"]),
        sa.ForeignKeyConstraint(["inference_job_id"], ["inference_jobs.id"]),
    )
    op.create_index("ix_eval_case_results_eval_run_id", "eval_case_results", ["eval_run_id"])


def downgrade() -> None:
    op.drop_table("eval_case_results")
    op.drop_table("eval_runs")
