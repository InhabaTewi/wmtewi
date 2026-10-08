"""Run a local-only disposable database lifecycle check for T09-16D BE2A2."""

import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from sqlalchemy import create_engine, inspect, text


ROOT = Path(__file__).resolve().parents[1]
POSTGRES_IMAGE = "localhost/pg17:latest"
NEO4J_IMAGE = "localhost/5-community:latest"
HEAD = "20261008_0018"
NEO4J_READINESS_TIMEOUT_SECONDS = 180
NEO4J_READINESS_INTERVAL_SECONDS = 2


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, capture_output=True, text=True, **kwargs)


def port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_postgres(name: str) -> None:
    for _ in range(100):
        if subprocess.run(["podman", "exec", name, "pg_isready"], capture_output=True).returncode == 0:
            return
    raise RuntimeError("disposable PostgreSQL did not become ready")


def neo4j_state(name: str) -> tuple[bool, int]:
    result = run("podman", "inspect", "--format", "{{.State.Running}} {{.State.ExitCode}}", name)
    running, exit_code = result.stdout.strip().split()
    return running == "true", int(exit_code)


def redact(value: str) -> str:
    return re.sub(r"(?i)(password|auth|token|secret)=?[^\s,]+", r"\1=<redacted>", value)


def neo4j_failure_diagnostics(name: str, bolt_port: int, attempts: int) -> None:
    running, exit_code = neo4j_state(name)
    image_id = run("podman", "image", "inspect", NEO4J_IMAGE, "--format", "{{.Id}}")
    logs = subprocess.run(["podman", "logs", "--tail", "40", name], capture_output=True, text=True)
    print(f"Neo4j image: {NEO4J_IMAGE} id={image_id.stdout.strip()}")
    print(f"Neo4j mapped loopback Bolt port: {bolt_port}")
    print(f"Neo4j readiness attempts: {attempts}")
    print(f"Neo4j readiness timeout seconds: {NEO4J_READINESS_TIMEOUT_SECONDS}")
    print(f"Neo4j container running: {running}")
    print(f"Neo4j container exit status: {exit_code}")
    print("Neo4j redacted logs:")
    print(redact(logs.stdout + logs.stderr).strip() or "<none>")


def wait_neo4j(name: str, bolt_port: int, password: str) -> None:
    from neo4j import GraphDatabase

    attempts = NEO4J_READINESS_TIMEOUT_SECONDS // NEO4J_READINESS_INTERVAL_SECONDS
    driver = GraphDatabase.driver(f"bolt://127.0.0.1:{bolt_port}", auth=("neo4j", password))
    try:
        for attempt in range(1, attempts + 1):
            running, _ = neo4j_state(name)
            if not running:
                neo4j_failure_diagnostics(name, bolt_port, attempt)
                raise RuntimeError("disposable Neo4j container exited during startup")
            try:
                with socket.create_connection(("127.0.0.1", bolt_port), timeout=1):
                    driver.verify_connectivity()
                    with driver.session() as session:
                        assert session.run("RETURN 1 AS value").single()["value"] == 1
                    print(f"Neo4j readiness attempts: {attempt}")
                    print(f"Neo4j readiness timeout seconds: {NEO4J_READINESS_TIMEOUT_SECONDS}")
                    return
            except (OSError, Exception):
                if attempt < attempts:
                    time.sleep(NEO4J_READINESS_INTERVAL_SECONDS)
        neo4j_failure_diagnostics(name, bolt_port, attempts)
        raise RuntimeError("disposable Neo4j did not become ready")
    finally:
        driver.close()


def main() -> None:
    suffix = uuid.uuid4().hex[:12]
    postgres = f"inaba-be2a2-pg-{suffix}"
    neo4j = f"inaba-be2a2-neo4j-{suffix}"
    postgres_port, neo4j_port = port(), port()
    password_file_descriptor, password_file_name = tempfile.mkstemp(prefix="inaba-be2a2-neo4j-")
    password_file = Path(password_file_name)
    password = secrets.token_urlsafe(24)
    with os.fdopen(password_file_descriptor, "w") as file_handle:
        file_handle.write(password)
    os.chmod(password_file, 0o600)
    ok = False
    try:
        run("podman", "run", "--detach", "--rm", "--name", postgres, "--env", "POSTGRES_USER=candidate", "--env", "POSTGRES_PASSWORD=candidate", "--env", "POSTGRES_DB=candidate", "--publish", f"127.0.0.1:{postgres_port}:5432", POSTGRES_IMAGE)
        wait_postgres(postgres)
        database_url = f"postgresql+psycopg://candidate:candidate@127.0.0.1:{postgres_port}/candidate"
        env = os.environ | {"DATABASE_URL": database_url, "APP_ENV": "test"}
        run(sys.executable, "-m", "alembic", "upgrade", "head", cwd=ROOT, env=env)
        engine = create_engine(database_url)
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
            tables = set(inspect(connection).get_table_names())
            assert {"users", "admin_operation_audit_events", "fixed_qa_sets", "fixed_qa_entries"} <= tables
        engine.dispose()
        run("podman", "run", "--detach", "--rm", "--name", neo4j, "--env", f"NEO4J_AUTH=neo4j/{password}", "--env", "NEO4J_server_default__listen__address=0.0.0.0", "--env", "NEO4J_server_bolt_listen__address=:7687", "--env", "NEO4J_server_http_listen__address=:7474", "--publish", f"127.0.0.1:{neo4j_port}:7687", NEO4J_IMAGE)
        wait_neo4j(neo4j, neo4j_port, password)
        ok = True
        print("Disposable Postgres: PASS\npgvector: PASS\nAlembic migration: PASS\nAlembic head: 20261008_0018\nKey tables: PASS\nDisposable Neo4j: PASS\nNeo4j driver connect: PASS\nNeo4j RETURN 1: PASS")
    finally:
        failures = []
        for name in (postgres, neo4j):
            result = subprocess.run(["podman", "rm", "--force", name], capture_output=True)
            if result.returncode not in (0, 1):
                failures.append(name)
        password_file.unlink(missing_ok=True)
        if failures or password_file.exists():
            raise RuntimeError("disposable cleanup failed")
        print("Cleanup: PASS")
    if not ok:
        raise RuntimeError("lifecycle validation failed")


if __name__ == "__main__":
    main()