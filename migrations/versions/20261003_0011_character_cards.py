"""add character cards, revisions, and scope bindings

Revision ID: 20261003_0011
Revises: 20261002_0010
Create Date: 2026-10-03 00:00:00
"""

import sqlalchemy as sa
from alembic import op


revision = "20261003_0011"
down_revision = "20261002_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "character_cards",
        sa.Column("id", sa.Uuid(), nullable=False), sa.Column("card_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(256), nullable=False), sa.Column("nickname", sa.String(256)), sa.Column("creator", sa.String(256)),
        sa.Column("version", sa.String(128), nullable=False), sa.Column("description", sa.Text(), nullable=False),
        sa.Column("personality", sa.Text(), nullable=False), sa.Column("scenario", sa.Text(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False), sa.Column("post_history_instructions", sa.Text(), nullable=False),
        sa.Column("greetings", sa.JSON(), nullable=False), sa.Column("greetings_group_only", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False), sa.Column("notes_multilingual", sa.JSON(), nullable=False), sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("message_examples", sa.JSON(), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("extensions", sa.JSON(), nullable=False),
        sa.Column("provider_override", sa.String(128)), sa.Column("model_override", sa.String(256)), sa.Column("speech_config", sa.JSON(), nullable=False),
        sa.Column("vrm_config", sa.JSON(), nullable=False), sa.Column("live2d_config", sa.JSON(), nullable=False), sa.Column("status", sa.String(32), nullable=False),
        sa.Column("is_default_debug", sa.Boolean(), nullable=False), sa.Column("is_default_bot", sa.Boolean(), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid()), sa.Column("updated_by_user_id", sa.Uuid()), sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]), sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("card_id"),
    )
    op.create_index("ix_character_cards_card_id", "character_cards", ["card_id"])
    op.create_index("ix_character_cards_name", "character_cards", ["name"])
    op.create_index("ix_character_cards_status", "character_cards", ["status"])
    op.create_index("ix_character_cards_is_default_debug", "character_cards", ["is_default_debug"])
    op.create_index("ix_character_cards_is_default_bot", "character_cards", ["is_default_bot"])
    op.create_table("character_card_revisions", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("card_id", sa.Uuid(), nullable=False), sa.Column("revision_number", sa.Integer(), nullable=False), sa.Column("snapshot", sa.JSON(), nullable=False), sa.Column("created_by_user_id", sa.Uuid()), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("note", sa.String(512)), sa.ForeignKeyConstraint(["card_id"], ["character_cards.id"]), sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("card_id", "revision_number", name="uq_character_card_revision"))
    op.create_index("ix_character_card_revisions_card_id", "character_card_revisions", ["card_id"])
    op.create_table("character_scope_bindings", sa.Column("id", sa.Uuid(), nullable=False), sa.Column("scope", sa.String(256), nullable=False), sa.Column("binding_type", sa.String(32), nullable=False), sa.Column("target_id", sa.String(256)), sa.Column("card_id", sa.Uuid(), nullable=False), sa.Column("active_session_id", sa.String(256)), sa.Column("created_by_user_id", sa.Uuid()), sa.Column("updated_by_user_id", sa.Uuid()), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["active_session_id"], ["sessions.id"]), sa.ForeignKeyConstraint(["card_id"], ["character_cards.id"]), sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]), sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"]), sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("scope", name="uq_character_scope_bindings_scope"))
    op.create_index("ix_character_scope_bindings_scope", "character_scope_bindings", ["scope"])
    op.create_index("ix_character_scope_bindings_binding_type", "character_scope_bindings", ["binding_type"])
    op.create_index("ix_character_scope_bindings_card_id", "character_scope_bindings", ["card_id"])


def downgrade() -> None:
    op.drop_table("character_scope_bindings")
    op.drop_table("character_card_revisions")
    op.drop_table("character_cards")