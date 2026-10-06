"""add production password credentials

Revision ID: 20261004_0015
Revises: 20261004_0014
"""

import sqlalchemy as sa
from alembic import op

revision = "20261004_0015"
down_revision = "20261004_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_password_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("password_algorithm", sa.String(length=64), nullable=False),
        sa.Column("password_updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("disabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("failed_attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.UniqueConstraint("user_id", name="uq_user_password_credentials_user_id"),
    )
    op.create_index("ix_user_password_credentials_user_id", "user_password_credentials", ["user_id"])
    op.create_index("ix_user_password_credentials_disabled", "user_password_credentials", ["disabled"])


def downgrade() -> None:
    op.drop_index("ix_user_password_credentials_disabled", table_name="user_password_credentials")
    op.drop_index("ix_user_password_credentials_user_id", table_name="user_password_credentials")
    op.drop_table("user_password_credentials")