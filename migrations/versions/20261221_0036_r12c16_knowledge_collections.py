"""Add principal-scoped synthetic knowledge collections."""

from alembic import op
import sqlalchemy as sa

revision = "20261221_0036"
down_revision = "20261220_0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_collections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_principal_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_principal_id", "name", name="uq_knowledge_collection_owner_name"),
    )
    op.create_index(
        "ix_knowledge_collections_owner_principal_id",
        "knowledge_collections",
        ["owner_principal_id"],
    )
    op.add_column("knowledge_documents", sa.Column("collection_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_knowledge_documents_collection_id",
        "knowledge_documents",
        "knowledge_collections",
        ["collection_id"],
        ["id"],
    )
    op.create_index("ix_knowledge_documents_collection_id", "knowledge_documents", ["collection_id"])
    op.add_column(
        "knowledge_documents",
        sa.Column("collection_active", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.drop_constraint("uq_knowledge_document_version", "knowledge_documents", type_="unique")
    op.create_index(
        "uq_knowledge_document_global_version",
        "knowledge_documents",
        ["source_uri", "version"],
        unique=True,
        postgresql_where=sa.text("collection_id IS NULL"),
    )
    op.create_index(
        "uq_knowledge_document_collection_version",
        "knowledge_documents",
        ["collection_id", "source_uri", "version"],
        unique=True,
        postgresql_where=sa.text("collection_id IS NOT NULL"),
    )
    op.create_index(
        "uq_knowledge_document_active_collection_source",
        "knowledge_documents",
        ["collection_id", "source_uri"],
        unique=True,
        postgresql_where=sa.text("collection_id IS NOT NULL AND collection_active"),
    )
    op.drop_constraint("ck_r12c13_service_scope", "r12c13_service_credentials", type_="check")
    op.create_check_constraint(
        "ck_r12c13_service_scope",
        "r12c13_service_credentials",
        "scope IN ('r12c13.synthetic', 'r12c16.knowledge.synthetic')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    collection_count = bind.execute(sa.text("SELECT count(*) FROM knowledge_collections")).scalar_one()
    credential_count = bind.execute(
        sa.text(
            "SELECT count(*) FROM r12c13_service_credentials "
            "WHERE scope = 'r12c16.knowledge.synthetic'"
        )
    ).scalar_one()
    if collection_count or credential_count:
        raise RuntimeError("Retain C16 collections and credentials; downgrade requires an explicit data-retention plan")

    op.drop_constraint("ck_r12c13_service_scope", "r12c13_service_credentials", type_="check")
    op.create_check_constraint(
        "ck_r12c13_service_scope",
        "r12c13_service_credentials",
        "scope = 'r12c13.synthetic'",
    )
    op.drop_index("uq_knowledge_document_active_collection_source", table_name="knowledge_documents")
    op.drop_index("uq_knowledge_document_collection_version", table_name="knowledge_documents")
    op.drop_index("uq_knowledge_document_global_version", table_name="knowledge_documents")
    op.create_unique_constraint(
        "uq_knowledge_document_version",
        "knowledge_documents",
        ["source_uri", "version"],
    )
    op.drop_index("ix_knowledge_documents_collection_id", table_name="knowledge_documents")
    op.drop_column("knowledge_documents", "collection_active")
    op.drop_constraint("fk_knowledge_documents_collection_id", "knowledge_documents", type_="foreignkey")
    op.drop_column("knowledge_documents", "collection_id")
    op.drop_index("ix_knowledge_collections_owner_principal_id", table_name="knowledge_collections")
    op.drop_table("knowledge_collections")
