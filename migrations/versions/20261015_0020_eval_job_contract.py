"""Complete real evaluation job contract.

Revision ID: 20261015_0020
Revises: 20261014_0019
Create Date: 2026-10-15

Adds explicit job-type/retry fields to ``inference_jobs`` so evaluation jobs can
be distinguished and their retry budget tracked, and adds ``result_metadata`` to
``eval_case_results`` to truthfully record model identity (requested/actual model,
actual provider, worker id, inference parameters) alongside each scored case.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261015_0020"
down_revision = "20261014_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "inference_jobs",
        sa.Column("job_type", sa.String(32), nullable=False, server_default="local_inference"),
    )
    op.add_column(
        "inference_jobs",
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "inference_jobs",
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_inference_jobs_job_type", "inference_jobs", ["job_type"])
    op.add_column("eval_case_results", sa.Column("result_metadata", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("eval_case_results", "result_metadata")
    op.drop_index("ix_inference_jobs_job_type", table_name="inference_jobs")
    op.drop_column("inference_jobs", "retry_count")
    op.drop_column("inference_jobs", "max_retries")
    op.drop_column("inference_jobs", "job_type")
