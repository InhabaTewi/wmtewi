"""Add opt-in provider catalog, external consent and durable usage accounting."""

import sqlalchemy as sa
from alembic import op


revision = "20270103_0043"
down_revision = "20270102_0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "managed_providers",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.String(64)),
    )
    op.create_table(
        "managed_models",
        sa.Column("id", sa.String(63), primary_key=True),
        sa.Column("provider_id", sa.String(63), sa.ForeignKey("managed_providers.id"), nullable=False, index=True),
        sa.Column("config", sa.JSON(), nullable=False),
    )
    op.create_table(
        "model_routing_preferences",
        sa.Column("session_id", sa.String(256), sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
    )
    op.create_table(
        "external_data_grants",
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("context_key", sa.String(256), primary_key=True),
        sa.Column("model_id", sa.String(63), sa.ForeignKey("managed_models.id"), primary_key=True),
        sa.Column("mode", sa.String(16), primary_key=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("target_digest", sa.String(64), nullable=False),
    )
    op.create_table(
        "external_model_calls",
        sa.Column("trace_id", sa.Uuid(), primary_key=True),
        sa.Column("model_id", sa.String(63), nullable=False),
        sa.Column("provider_id", sa.String(63), nullable=False),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.String(256), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.String(64)),
        sa.Column("elapsed_ms", sa.Integer()),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("total_tokens", sa.Integer()),
        sa.Column("cached_tokens", sa.Integer()),
        sa.Column("metering", sa.String(16), nullable=False),
        sa.Column("cost_micros", sa.BigInteger()),
        sa.Column("reserved_micros", sa.BigInteger()),
        sa.Column("currency", sa.String(3)),
        sa.Column("price_version", sa.String(64)),
    )
    op.create_index("ix_external_model_calls_user_time", "external_model_calls", ["owner_id", "started_at"])
    op.create_index("ix_external_model_calls_model_time", "external_model_calls", ["model_id", "started_at"])
    op.create_index("ix_external_model_calls_provider_state", "external_model_calls", ["provider_id", "status"])


def downgrade() -> None:
    for table in ("external_model_calls", "external_data_grants", "model_routing_preferences",
                  "managed_models", "managed_providers"):
        if op.get_bind().scalar(sa.text(f"SELECT 1 FROM {table} LIMIT 1")):
            raise RuntimeError("Export and archive configured model routing data before downgrading")
    for table in ("external_model_calls", "external_data_grants", "model_routing_preferences",
                  "managed_models", "managed_providers"):
        op.drop_table(table)
