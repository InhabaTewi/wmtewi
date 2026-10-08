"""Rehearse the sanitized T09-17 graph artifact against disposable persistent Neo4j."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
IMAGE = "localhost/5-community:latest"
DATA_ROOT = Path(os.environ.get("T09_17_REHEARSAL_ROOT", "/mnt/data/inaba-t09-16e/staging"))


def _port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _run(*args: str) -> None:
    result = subprocess.run(args, check=False, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("isolated graph rehearsal command failed")


def _wait(uri: str, password: str) -> None:
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=("neo4j", password))
    try:
        for _ in range(90):
            try:
                driver.verify_connectivity()
                return
            except Exception:
                time.sleep(1)
        raise RuntimeError("isolated Neo4j was not ready")
    finally:
        driver.close()


def _core_probe(environment: dict[str, str]) -> None:
    code = """
from apps.control_api.main import app
from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider
from packages.runtime_composition import get_runtime_composition, graph_memory_store
store = graph_memory_store()
assert store is not None and get_runtime_composition().graph_context_provider is not None
summary = store.summary('inaba-miyume', 'legacy')
assert summary.node_count >= 2 and summary.source_marker == 'graph_memory'
context = Neo4jGraphContextProvider(store).context('inaba-miyume', 'legacy')
assert context and context['source_marker'] == 'graph_memory'
print('core_graph_context=PASS')
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=environment, check=False, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("isolated Core graph context probe failed")


def _artifact_path() -> Path:
    configured = os.environ.get("T09_17_ARTIFACT_ROOT")
    if configured:
        return Path(configured) / "graph_memory.json"
    candidates = sorted((Path("/mnt/data/inaba-t09-16e/export/t09-17")).glob("*/graph_memory.json"))
    if not candidates:
        raise RuntimeError("T09-17 graph artifact is unavailable")
    return candidates[-1]


def main() -> None:
    from neo4j import GraphDatabase

    from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider, Neo4jGraphMemoryRepository
    from packages.schemas.graph_memory import GraphMemoryImportRequest

    artifact = GraphMemoryImportRequest.model_validate(json.loads(_artifact_path().read_text(encoding="utf-8")))
    suffix = uuid.uuid4().hex[:12]
    container = f"inaba-t09-17-graph-{suffix}"
    state_dir = DATA_ROOT / f"legacy-graph-{suffix}"
    password_file = state_dir / "neo4j-password"
    bolt_port = _port()
    password = secrets.token_urlsafe(24)
    uri = f"bolt://127.0.0.1:{bolt_port}"
    state_dir.mkdir(parents=True, mode=0o700)
    data_dir = state_dir / "data"
    data_dir.mkdir(mode=0o700)
    os.chown(data_dir, 7474, 7474)
    password_file.write_text(password, encoding="utf-8")
    password_file.chmod(0o600)
    environment = os.environ | {
        "APP_ENV": "test",
        "GRAPH_MEMORY_BACKEND": "neo4j",
        "GRAPH_NEO4J_URI": uri,
        "GRAPH_NEO4J_USER": "neo4j",
        "GRAPH_NEO4J_PASSWORD_FILE": str(password_file),
        "GRAPH_NEO4J_DATABASE": "neo4j",
        "QQ_OUTBOUND_ENABLED": "false",
    }
    try:
        _run("podman", "run", "--detach", "--name", container, "--env", f"NEO4J_AUTH=neo4j/{password}", "--volume", f"{data_dir}:/data", "--publish", f"127.0.0.1:{bolt_port}:7687", IMAGE)
        _wait(uri, password)
        driver = GraphDatabase.driver(uri, auth=("neo4j", password))
        repository = Neo4jGraphMemoryRepository(driver)
        try:
            summary = repository.import_artifact(artifact)
            assert summary.node_count == len(artifact.nodes)
            context = Neo4jGraphContextProvider(repository).context("inaba-miyume", "legacy")
            assert context and context["source_marker"] == "graph_memory"
        finally:
            driver.close()
        _core_probe(environment)
        _core_probe(environment)
        _run("podman", "restart", container)
        _wait(uri, password)
        _core_probe(environment)
        print("Legacy graph import: PASS\nDialogue Debug graph context: PASS\nCore restart persistence: PASS\nNeo4j restart persistence: PASS\nProduction changed: NO")
    finally:
        subprocess.run(["podman", "rm", "--force", container], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if state_dir.exists():
            import shutil

            shutil.rmtree(state_dir)


if __name__ == "__main__":
    main()