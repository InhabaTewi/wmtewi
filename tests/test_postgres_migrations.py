import os
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from packages.persistence.config import DEFAULT_EMBEDDING_DIMENSION
from packages.persistence.models import Base


INTEGRATION_URL_ENV = "POSTGRES_INTEGRATION_URL"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TABLES = {
    "persona_versions",
    "sessions",
    "messages",
    "memory_atoms",
    "knowledge_documents",
    "knowledge_chunks",
    "knowledge_embeddings",
    "interaction_traces",
    "worker_nodes",
    "inference_jobs",
    "users",
    "auth_sessions",
    "channel_events",
    "oauth_accounts",
}
VECTOR_INDEX_NAME = "ix_knowledge_embeddings_embedding_hnsw_cosine"
WORKER_COLUMNS = {
    "worker_id",
    "last_seen_at",
    "gpu_name",
    "gpu_count",
    "vram_total_mb",
    "vram_used_mb",
    "vram_free_mb",
    "loaded_model",
    "model_version",
    "model_alias",
}


def current_alembic_head() -> str:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1
    return heads[0]


@pytest.fixture
def postgres_url() -> str:
    url = os.environ.get(INTEGRATION_URL_ENV)
    if not url:
        pytest.skip(f"set {INTEGRATION_URL_ENV} to run PostgreSQL migration integration tests")
    if not url.startswith("postgresql+") or "test" not in url.lower():
        pytest.fail(f"{INTEGRATION_URL_ENV} must target a dedicated PostgreSQL test database")
    return url


def run_alembic(command: str, revision: str, postgres_url: str) -> None:
    environment = os.environ | {"APP_ENV": "test", "DATABASE_URL": postgres_url}
    subprocess.run(
        [sys.executable, "-m", "alembic", command, revision],
        cwd=PROJECT_ROOT,
        env=environment,
        check=True,
    )


def assert_postgres_schema(postgres_url: str) -> None:
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == current_alembic_head()
            assert EXPECTED_TABLES <= set(inspect(connection).get_table_names())
            assert WORKER_COLUMNS <= {column["name"] for column in inspect(connection).get_columns("worker_nodes")}
            session_columns = {column["name"] for column in inspect(connection).get_columns("sessions")}
            assert {"owner_user_id", "channel_user_key", "title"} <= session_columns
            assert "is_admin" in {column["name"] for column in inspect(connection).get_columns("users")}
            channel_event_columns = {column["name"] for column in inspect(connection).get_columns("channel_events")}
            assert {
                "raw_event_id", "channel_user_key", "channel_session_key", "user_id", "chat_session_id", "status",
                "outbound_status", "outbound_sent_at", "outbound_error_code",
            } <= channel_event_columns
            embedding_type = connection.scalar(
                text(
                    "SELECT format_type(a.atttypid, a.atttypmod) "
                    "FROM pg_attribute a "
                    "JOIN pg_class c ON c.oid = a.attrelid "
                    "WHERE c.relname = 'knowledge_embeddings' AND a.attname = 'embedding'"
                )
            )
            assert embedding_type == f"vector({DEFAULT_EMBEDDING_DIMENSION})"
            index_definition = connection.scalar(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :index_name"),
                {"index_name": VECTOR_INDEX_NAME},
            )
            assert index_definition is not None
            assert "USING hnsw" in index_definition
            assert "vector_cosine_ops" in index_definition
            metadata_tables = {table.name for table in Base.metadata.sorted_tables}
            assert metadata_tables <= set(inspect(connection).get_table_names())
    finally:
        engine.dispose()


def test_postgres_alembic_schema_is_repeatable(postgres_url: str) -> None:
    run_alembic("downgrade", "base", postgres_url)
    run_alembic("upgrade", "head", postgres_url)
    assert_postgres_schema(postgres_url)

    run_alembic("downgrade", "20261002_0009", postgres_url)
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261002_0009"
            columns = {column["name"] for column in inspect(connection).get_columns("channel_events")}
            assert "outbound_status" not in columns
    finally:
        engine.dispose()
    run_alembic("upgrade", "head", postgres_url)
    assert_postgres_schema(postgres_url)

    run_alembic("downgrade", "20261002_0008", postgres_url)
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261002_0008"
            assert "channel_events" not in set(inspect(connection).get_table_names())
    finally:
        engine.dispose()
    run_alembic("upgrade", "head", postgres_url)
    assert_postgres_schema(postgres_url)

    run_alembic("downgrade", "20261002_0007", postgres_url)
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20261002_0007"
            assert "is_admin" not in {column["name"] for column in inspect(connection).get_columns("users")}
    finally:
        engine.dispose()
    run_alembic("upgrade", "head", postgres_url)
    assert_postgres_schema(postgres_url)

    run_alembic("downgrade", "20260925_0006", postgres_url)
    engine = create_engine(postgres_url)
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20260925_0006"
            assert "users" not in set(inspect(connection).get_table_names())
            assert "owner_user_id" not in {column["name"] for column in inspect(connection).get_columns("sessions")}
    finally:
        engine.dispose()
    run_alembic("upgrade", "head", postgres_url)
    assert_postgres_schema(postgres_url)