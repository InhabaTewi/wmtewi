"""Associate isolated service requests with one durable trace and job.

Revision ID: 20261220_0035
Revises: 20261220_0034
"""

from alembic import op
import sqlalchemy as sa

revision = "20261220_0035"
down_revision = "20261220_0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "r12c13_request_executions",
        sa.Column("request_id", sa.Uuid(), sa.ForeignKey("external_chat_reservations.request_id"), primary_key=True),
        sa.Column("trace_id", sa.Uuid(), sa.ForeignKey("interaction_traces.id"), nullable=False, unique=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("inference_jobs.id"), nullable=False, unique=True),
    )


def downgrade() -> None:
    raise RuntimeError("Request executions require an explicit retention and rollback procedure")
