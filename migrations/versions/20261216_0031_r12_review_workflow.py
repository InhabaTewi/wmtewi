"""Add durable R12 review, decision, feedback, and delivery records.

Revision ID: 20261216_0031
Revises: 20261212_0030
"""

from alembic import op
import sqlalchemy as sa

revision = "20261216_0031"
down_revision = "20261212_0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "r12_review_modes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("scope_key", sa.String(320), nullable=False),
        sa.Column("scope_type", sa.String(16), nullable=False),
        sa.Column("scope_id", sa.String(256)),
        sa.Column("mode", sa.String(16), nullable=False, server_default="off"),
        sa.Column("passive_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("proactive_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("scope_key", name="uq_r12_review_modes_scope_key"),
        sa.CheckConstraint("scope_type IN ('global', 'group', 'private')", name="ck_r12_review_modes_scope_type"),
        sa.CheckConstraint("mode IN ('off', 'review', 'training_only')", name="ck_r12_review_modes_mode"),
    )
    op.create_table(
        "r12_review_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("dedupe_key", sa.String(64), nullable=False),
        sa.Column("connection_identity", sa.String(128), nullable=False),
        sa.Column("self_id", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("message_type", sa.String(16), nullable=False),
        sa.Column("session_id", sa.String(256), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("message_id", sa.String(256), nullable=False),
        sa.Column("review_mode", sa.String(16), nullable=False, server_default="review"),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("source_payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("context_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("persona_id", sa.String(128)),
        sa.Column("persona_version", sa.String(128)),
        sa.Column("model_version", sa.String(256)),
        sa.Column("generation_parameters", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("is_proactive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("proactive_intent", sa.Text()),
        sa.Column("generation_lease_token", sa.String(36)),
        sa.Column("generation_lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("dedupe_key", name="uq_r12_review_events_dedupe_key"),
        sa.CheckConstraint(
            "status IN ('pending', 'generating', 'review_pending', 'training_only', 'generation_failed', "
            "'decided', 'ignored', 'expired')",
            name="ck_r12_review_events_status",
        ),
    )
    op.create_index("ix_r12_review_events_connection_identity", "r12_review_events", ["connection_identity"])
    op.create_index("ix_r12_review_events_session_id", "r12_review_events", ["session_id"])
    op.create_index("ix_r12_review_events_status", "r12_review_events", ["status"])
    op.create_index("ix_r12_review_events_expires_at", "r12_review_events", ["expires_at"])
    op.create_index(
        "ix_r12_review_events_generation_lease_expires_at",
        "r12_review_events",
        ["generation_lease_expires_at"],
    )

    op.create_table(
        "r12_review_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_event_id", sa.Uuid(), sa.ForeignKey("r12_review_events.id"), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.Column("display_order", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model_version", sa.String(256)),
        sa.Column("generation_parameters", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_valid", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("invalid_reason", sa.String(128)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("review_event_id", "generation", "source_order", name="uq_r12_candidate_source_order"),
        sa.UniqueConstraint("review_event_id", "generation", "display_order", name="uq_r12_candidate_display_order"),
        sa.CheckConstraint("generation >= 1", name="ck_r12_candidate_generation"),
        sa.CheckConstraint("source_order BETWEEN 1 AND 4", name="ck_r12_candidate_source_order"),
        sa.CheckConstraint("display_order BETWEEN 1 AND 4", name="ck_r12_candidate_display_order"),
    )
    op.create_index("ix_r12_review_candidates_review_event_id", "r12_review_candidates", ["review_event_id"])

    op.create_table(
        "r12_review_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_event_id", sa.Uuid(), sa.ForeignKey("r12_review_events.id"), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), sa.ForeignKey("r12_review_candidates.id")),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("reviewer_qq_user_id", sa.String(128)),
        sa.Column("decision_kind", sa.String(16), nullable=False),
        sa.Column("final_text", sa.Text()),
        sa.Column("send_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("review_event_id", name="uq_r12_review_decisions_event"),
        sa.CheckConstraint(
            "decision_kind IN ('candidate', 'free_text', 'edited', 'not_send', 'training_only', 'silence')",
            name="ck_r12_review_decision_kind",
        ),
    )
    op.create_index("ix_r12_review_decisions_review_event_id", "r12_review_decisions", ["review_event_id"])
    op.create_index("ix_r12_review_decisions_actor_user_id", "r12_review_decisions", ["actor_user_id"])
    op.create_index("ix_r12_review_decisions_reviewer_qq_user_id", "r12_review_decisions", ["reviewer_qq_user_id"])

    op.create_table(
        "r12_review_outbox",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("idempotency_key", sa.String(256), nullable=False),
        sa.Column("connection_identity", sa.String(128), nullable=False),
        sa.Column("review_event_id", sa.Uuid(), sa.ForeignKey("r12_review_events.id")),
        sa.Column("decision_id", sa.Uuid(), sa.ForeignKey("r12_review_decisions.id")),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("message_class", sa.String(16), nullable=False, server_default="normal"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_r12_review_outbox_idempotency"),
        sa.UniqueConstraint("decision_id", name="uq_r12_review_outbox_decision"),
        sa.CheckConstraint("target_type IN ('private', 'group')", name="ck_r12_review_outbox_target_type"),
        sa.CheckConstraint("message_class IN ('normal', 'system', 'operation')", name="ck_r12_review_outbox_message_class"),
        sa.CheckConstraint(
            "status IN ('pending', 'sending', 'sent', 'failed', 'unknown', 'cancelled')",
            name="ck_r12_review_outbox_status",
        ),
    )
    op.create_index("ix_r12_review_outbox_review_event_id", "r12_review_outbox", ["review_event_id"])
    op.create_index("ix_r12_review_outbox_status", "r12_review_outbox", ["status"])
    op.create_index("ix_r12_review_outbox_connection_identity", "r12_review_outbox", ["connection_identity"])

    op.create_table(
        "r12_review_feedback",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("review_event_id", sa.Uuid(), sa.ForeignKey("r12_review_events.id"), nullable=False),
        sa.Column("trace_id", sa.Uuid(), sa.ForeignKey("interaction_traces.id")),
        sa.Column("context_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("candidates_snapshot", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("selected_candidate_order", sa.Integer()),
        sa.Column("free_text", sa.Text()),
        sa.Column("persona_version", sa.String(128)),
        sa.Column("model_version", sa.String(256)),
        sa.Column("reviewer_qq_user_id", sa.String(128)),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("decision_kind", sa.String(16), nullable=False),
        sa.Column("message_sent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("proactive_approved", sa.Boolean()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("review_event_id", name="uq_r12_review_feedback_event"),
        sa.CheckConstraint(
            "decision_kind IN ('candidate', 'free_text', 'edited', 'not_send', 'training_only', 'silence')",
            name="ck_r12_review_feedback_decision_kind",
        ),
    )
    op.create_index("ix_r12_review_feedback_review_event_id", "r12_review_feedback", ["review_event_id"])
    op.create_index("ix_r12_review_feedback_trace_id", "r12_review_feedback", ["trace_id"])

    op.create_table(
        "r12_reviewers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("connection_identity", sa.String(128), nullable=False),
        sa.Column("qq_user_id", sa.String(128), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("connection_identity", "qq_user_id", name="uq_r12_reviewers_identity"),
    )
    op.create_index("ix_r12_reviewers_connection_identity", "r12_reviewers", ["connection_identity"])
    op.create_index("ix_r12_reviewers_qq_user_id", "r12_reviewers", ["qq_user_id"])
    op.create_index("ix_r12_reviewers_is_active", "r12_reviewers", ["is_active"])

    op.create_table(
        "r12_review_message_refs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("connection_identity", sa.String(128), nullable=False),
        sa.Column("message_id", sa.String(256), nullable=False),
        sa.Column("review_event_id", sa.Uuid(), sa.ForeignKey("r12_review_events.id"), nullable=False),
        sa.Column("reviewer_qq_user_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("connection_identity", "message_id", name="uq_r12_review_message_ref"),
    )
    op.create_index("ix_r12_review_message_refs_review_event_id", "r12_review_message_refs", ["review_event_id"])


def downgrade() -> None:
    op.drop_index("ix_r12_review_message_refs_review_event_id", table_name="r12_review_message_refs")
    op.drop_table("r12_review_message_refs")
    op.drop_index("ix_r12_reviewers_is_active", table_name="r12_reviewers")
    op.drop_index("ix_r12_reviewers_qq_user_id", table_name="r12_reviewers")
    op.drop_index("ix_r12_reviewers_connection_identity", table_name="r12_reviewers")
    op.drop_table("r12_reviewers")
    op.drop_index("ix_r12_review_outbox_status", table_name="r12_review_outbox")
    op.drop_index("ix_r12_review_outbox_connection_identity", table_name="r12_review_outbox")
    op.drop_index("ix_r12_review_outbox_review_event_id", table_name="r12_review_outbox")
    op.drop_table("r12_review_outbox")
    op.drop_index("ix_r12_review_decisions_reviewer_qq_user_id", table_name="r12_review_decisions")
    op.drop_index("ix_r12_review_decisions_actor_user_id", table_name="r12_review_decisions")
    op.drop_index("ix_r12_review_decisions_review_event_id", table_name="r12_review_decisions")
    op.drop_table("r12_review_decisions")
    op.drop_index("ix_r12_review_feedback_review_event_id", table_name="r12_review_feedback")
    op.drop_index("ix_r12_review_feedback_trace_id", table_name="r12_review_feedback")
    op.drop_table("r12_review_feedback")
    op.drop_index("ix_r12_review_candidates_review_event_id", table_name="r12_review_candidates")
    op.drop_table("r12_review_candidates")
    op.drop_index("ix_r12_review_events_status", table_name="r12_review_events")
    op.drop_index("ix_r12_review_events_expires_at", table_name="r12_review_events")
    op.drop_index("ix_r12_review_events_generation_lease_expires_at", table_name="r12_review_events")
    op.drop_index("ix_r12_review_events_session_id", table_name="r12_review_events")
    op.drop_index("ix_r12_review_events_connection_identity", table_name="r12_review_events")
    op.drop_table("r12_review_events")
    op.drop_table("r12_review_modes")
