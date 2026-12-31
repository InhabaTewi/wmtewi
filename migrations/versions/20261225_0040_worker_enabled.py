"""Add admin-controlled enabled toggle to worker nodes.

Revision ID: 20261225_0040
Revises: 20261225_0039
"""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0040"
down_revision = "20261225_0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "worker_nodes",
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )


def downgrade() -> None:
    op.drop_column("worker_nodes", "enabled")
