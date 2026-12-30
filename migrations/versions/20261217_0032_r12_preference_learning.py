"""Add scoped R12-B preference learning, reviewable samples, and evaluation history.

Revision ID: 20261217_0032
Revises: 20261216_0031
"""

from alembic import op
import sqlalchemy as sa

revision = "20261217_0032"
down_revision = "20261216_0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("r12_review_candidates", sa.Column("preference_score", sa.Float()))
    op.add_column(
        "r12_review_candidates",
        sa.Column("ranking_reasons", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("r12_review_candidates", sa.Column("ranker_version", sa.String(64)))

    op.create_table(
        "r12_preference_scopes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_key", sa.String(64), nullable=False),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("scope_type", "scope_key", name="uq_r12_preference_scope_identity"),
        sa.CheckConstraint(
            "scope_type IN ('session', 'user', 'group_user', 'global')",
            name="ck_r12_preference_scope_type",
        ),
    )
    op.create_index("ix_r12_preference_scopes_expires_at", "r12_preference_scopes", ["expires_at"])
    op.create_table(
        "r12_preference_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope_id", sa.Uuid(), sa.ForeignKey("r12_preference_scopes.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="current"),
        sa.Column("state", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("source_feedback_id", sa.Uuid(), sa.ForeignKey("r12_review_feedback.id")),
        sa.Column("restored_from_version", sa.Integer()),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("scope_id", "version", name="uq_r12_preference_version"),
        sa.CheckConstraint("version >= 1", name="ck_r12_preference_version_number"),
        sa.CheckConstraint("status IN ('current', 'superseded')", name="ck_r12_preference_version_status"),
    )
    op.create_index("ix_r12_preference_versions_scope_id", "r12_preference_versions", ["scope_id"])
    op.create_index(
        "ix_r12_preference_versions_source_feedback_id",
        "r12_preference_versions",
        ["source_feedback_id"],
    )
    op.create_table(
        "r12_preference_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "review_feedback_id",
            sa.Uuid(),
            sa.ForeignKey("r12_review_feedback.id"),
            nullable=False,
        ),
        sa.Column("topic_type", sa.String(32), nullable=False),
        sa.Column("analysis", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("review_feedback_id", name="uq_r12_preference_analysis_feedback"),
    )
    op.create_index(
        "ix_r12_preference_analyses_review_feedback_id",
        "r12_preference_analyses",
        ["review_feedback_id"],
    )
    op.create_table(
        "r12_preference_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "review_feedback_id",
            sa.Uuid(),
            sa.ForeignKey("r12_review_feedback.id"),
            nullable=False,
        ),
        sa.Column("scope_id", sa.Uuid(), sa.ForeignKey("r12_preference_scopes.id"), nullable=False),
        sa.Column(
            "preference_version_id",
            sa.Uuid(),
            sa.ForeignKey("r12_preference_versions.id"),
            nullable=False,
        ),
        sa.Column("signal_key", sa.String(48), nullable=False),
        sa.Column("signal_value", sa.String(64), nullable=False),
        sa.Column("topic_type", sa.String(32), nullable=False, server_default="general"),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_type", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "review_feedback_id",
            "scope_id",
            "signal_key",
            "signal_value",
            "topic_type",
            name="uq_r12_preference_evidence_signal",
        ),
    )
    op.create_index(
        "ix_r12_preference_evidence_review_feedback_id",
        "r12_preference_evidence",
        ["review_feedback_id"],
    )
    op.create_index("ix_r12_preference_evidence_scope_id", "r12_preference_evidence", ["scope_id"])
    op.create_index(
        "ix_r12_preference_evidence_preference_version_id",
        "r12_preference_evidence",
        ["preference_version_id"],
    )
    op.create_table(
        "r12_preference_config",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ranking_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("prompt_adaptation_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("ranker_version", sa.String(64), nullable=False, server_default="r12b-rules-v1"),
        sa.Column("updated_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_r12_preference_config_singleton"),
    )
    op.create_table(
        "r12_training_datasets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("dataset_kind", sa.String(16), nullable=False),
        sa.Column("version", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="frozen"),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("manifest", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("local_model_dataset_id", sa.String(256)),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("dataset_kind", "version", name="uq_r12_training_dataset_version"),
        sa.CheckConstraint(
            "dataset_kind IN ('sft', 'dpo', 'proactive', 'ranking')",
            name="ck_r12_dataset_kind",
        ),
        sa.CheckConstraint("status IN ('frozen', 'exported')", name="ck_r12_dataset_status"),
    )
    op.create_table(
        "r12_training_samples",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "review_feedback_id",
            sa.Uuid(),
            sa.ForeignKey("r12_review_feedback.id"),
            nullable=False,
        ),
        sa.Column("sample_type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending_review"),
        sa.Column("payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("quality_flags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("reviewed_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("frozen_dataset_id", sa.Uuid(), sa.ForeignKey("r12_training_datasets.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("review_feedback_id", "sample_type", name="uq_r12_training_sample_feedback_type"),
        sa.CheckConstraint(
            "sample_type IN ('sft', 'dpo', 'proactive', 'ranking')",
            name="ck_r12_training_sample_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending_review', 'approved', 'rejected', 'frozen')",
            name="ck_r12_training_sample_status",
        ),
    )
    op.create_index("ix_r12_training_samples_review_feedback_id", "r12_training_samples", ["review_feedback_id"])
    op.create_index("ix_r12_training_samples_status", "r12_training_samples", ["status"])
    op.create_index("ix_r12_training_samples_frozen_dataset_id", "r12_training_samples", ["frozen_dataset_id"])
    op.create_table(
        "r12_preference_eval_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("dataset_version", sa.String(64), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("cases", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("r12_preference_eval_runs")
    op.drop_index("ix_r12_training_samples_frozen_dataset_id", table_name="r12_training_samples")
    op.drop_index("ix_r12_training_samples_status", table_name="r12_training_samples")
    op.drop_index("ix_r12_training_samples_review_feedback_id", table_name="r12_training_samples")
    op.drop_table("r12_training_samples")
    op.drop_table("r12_training_datasets")
    op.drop_table("r12_preference_config")
    op.drop_index(
        "ix_r12_preference_evidence_preference_version_id",
        table_name="r12_preference_evidence",
    )
    op.drop_index("ix_r12_preference_evidence_scope_id", table_name="r12_preference_evidence")
    op.drop_index(
        "ix_r12_preference_evidence_review_feedback_id",
        table_name="r12_preference_evidence",
    )
    op.drop_table("r12_preference_evidence")
    op.drop_index(
        "ix_r12_preference_analyses_review_feedback_id",
        table_name="r12_preference_analyses",
    )
    op.drop_table("r12_preference_analyses")
    op.drop_index("ix_r12_preference_versions_source_feedback_id", table_name="r12_preference_versions")
    op.drop_index("ix_r12_preference_versions_scope_id", table_name="r12_preference_versions")
    op.drop_table("r12_preference_versions")
    op.drop_index("ix_r12_preference_scopes_expires_at", table_name="r12_preference_scopes")
    op.drop_table("r12_preference_scopes")
    op.drop_column("r12_review_candidates", "ranker_version")
    op.drop_column("r12_review_candidates", "ranking_reasons")
    op.drop_column("r12_review_candidates", "preference_score")
