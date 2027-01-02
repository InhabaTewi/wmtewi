"""Add per-group QQ rules, editable batching, inbound buffer, and event traces."""

import sqlalchemy as sa
from alembic import op


revision = "20270105_0045"
down_revision = "20270104_0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "qq_group_policies",
        sa.Column("group_id", sa.String(32), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("reply_mode", sa.String(24), nullable=False, server_default="mention"),
        sa.Column("nickname_keywords", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("per_minute_limit", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("user_allowlist", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("user_blocklist", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("admin_bypass_cooldown", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_by_user_id", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "reply_mode IN ('off', 'mention', 'mention_or_keyword', 'all')", name="ck_qq_group_policy_mode",
        ),
        sa.CheckConstraint("cooldown_seconds BETWEEN 0 AND 3600", name="ck_qq_group_policy_cooldown"),
        sa.CheckConstraint("per_minute_limit BETWEEN 1 AND 100", name="ck_qq_group_policy_minute_limit"),
    )
    with op.batch_alter_table("qq_runtime_policies") as batch:
        batch.add_column(sa.Column("batch_window_ms", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("batch_max_wait_ms", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("batch_max_items", sa.Integer(), nullable=True))
    with op.batch_alter_table("channel_events") as batch:
        batch.add_column(sa.Column("outbound_message_id", sa.String(64), nullable=True))
        batch.add_column(sa.Column("trigger_reason", sa.String(32), nullable=True))
        batch.add_column(sa.Column("model_provider", sa.String(64), nullable=True))
        batch.create_index("ix_channel_events_outbound_message_id", ["outbound_message_id"])
    op.create_table(
        "qq_event_traces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("post_type", sa.String(16), nullable=False),
        sa.Column("message_type", sa.String(16)),
        sa.Column("notice_type", sa.String(64)),
        sa.Column("bot_id", sa.String(32)),
        sa.Column("group_id", sa.String(32)),
        sa.Column("channel_user_key", sa.String(32)),
        sa.Column("message_id", sa.String(64)),
        sa.Column("raw_event_id", sa.String(256)),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False),
        sa.Column("content_preview", sa.String(200)),
        sa.Column("channel_event_id", sa.Uuid()),
    )
    op.create_index("ix_qq_event_traces_created_at", "qq_event_traces", ["created_at"])
    op.create_index("ix_qq_event_traces_group_id", "qq_event_traces", ["group_id"])
    op.create_index("ix_qq_event_traces_decision", "qq_event_traces", ["decision"])
    op.create_table(
        "qq_inbound_buffer",
        sa.Column("raw_event_id", sa.String(256), primary_key=True),
        sa.Column("batch_key", sa.String(320), nullable=False),
        sa.Column("bot_id", sa.String(32), nullable=False),
        sa.Column("message_id", sa.String(64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="BUFFERED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "state IN ('BUFFERED', 'CLAIMED', 'CONSUMED', 'RECALLED', 'DISCARDED')", name="ck_qq_inbound_buffer_state",
        ),
    )
    op.create_index("ix_qq_inbound_buffer_state_created", "qq_inbound_buffer", ["state", "created_at"])
    op.create_index("ix_qq_inbound_buffer_batch_key", "qq_inbound_buffer", ["batch_key"])


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text(
        "SELECT 1 FROM qq_inbound_buffer WHERE state IN ('BUFFERED', 'CLAIMED') LIMIT 1"
    )).first():
        raise RuntimeError("Drain buffered QQ messages before downgrading")
    op.drop_index("ix_qq_inbound_buffer_batch_key", table_name="qq_inbound_buffer")
    op.drop_index("ix_qq_inbound_buffer_state_created", table_name="qq_inbound_buffer")
    op.drop_table("qq_inbound_buffer")
    op.drop_index("ix_qq_event_traces_decision", table_name="qq_event_traces")
    op.drop_index("ix_qq_event_traces_group_id", table_name="qq_event_traces")
    op.drop_index("ix_qq_event_traces_created_at", table_name="qq_event_traces")
    op.drop_table("qq_event_traces")
    with op.batch_alter_table("channel_events") as batch:
        batch.drop_index("ix_channel_events_outbound_message_id")
        for column in ("model_provider", "trigger_reason", "outbound_message_id"):
            batch.drop_column(column)
    with op.batch_alter_table("qq_runtime_policies") as batch:
        for column in ("batch_max_items", "batch_max_wait_ms", "batch_window_ms"):
            batch.drop_column(column)
    op.drop_table("qq_group_policies")
