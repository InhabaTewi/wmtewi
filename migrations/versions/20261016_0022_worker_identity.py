"""Add per-worker identity token to worker nodes.

Revision ID: 20261016_0022
Revises: 20261016_0021
Create Date: 2026-10-16

Adds ``worker_token_hash`` so a worker can authenticate with a per-worker bearer
token (SHA-256 hash of the token) instead of the shared service token. This lets
the cloud prove the identity of the caller for batch-scoped claims, rather than
trusting a client-supplied ``worker_id``.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261016_0022"
down_revision = "20261016_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "worker_nodes",
        sa.Column("worker_token_hash", sa.String(64), nullable=True),
    )
    op.create_index("ix_worker_nodes_worker_token_hash", "worker_nodes", ["worker_token_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_worker_nodes_worker_token_hash", table_name="worker_nodes")
    op.drop_column("worker_nodes", "worker_token_hash")
