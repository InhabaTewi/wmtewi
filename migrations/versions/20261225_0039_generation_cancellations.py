"""Add durable generation-cancellation markers for precise cancellation.

Revision ID: 20261225_0039
Revises: 20261225_0038
"""

from alembic import op
import sqlalchemy as sa

revision = "20261225_0039"
down_revision = "20261225_0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_cancellations",
        sa.Column("generation_id", sa.Uuid(), primary_key=True),
        sa.Column("session_id", sa.String(128), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_generation_cancellations_session_id",
        "generation_cancellations",
        ["session_id"],
    )
    op.create_index(
        "ix_generation_cancellations_expires_at",
        "generation_cancellations",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_generation_cancellations_expires_at", table_name="generation_cancellations")
    op.drop_index("ix_generation_cancellations_session_id", table_name="generation_cancellations")
    op.drop_table("generation_cancellations")
