"""Add declared capability snapshots to opt-in Worker samples.

Revision ID: 20261212_0029
Revises: 20261212_0028
"""

from alembic import op
import sqlalchemy as sa

revision = "20261212_0029"
down_revision = "20261212_0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("worker_telemetry_samples", sa.Column("capabilities", sa.JSON(), nullable=True))
    op.add_column("worker_telemetry_samples", sa.Column("capability_statuses", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("worker_telemetry_samples", "capability_statuses")
    op.drop_column("worker_telemetry_samples", "capabilities")
