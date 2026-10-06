"""add shared provider configuration

Revision ID: 20261003_0012
Revises: 20261003_0011
"""

import sqlalchemy as sa
from alembic import op

revision = "20261003_0012"
down_revision = "20261003_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("dialogue_provider_profiles", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("profile_id", sa.String(128), nullable=False, unique=True), sa.Column("name", sa.String(256), nullable=False), sa.Column("description", sa.Text()), sa.Column("is_active", sa.Boolean(), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("created_by_user_id", sa.Uuid()), sa.Column("updated_by_user_id", sa.Uuid()), sa.Column("archived_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]), sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]))
    op.create_table("dialogue_shared_configs", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("active_profile_id", sa.Uuid()), sa.Column("history_limit", sa.Integer(), nullable=False), sa.Column("default_provider", sa.String(128)), sa.Column("default_model", sa.String(256)), sa.Column("default_display_model_id", sa.String(256)), sa.Column("provider_mode", sa.String(64), nullable=False), sa.Column("fallback_policy", sa.JSON(), nullable=False), sa.Column("timeout_config", sa.JSON(), nullable=False), sa.Column("retry_config", sa.JSON(), nullable=False), sa.Column("embedding_provider", sa.String(128)), sa.Column("embedding_model", sa.String(256)), sa.Column("embedding_dimension", sa.Integer(), nullable=False), sa.Column("memory_config", sa.JSON(), nullable=False), sa.Column("airi_modules", sa.JSON(), nullable=False), sa.Column("updated_by_user_id", sa.Uuid()), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["active_profile_id"], ["dialogue_provider_profiles.id"]), sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]))
    op.create_table("dialogue_provider_configs", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("profile_id", sa.Uuid(), nullable=False), sa.Column("provider_id", sa.String(128), nullable=False), sa.Column("label", sa.String(256)), sa.Column("default_model", sa.String(256)), sa.Column("model_catalog", sa.JSON(), nullable=False), sa.Column("base_url", sa.String(1024)), sa.Column("base_url_secret_ref", sa.String(256)), sa.Column("api_key_secret_ref", sa.String(256)), sa.Column("api_key_env", sa.String(256)), sa.Column("model_env", sa.String(256)), sa.Column("disabled", sa.Boolean(), nullable=False), sa.Column("requires_base_url", sa.Boolean(), nullable=False), sa.Column("supports_custom_key", sa.Boolean(), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["profile_id"], ["dialogue_provider_profiles.id"]), sa.UniqueConstraint("profile_id", "provider_id", name="uq_dialogue_provider_config"))
    op.create_table("dialogue_config_revisions", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("target_type", sa.String(32), nullable=False), sa.Column("target_id", sa.Uuid(), nullable=False), sa.Column("revision_number", sa.Integer(), nullable=False), sa.Column("snapshot", sa.JSON(), nullable=False), sa.Column("created_by_user_id", sa.Uuid()), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("note", sa.String(512)), sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]), sa.UniqueConstraint("target_type", "target_id", "revision_number", name="uq_dialogue_config_revision"))


def downgrade() -> None:
    op.drop_table("dialogue_config_revisions")
    op.drop_table("dialogue_provider_configs")
    op.drop_table("dialogue_shared_configs")
    op.drop_table("dialogue_provider_profiles")
