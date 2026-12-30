"""Reserve external chat identities before dispatch.

Revision ID: 20261220_0033
Revises: 20261217_0032
"""

from alembic import op
import sqlalchemy as sa

revision = "20261220_0033"
down_revision = "20261217_0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "external_chat_reservations",
        sa.Column("request_id", sa.Uuid(), primary_key=True),
        sa.Column("trace_id", sa.Uuid(), nullable=False),
        sa.Column("principal_kind", sa.String(16), nullable=False),
        sa.Column("principal_id", sa.String(128), nullable=False),
        sa.Column("key_digest", sa.String(64), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("principal_kind", "principal_id", "key_digest", name="uq_external_chat_principal_key"),
        sa.UniqueConstraint("trace_id", name="uq_external_chat_reservation_trace"),
        sa.CheckConstraint("principal_kind IN ('user', 'service')", name="ck_external_chat_principal_kind"),
    )


def downgrade() -> None:
    raise RuntimeError("External chat reservations require an explicit retention and rollback procedure")
