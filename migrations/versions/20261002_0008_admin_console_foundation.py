"""add user admin flag for admin console

Revision ID: 20261002_0008
Revises: 20261002_0007
Create Date: 2026-10-02 00:00:00
"""

import sqlalchemy as sa
from alembic import op


revision = "20261002_0008"
down_revision = "20261002_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_users_is_admin", "users", ["is_admin"])


def downgrade() -> None:
    op.drop_index("ix_users_is_admin", table_name="users")
    op.drop_column("users", "is_admin")