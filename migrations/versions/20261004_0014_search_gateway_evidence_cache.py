"""add search gateway evidence cache

Revision ID: 20261004_0014
Revises: 20261003_0014
"""

import sqlalchemy as sa
from alembic import op

revision = "20261004_0014"
down_revision = "20261003_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("search_cache", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("cache_key", sa.String(64), nullable=False, unique=True), sa.Column("query_hash", sa.String(64), nullable=False), sa.Column("query_preview", sa.String(256), nullable=False), sa.Column("mode", sa.String(32), nullable=False), sa.Column("response_summary", sa.JSON(), nullable=False), sa.Column("evidence_ids", sa.JSON(), nullable=False), sa.Column("cached_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("expires_at", sa.DateTime(timezone=True)), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    op.create_index("ix_search_cache_cache_key", "search_cache", ["cache_key"])
    op.create_index("ix_search_cache_query_hash", "search_cache", ["query_hash"])
    op.create_index("ix_search_cache_mode", "search_cache", ["mode"])
    op.create_table("search_documents", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("url_hash", sa.String(64), nullable=False, unique=True), sa.Column("url_masked", sa.String(1024), nullable=False), sa.Column("title", sa.String(512), nullable=False), sa.Column("source_name", sa.String(256), nullable=False), sa.Column("content_hash", sa.String(64), nullable=False), sa.Column("content_preview", sa.String(512), nullable=False), sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("published_at", sa.DateTime(timezone=True)), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    op.create_index("ix_search_documents_url_hash", "search_documents", ["url_hash"])
    op.create_index("ix_search_documents_source_name", "search_documents", ["source_name"])
    op.create_index("ix_search_documents_content_hash", "search_documents", ["content_hash"])
    op.create_table("search_evidence", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("title", sa.String(512), nullable=False), sa.Column("url_hash", sa.String(64), nullable=False), sa.Column("url_masked", sa.String(1024), nullable=False), sa.Column("source_name", sa.String(256), nullable=False), sa.Column("published_at", sa.DateTime(timezone=True)), sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("snippet", sa.String(1024), nullable=False), sa.Column("content_hash", sa.String(64), nullable=False), sa.Column("credibility_score", sa.Float(), nullable=False), sa.Column("freshness_score", sa.Float(), nullable=False), sa.Column("relevance_score", sa.Float(), nullable=False), sa.Column("quality_score", sa.Float(), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    for column in ("url_hash", "source_name", "content_hash"):
        op.create_index(f"ix_search_evidence_{column}", "search_evidence", [column])
    op.create_table("search_sources", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("name", sa.String(256), nullable=False, unique=True), sa.Column("source_type", sa.String(32), nullable=False), sa.Column("url_masked", sa.String(1024), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False), sa.Column("secret_ref", sa.String(256)), sa.Column("schedule_config", sa.JSON(), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False))
    op.create_index("ix_search_sources_name", "search_sources", ["name"])
    op.create_index("ix_search_sources_source_type", "search_sources", ["source_type"])
    op.create_index("ix_search_sources_enabled", "search_sources", ["enabled"])
    op.create_table("search_crawl_tasks", sa.Column("id", sa.Uuid(), primary_key=True), sa.Column("source_id", sa.Uuid()), sa.Column("mode", sa.String(32), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("scheduled_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("started_at", sa.DateTime(timezone=True)), sa.Column("finished_at", sa.DateTime(timezone=True)), sa.Column("last_error", sa.String(512)), sa.Column("result_summary", sa.JSON(), nullable=False), sa.Column("metadata", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False), sa.ForeignKeyConstraint(["source_id"], ["search_sources.id"]))
    for column in ("source_id", "mode", "status"):
        op.create_index(f"ix_search_crawl_tasks_{column}", "search_crawl_tasks", [column])


def downgrade() -> None:
    op.drop_table("search_crawl_tasks")
    op.drop_table("search_sources")
    op.drop_table("search_evidence")
    op.drop_table("search_documents")
    op.drop_table("search_cache")