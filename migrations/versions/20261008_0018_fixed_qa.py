"""add fixed QA sets and entries

Revision ID: 20261008_0018
Revises: 20261007_0017
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261008_0018"
down_revision = "20261007_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("fixed_qa_sets", sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("character_key", sa.String(128), nullable=False), sa.Column("name", sa.String(256), nullable=False), sa.Column("source", sa.String(128), nullable=False), sa.Column("import_version", sa.String(64), nullable=False), sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_fixed_qa_sets_character_key", "fixed_qa_sets", ["character_key"])
    op.create_index("ix_fixed_qa_sets_import_version", "fixed_qa_sets", ["import_version"])
    op.create_index("ix_fixed_qa_sets_is_active", "fixed_qa_sets", ["is_active"])
    op.create_table("fixed_qa_entries", sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("set_id", postgresql.UUID(as_uuid=True), nullable=False), sa.Column("character_key", sa.String(128), nullable=False), sa.Column("question", sa.Text(), nullable=False), sa.Column("trigger", sa.String(256), nullable=False), sa.Column("answer", sa.Text(), nullable=False), sa.Column("match_type", sa.String(32), nullable=False), sa.Column("priority", sa.Integer(), nullable=False, server_default="0"), sa.Column("category", sa.String(64), nullable=False), sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("source_file", sa.String(256), nullable=True), sa.Column("source_ref", sa.String(256), nullable=True), sa.Column("metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")), sa.ForeignKeyConstraint(["set_id"], ["fixed_qa_sets.id"]), sa.PrimaryKeyConstraint("id"))
    op.create_index("ix_fixed_qa_entries_set_id", "fixed_qa_entries", ["set_id"])
    op.create_index("ix_fixed_qa_entries_character_key", "fixed_qa_entries", ["character_key"])
    op.create_index("ix_fixed_qa_entries_match_type", "fixed_qa_entries", ["match_type"])
    op.create_index("ix_fixed_qa_entries_priority", "fixed_qa_entries", ["priority"])
    op.create_index("ix_fixed_qa_entries_is_active", "fixed_qa_entries", ["is_active"])


def downgrade() -> None:
    op.drop_table("fixed_qa_entries")
    op.drop_table("fixed_qa_sets")