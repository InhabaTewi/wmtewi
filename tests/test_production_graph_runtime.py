from types import SimpleNamespace

import pytest

from packages.production_graph_runtime import configure_production_graph_runtime
from packages.runtime_composition import configure_runtime_composition, get_runtime_composition


def _settings(password_file, backend: str = "neo4j"):
    return SimpleNamespace(
        graph_memory_backend=backend,
        graph_neo4j_uri="bolt://127.0.0.1:17687",
        graph_neo4j_user="neo4j",
        graph_neo4j_password_file=password_file,
        graph_neo4j_database="neo4j",
    )


def test_production_graph_runtime_leaves_default_composition_unchanged(tmp_path) -> None:
    configure_runtime_composition()
    try:
        assert configure_production_graph_runtime(_settings(tmp_path / "unused", "in_memory")) is None
        assert get_runtime_composition().graph_memory_store is None
    finally:
        configure_runtime_composition()


def test_production_graph_runtime_injects_configured_neo4j_repository(tmp_path) -> None:
    password_file = tmp_path / "graph-password"
    password_file.write_text("test-password", encoding="utf-8")
    password_file.chmod(0o600)
    calls: dict[str, object] = {}

    class Driver:
        def close(self) -> None:
            return None

    def driver_factory(uri: str, auth: tuple[str, str]) -> Driver:
        calls["uri"] = uri
        calls["auth"] = auth
        return Driver()

    try:
        repository = configure_production_graph_runtime(_settings(password_file), driver_factory)
        assert repository is not None
        assert get_runtime_composition().graph_memory_store is repository
        assert get_runtime_composition().graph_context_provider is not None
        assert calls["uri"] == "bolt://127.0.0.1:17687"
    finally:
        configure_runtime_composition()


def test_production_graph_runtime_rejects_non_private_password_file(tmp_path) -> None:
    password_file = tmp_path / "graph-password"
    password_file.write_text("test-password", encoding="utf-8")
    password_file.chmod(0o644)
    with pytest.raises(RuntimeError, match="root-only"):
        configure_production_graph_runtime(_settings(password_file))