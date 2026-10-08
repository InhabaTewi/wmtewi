"""Explicit opt-in runtime wiring for durable production graph memory."""

from pathlib import Path
from stat import S_IMODE
from typing import Any, Callable

from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider, Neo4jGraphMemoryRepository
from packages.persistence.config import Settings, settings
from packages.runtime_composition import AppRuntimeComposition, configure_runtime_composition


def _read_password(path: Path) -> str:
    try:
        mode = S_IMODE(path.stat().st_mode)
    except OSError as exc:
        raise RuntimeError("Graph password file is unavailable") from exc
    if not path.is_file() or mode & 0o077:
        raise RuntimeError("Graph password file must be root-only")
    password = path.read_text(encoding="utf-8").strip()
    if not password:
        raise RuntimeError("Graph password file is empty")
    return password


def configure_production_graph_runtime(
    configured_settings: Settings = settings,
    driver_factory: Callable[..., Any] | None = None,
) -> Neo4jGraphMemoryRepository | None:
    """Install durable graph dependencies only when explicitly configured."""

    if configured_settings.graph_memory_backend != "neo4j":
        return None
    if (
        not configured_settings.graph_neo4j_uri
        or not configured_settings.graph_neo4j_user
        or configured_settings.graph_neo4j_password_file is None
    ):
        raise RuntimeError("Neo4j graph backend requires URI, user, and password file")

    password = _read_password(configured_settings.graph_neo4j_password_file)
    if driver_factory is None:
        from neo4j import GraphDatabase

        driver_factory = GraphDatabase.driver
    driver = driver_factory(
        configured_settings.graph_neo4j_uri,
        auth=(configured_settings.graph_neo4j_user, password),
    )
    repository = Neo4jGraphMemoryRepository(driver, configured_settings.graph_neo4j_database)
    configure_runtime_composition(
        AppRuntimeComposition(
            graph_context_provider=Neo4jGraphContextProvider(repository),
            graph_memory_store=repository,
        )
    )
    return repository