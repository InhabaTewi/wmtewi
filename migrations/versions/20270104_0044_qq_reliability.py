"""Add isolated QQ policy, binding proofs, and delivery lifecycle metadata."""

import sqlalchemy as sa
from alembic import op


revision = "20270104_0044"
down_revision = "20270103_0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qq_runtime_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("chat_mode", sa.String(16), nullable=False, server_default="LOCAL_ONLY"),
        sa.Column("group_chat_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("external_analysis_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("outbound_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("emergency_stop", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("daily_reply_limit", sa.Integer(), nullable=False, server_default="200"),
        sa.Column("per_minute_reply_limit", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("updated_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_qq_runtime_policies_singleton"),
        sa.CheckConstraint("chat_mode IN ('LOCAL_ONLY', 'EXTERNAL_ONLY', 'HYBRID_AGENT')", name="ck_qq_runtime_policy_mode"),
        sa.CheckConstraint("daily_reply_limit BETWEEN 1 AND 5000", name="ck_qq_runtime_policy_daily_limit"),
        sa.CheckConstraint("per_minute_reply_limit BETWEEN 1 AND 100", name="ck_qq_runtime_policy_minute_limit"),
    )
    op.execute(sa.text(
        "INSERT INTO qq_runtime_policies "
        "(id, chat_mode, group_chat_enabled, external_analysis_enabled, outbound_enabled, emergency_stop, "
        "daily_reply_limit, per_minute_reply_limit) "
        "VALUES (1, 'LOCAL_ONLY', FALSE, FALSE, FALSE, TRUE, 200, 5)"
    ))
    op.create_table(
        "qq_identity_bindings",
        sa.Column("provider_subject", sa.String(32), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bound_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", name="uq_qq_identity_bindings_user"),
    )
    op.create_index("ix_qq_identity_bindings_user_id", "qq_identity_bindings", ["user_id"])
    op.create_index("ix_qq_identity_bindings_revoked_at", "qq_identity_bindings", ["revoked_at"])
    op.create_table(
        "qq_binding_challenges",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("qq_subject", sa.String(32)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("qq_proof_at", sa.DateTime(timezone=True)),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_qq_binding_challenges_user_id", "qq_binding_challenges", ["user_id"])
    op.create_index("ix_qq_binding_challenges_qq_subject", "qq_binding_challenges", ["qq_subject"])
    op.create_index("ix_qq_binding_challenges_expires_at", "qq_binding_challenges", ["expires_at"])
    op.create_index("ix_qq_binding_challenges_consumed_at", "qq_binding_challenges", ["consumed_at"])
    op.create_table(
        "qq_binding_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_user_key", sa.String(32), nullable=False),
        sa.Column("raw_event_id", sa.String(256), nullable=False),
        sa.Column("succeeded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("raw_event_id", name="uq_qq_binding_attempts_raw_event_id"),
    )
    op.create_index("ix_qq_binding_attempts_subject_time", "qq_binding_attempts", ["channel_user_key", "created_at"])
    op.create_index("ix_qq_binding_attempts_created_at", "qq_binding_attempts", ["created_at"])
    with op.batch_alter_table("channel_events") as batch:
        batch.add_column(sa.Column("bot_id", sa.String(32), nullable=True))
        batch.add_column(sa.Column("message_type", sa.String(16), nullable=True))
        batch.add_column(sa.Column("group_id", sa.String(32), nullable=True))
        batch.add_column(sa.Column("outbound_target", sa.String(64), nullable=True))
        batch.add_column(sa.Column("delivery_attempted_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("failure_category", sa.String(64), nullable=True))
        batch.create_index("ix_channel_events_bot_id", ["bot_id"])
        batch.create_index("ix_channel_events_group_id", ["group_id"])


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text("SELECT 1 FROM qq_identity_bindings LIMIT 1")).first() or connection.execute(
        sa.text("SELECT 1 FROM qq_binding_challenges LIMIT 1")
    ).first() or connection.execute(sa.text("SELECT 1 FROM qq_binding_attempts LIMIT 1")).first():
        raise RuntimeError("Export and retire QQ identity binding data before downgrading")
    policy = connection.execute(sa.text(
        "SELECT chat_mode, group_chat_enabled, external_analysis_enabled, outbound_enabled, emergency_stop "
        "FROM qq_runtime_policies WHERE id = 1"
    )).first()
    if policy is not None and tuple(policy) != ("LOCAL_ONLY", False, False, False, True):
        raise RuntimeError("Restore the default-deny QQ policy before downgrading")
    op.drop_table("qq_binding_attempts")
    op.drop_table("qq_binding_challenges")
    op.drop_table("qq_identity_bindings")
    op.drop_table("qq_runtime_policies")
    with op.batch_alter_table("channel_events") as batch:
        batch.drop_index("ix_channel_events_group_id")
        batch.drop_index("ix_channel_events_bot_id")
        for column in (
            "failure_category", "delivery_attempted_at", "outbound_target",
            "group_id", "message_type", "bot_id",
        ):
            batch.drop_column(column)
