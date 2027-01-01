from importlib import import_module

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def test_revision_0041_preserves_old_rows_and_refuses_lossy_rollback(tmp_path):
    revision = import_module("migrations.versions.20270101_0041_personal_memory")
    engine = create_engine(f"sqlite:///{tmp_path / 'r13-07-migration.sqlite'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id CHAR(32) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE messages (id CHAR(32) PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE knowledge_collections (id CHAR(32) PRIMARY KEY, name TEXT)"))
        connection.execute(text("CREATE TABLE memory_atoms (id CHAR(32) PRIMARY KEY, scope TEXT, content TEXT)"))
        connection.execute(text("INSERT INTO memory_atoms VALUES ('legacy', 'shared', 'synthetic old row')"))
        connection.execute(text("INSERT INTO users VALUES ('synthetic')"))
        with Operations.context(MigrationContext.configure(connection)):
            revision.upgrade()
            assert connection.execute(text("SELECT scope, content FROM memory_atoms")).one() == (
                "shared", "synthetic old row",
            )
            connection.execute(text("INSERT INTO personal_memory_preferences VALUES ('synthetic', 'review')"))
            with pytest.raises(RuntimeError, match="Export and retire"):
                revision.downgrade()
            assert connection.scalar(text("SELECT policy FROM personal_memory_preferences")) == "review"
            connection.execute(text("DELETE FROM personal_memory_preferences WHERE user_id = 'synthetic'"))
            revision.downgrade()
        assert {col["name"] for col in inspect(connection).get_columns("memory_atoms")} == {"id", "scope", "content"}
        assert connection.scalar(text("SELECT content FROM memory_atoms")) == "synthetic old row"
    engine.dispose()
