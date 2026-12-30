"""Add batch handoff support to inference jobs.

Revision ID: 20261016_0021
Revises: 20261015_0020
Create Date: 2026-10-16

Adds ``batch_id`` to ``inference_jobs`` so a preauthorized evaluation batch can be
claimed in a scoped manner (the worker may only claim jobs belonging to the batch
it has been authorized for) and so just-in-time activation can be made idempotent
(no duplicate valid jobs for the same batch).
"""

from alembic import op
import sqlalchemy as sa


revision = "20261016_0021"
down_revision = "20261015_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "inference_jobs",
        sa.Column("batch_id", sa.String(64), nullable=True),
    )
    op.create_index("ix_inference_jobs_batch_id", "inference_jobs", ["batch_id"])


def downgrade() -> None:
    op.drop_index("ix_inference_jobs_batch_id", table_name="inference_jobs")
    op.drop_column("inference_jobs", "batch_id")
