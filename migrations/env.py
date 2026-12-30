from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import Connection

from migrations.knowledge_downgrade import with_knowledge_downgrade_preflight
from packages.persistence.config import settings
from packages.persistence.models import Base

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True)
    migration_function = with_knowledge_downgrade_preflight(context.get_context().opts["fn"])
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True, fn=migration_function)
    with context.begin_transaction():
        context.run_migrations()


def run_connection_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    migration_function = with_knowledge_downgrade_preflight(context.get_context().opts["fn"])
    context.configure(connection=connection, target_metadata=target_metadata, fn=migration_function)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    supplied = config.attributes.get("connection")
    if supplied is not None:
        if not isinstance(supplied, Connection):
            raise TypeError("Alembic connection attribute must be a SQLAlchemy Connection")
        run_connection_migrations(supplied)
        return
    connectable = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        run_connection_migrations(connection)
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
