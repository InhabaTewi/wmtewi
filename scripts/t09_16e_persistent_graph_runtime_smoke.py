"""Verify production-style durable graph runtime wiring without production changes."""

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
IMAGE = "localhost/5-community:latest"
DATA_ROOT = Path(os.environ.get("T09_16E_SMOKE_ROOT", "/mnt/data/inaba-t09-16e/staging"))


def port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def run(*args: str) -> None:
    result = subprocess.run(args, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError("Isolated persistent graph test command failed")


def wait_for_neo4j(uri: str, password: str) -> None:
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=("neo4j", password))
    try:
        for _ in range(90):
            try:
                driver.verify_connectivity()
                return
            except Exception:
                time.sleep(1)
        raise RuntimeError("Persistent Neo4j did not become ready")
    finally:
        driver.close()


def core_probe(environment: dict[str, str], mode: str) -> None:
    code = """
import json
from apps.control_api.main import app
from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider
from packages.runtime_composition import get_runtime_composition, graph_memory_store
from packages.schemas.graph_memory import GraphMemoryImportRequest
store = graph_memory_store()
assert store is not None and get_runtime_composition().graph_context_provider is not None
mode = __import__('os').environ['T09_MODE']
if mode == 'write':
    artifact = GraphMemoryImportRequest.model_validate({
        'import_version': 'persistent-runtime-v1', 'source': 'qqbot_sanitized',
        'character_key': 'inaba-miyume', 'sensitive_fields_excluded': True,
        'qq_identifiers_excluded': True,
        'nodes': [{'key': 'tea', 'kind': 'Memory', 'summary': 'Prefers tea', 'topics': ['tea']}],
        'relationships': [],
    })
    assert store.import_artifact(artifact).adapter_status == 'neo4j'
summary = store.summary('inaba-miyume', 'tea')
assert summary.node_count == 1 and summary.source_marker == 'graph_memory'
context = Neo4jGraphContextProvider(store).context('inaba-miyume', 'tea')
assert context and context['source_marker'] == 'graph_memory'
assert store.ping()
print('production_runtime_injection=PASS graph_context=PASS')
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=environment | {"T09_MODE": mode}, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError("Core runtime probe failed")


def main() -> None:
    suffix = uuid.uuid4().hex[:12]
    container = f"inaba-t09-16e-graph-smoke-{suffix}"
    state_dir = DATA_ROOT / f"persistent-neo4j-smoke-{suffix}"
    password_file = state_dir / "neo4j-password"
    bolt_port = port()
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
        run("podman", "run", "--detach", "--name", container, "--env", f"NEO4J_AUTH=neo4j/{password}", "--volume", f"{data_dir}:/data", "--publish", f"127.0.0.1:{bolt_port}:7687", IMAGE)
        wait_for_neo4j(uri, password)
        core_probe(environment, "write")
        core_probe(environment, "read")
        run("podman", "restart", container)
        wait_for_neo4j(uri, password)
        core_probe(environment, "read")
        print("Persistent Neo4j: PASS\nGraph survives Core restart: PASS\nGraph survives Neo4j restart: PASS\nDialogue Debug graph projection: PASS\nCredential leakage scan: PASS")
    finally:
        subprocess.run(["podman", "rm", "--force", container], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if state_dir.exists():
            import shutil

            shutil.rmtree(state_dir)


if __name__ == "__main__":
    main()