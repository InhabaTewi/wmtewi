"""Add isolated, revocable service credentials.

Revision ID: 20261220_0034
Revises: 20261220_0033
"""

from alembic import op
import sqlalchemy as sa

revision = "20261220_0034"
down_revision = "20261220_0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "r12c13_service_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("principal_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scope", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("scope = 'r12c13.synthetic'", name="ck_r12c13_service_scope"),
    )
    op.create_index("ix_r12c13_service_credentials_principal_id", "r12c13_service_credentials", ["principal_id"])


def downgrade() -> None:
    raise RuntimeError("Service credentials require an explicit retention and rollback procedure")
