"""Persist leased, owner-scoped memory and indexing work."""

import sqlalchemy as sa
from alembic import op

revision = "20270102_0042"
down_revision = "20270101_0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "personal_work",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("dedup_key", sa.String(64), unique=True, nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.Uuid()),
        sa.Column("error", sa.String(64)),
        sa.Column("result_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_personal_work_dispatch", "personal_work", ["state", "available_at"])
    op.create_index("ix_personal_work_owner", "personal_work", ["owner_id", "created_at"])
    op.create_table(
        "personal_session_summaries",
        sa.Column("session_id", sa.String(256), sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_ids", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text(
        "SELECT 1 FROM personal_work WHERE state IN ('pending', 'running', 'retry', 'failed') LIMIT 1"
    )):
        raise RuntimeError("Drain, export or explicitly cancel outstanding personal work before downgrading")
    op.drop_table("personal_session_summaries")
    op.drop_table("personal_work")
