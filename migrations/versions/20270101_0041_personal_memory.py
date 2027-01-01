"""Add explicit personal memory ownership, provenance, and write policy."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision = "20270101_0041"
down_revision = "20261225_0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("memory_atoms") as batch:
        batch.add_column(sa.Column("source_message_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("group_key", sa.String(256), nullable=True))
        batch.add_column(sa.Column("active_fact_key", sa.String(64), nullable=True))
        batch.add_column(sa.Column("forgotten_fact_key", sa.String(64), nullable=True))
        batch.create_foreign_key("fk_memory_source_message", "messages", ["source_message_id"], ["id"], ondelete="SET NULL")
        batch.create_unique_constraint("uq_memory_active_fact_key", ["active_fact_key"])
        batch.create_index("ix_memory_atoms_forgotten_fact_key", ["forgotten_fact_key"])
    op.create_table(
        "personal_memory_embeddings",
        sa.Column("memory_id", sa.Uuid(), sa.ForeignKey("memory_atoms.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("embedding_model", sa.String(256), nullable=False),
        sa.Column("embedding", Vector(1536).with_variant(sa.JSON, "sqlite"), nullable=False),
    )
    op.create_table(
        "personal_memory_preferences",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("policy", sa.String(24), nullable=False),
    )
    with op.batch_alter_table("knowledge_collections") as batch:
        batch.alter_column("owner_principal_id", existing_type=sa.Uuid(), nullable=True)
        batch.add_column(sa.Column("owner_user_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_knowledge_collection_user", "users", ["owner_user_id"], ["id"])
        batch.create_index("ix_knowledge_collections_owner_user_id", ["owner_user_id"])
        batch.create_unique_constraint("uq_knowledge_collection_user_name", ["owner_user_id", "name"])
        batch.create_check_constraint(
            "ck_knowledge_collection_single_owner",
            "(owner_principal_id IS NULL) <> (owner_user_id IS NULL)",
        )


def downgrade() -> None:
    connection = op.get_bind()
    if connection.execute(sa.text(
        "SELECT 1 FROM memory_atoms WHERE scope = 'personal' OR group_key IS NOT NULL "
        "OR forgotten_fact_key IS NOT NULL OR source_message_id IS NOT NULL LIMIT 1"
    )).first() or connection.execute(sa.text("SELECT 1 FROM personal_memory_preferences LIMIT 1")).first() or (
        connection.execute(sa.text("SELECT 1 FROM knowledge_collections WHERE owner_user_id IS NOT NULL LIMIT 1")).first()
    ):
        raise RuntimeError("Export and retire R13-07 memory data before downgrading")
    with op.batch_alter_table("knowledge_collections") as batch:
        batch.drop_constraint("ck_knowledge_collection_single_owner", type_="check")
        batch.drop_constraint("uq_knowledge_collection_user_name", type_="unique")
        batch.drop_index("ix_knowledge_collections_owner_user_id")
        batch.drop_constraint("fk_knowledge_collection_user", type_="foreignkey")
        batch.drop_column("owner_user_id")
        batch.alter_column("owner_principal_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_table("personal_memory_preferences")
    op.drop_table("personal_memory_embeddings")
    with op.batch_alter_table("memory_atoms") as batch:
        batch.drop_index("ix_memory_atoms_forgotten_fact_key")
        batch.drop_constraint("uq_memory_active_fact_key", type_="unique")
        batch.drop_constraint("fk_memory_source_message", type_="foreignkey")
        for name in ("forgotten_fact_key", "active_fact_key", "group_key", "source_message_id"):
            batch.drop_column(name)
