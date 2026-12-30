"""Add CANARY execution authorization columns to training_jobs.

Revision ID: 20261019_0024
Revises: 20261018_0023
Create Date: 2026-10-19

Adds the auditable, revocable, single-execution authorization state for CANARY
training jobs. A CANARY job is only approvable/queuable/claimable when it has a
non-revoked, non-consumed authorization within a bounded window. All columns are
nullable so existing REAL/MOCK jobs are unaffected.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261019_0024"
down_revision = "20261018_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("training_jobs", sa.Column("canary_execution_authorized_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("canary_execution_authorized_by", sa.String(128), nullable=True))
    op.add_column("training_jobs", sa.Column("canary_execution_revoked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("canary_execution_consumed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("canary_window_start", sa.DateTime(timezone=True), nullable=True))
    op.add_column("training_jobs", sa.Column("canary_window_end", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("training_jobs", "canary_window_end")
    op.drop_column("training_jobs", "canary_window_start")
    op.drop_column("training_jobs", "canary_execution_consumed_at")
    op.drop_column("training_jobs", "canary_execution_revoked_at")
    op.drop_column("training_jobs", "canary_execution_authorized_by")
    op.drop_column("training_jobs", "canary_execution_authorized_at")
