import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from packages.persistence.models import (
    Base, ExternalDataGrant, ExternalModelCall, ManagedModel, ManagedProvider, ModelRoutingPreference,
    QQBindingAttempt, QQBindingChallenge, QQEventTrace, QQGroupPolicy, QQIdentityBinding, QQInboundBuffer,
    QQRuntimePolicy, User,
)
from packages.schemas.model_routing import RoutingOptions


NEW_TABLES = {model.__tablename__ for model in (
    ExternalDataGrant, ExternalModelCall, ManagedModel, ManagedProvider, ModelRoutingPreference,
    QQBindingAttempt, QQBindingChallenge, QQIdentityBinding, QQRuntimePolicy,
    QQGroupPolicy, QQEventTrace, QQInboundBuffer,
)}
QQ_EVENT_COLUMNS = {
    "bot_id", "message_type", "group_id", "outbound_target", "delivery_attempted_at", "failure_category",
    "outbound_message_id", "trigger_reason", "model_provider",
}


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
def test_routing_migration_preserves_existing_users_and_guards_downgrade(tmp_path, backend):
    if backend == "sqlite":
        url = f"sqlite:///{tmp_path / 'migration.db'}"
    else:
        url = os.getenv("WMTEWI_TEST_EMPTY_POSTGRES_URL")
        if not url:
            pytest.skip("Requires an explicitly designated empty disposable PostgreSQL database")
    engine = create_engine(url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    with engine.connect() as connection:
        if inspect(connection).get_table_names():
            pytest.fail("Migration test requires an empty disposable database")
        connection.rollback()
        config.attributes["connection"] = connection
        if backend == "sqlite":
            # The historical bootstrap uses PostgreSQL-only CREATE EXTENSION.
            Base.metadata.create_all(connection, tables=[
                table for table in Base.metadata.sorted_tables if table.name not in NEW_TABLES
            ])
            with Operations.context(MigrationContext.configure(connection)) as operations:
                with operations.batch_alter_table("channel_events") as batch:
                    batch.drop_index("ix_channel_events_bot_id")
                    batch.drop_index("ix_channel_events_group_id")
                    batch.drop_index("ix_channel_events_outbound_message_id")
                    for column in QQ_EVENT_COLUMNS:
                        batch.drop_column(column)
            connection.commit()
            command.stamp(config, "20270102_0042")
        else:
            command.upgrade(config, "20270102_0042")

        with Session(connection) as session:
            user = User(display_name="Synthetic pre-upgrade account")
            session.add(user)
            session.flush()
            owner = user.id
            session.commit()
        command.upgrade(config, "head")
        command.upgrade(config, "head")
        assert NEW_TABLES.issubset(inspect(connection).get_table_names())
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "20270105_0045"
        connection.rollback()

        with Session(connection) as session:
            assert session.get(User, owner).display_name == "Synthetic pre-upgrade account"
            assert RoutingOptions().mode == "LOCAL_ONLY"
            assert session.query(ManagedProvider).count() == 0
            session.add(ManagedProvider(id="dummy", config={}))
            session.commit()
        connection.execute(text(
            "INSERT INTO qq_inbound_buffer (raw_event_id, batch_key, bot_id, message_id, payload, state) "
            "VALUES ('synthetic-buffered', 'bot|private:1', 'bot', '1', '{}', 'BUFFERED')"
        ))
        connection.commit()
        with pytest.raises(RuntimeError, match="Drain buffered QQ messages"):
            command.downgrade(config, "20270104_0044")
        connection.rollback()
        connection.execute(text("UPDATE qq_inbound_buffer SET state = 'CONSUMED'"))
        connection.commit()
        with pytest.raises(RuntimeError, match="Export and archive"):
            command.downgrade(config, "20270102_0042")
        connection.rollback()
        with Session(connection) as session:
            assert session.get(ManagedProvider, "dummy") is not None
            session.delete(session.get(ManagedProvider, "dummy"))
            session.commit()
        command.downgrade(config, "20270102_0042")
        assert NEW_TABLES.isdisjoint(inspect(connection).get_table_names())
        connection.rollback()
        command.upgrade(config, "head")
        with Session(connection) as session:
            assert session.get(User, owner).display_name == "Synthetic pre-upgrade account"
    engine.dispose()
