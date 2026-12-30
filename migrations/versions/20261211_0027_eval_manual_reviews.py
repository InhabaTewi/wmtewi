"""Add independent manual evaluation and Persona review records.

Revision ID: 20261211_0027
Revises: 20261211_0026
"""

from alembic import op
import sqlalchemy as sa

revision = "20261211_0027"
down_revision = "20261211_0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "eval_manual_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("eval_case_results.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("case_id", "revision", name="uq_eval_manual_review_revision"),
        sa.CheckConstraint("revision >= 1", name="ck_eval_manual_review_revision"),
        sa.CheckConstraint("score >= 0 AND score <= 5", name="ck_eval_manual_review_score"),
    )
    op.create_index("ix_eval_manual_reviews_case_id", "eval_manual_reviews", ["case_id"])
    op.create_table(
        "persona_review_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("persona_version_id", sa.Uuid(), sa.ForeignKey("persona_versions.id"), nullable=False),
        sa.Column("channel", sa.String(8), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("persona_version_id", "channel", "revision", name="uq_persona_review_revision"),
        sa.CheckConstraint("channel IN ('web', 'qq')", name="ck_persona_review_channel"),
        sa.CheckConstraint("decision IN ('approved', 'rejected')", name="ck_persona_review_decision"),
        sa.CheckConstraint("revision >= 1", name="ck_persona_review_revision"),
    )
    op.create_index("ix_persona_review_events_persona_version_id", "persona_review_events", ["persona_version_id"])


def downgrade() -> None:
    op.drop_index("ix_persona_review_events_persona_version_id", table_name="persona_review_events")
    op.drop_table("persona_review_events")
    op.drop_index("ix_eval_manual_reviews_case_id", table_name="eval_manual_reviews")
    op.drop_table("eval_manual_reviews")
