"""Persist external message IDs for R12 review sends."""

from alembic import op
import sqlalchemy as sa

revision = "20261222_0037"
down_revision = "20261221_0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "r12_review_outbox",
        sa.Column("external_message_id", sa.String(length=256), nullable=True),
    )
    op.create_index(
        "uq_r12_review_outbox_external_message",
        "r12_review_outbox",
        ["connection_identity", "external_message_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_r12_review_outbox_external_message",
        table_name="r12_review_outbox",
    )
    op.drop_column("r12_review_outbox", "external_message_id")
