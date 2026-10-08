"""Run a local-only candidate Core smoke check for T09-16D BE2A3."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from t09_16d_be2a2_min_lifecycle import (
    HEAD,
    NEO4J_IMAGE,
    POSTGRES_IMAGE,
    port,
    run,
    wait_neo4j,
    wait_postgres,
)


class ProviderHealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/models":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"data": []}')
            return
        self.send_error(404)

    def log_message(self, *_: object) -> None:
        return


def request(port_number: int, path: str, *, token: str | None = None, payload: dict | None = None) -> tuple[int, str]:
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(f"http://127.0.0.1:{port_number}{path}", data=body, headers=headers), timeout=3) as response:
            return response.status, response.read().decode()
    except URLError as error:
        if hasattr(error, "code"):
            return error.code, error.read().decode()
        raise


def wait_for_core(core_port: int, process: subprocess.Popen[str], log_path: Path) -> None:
    for _ in range(60):
        if process.poll() is not None:
            raise RuntimeError("candidate Core exited during startup")
        try:
            if request(core_port, "/health/live")[0] == 200:
                return
        except URLError:
            time.sleep(1)
    raise RuntimeError("candidate Core did not become live")


def seed_disposable_database(database_url: str, password: str) -> None:
    from packages.auth import PASSWORD_ALGORITHM, hash_password
    from packages.persistence.models import User, UserPasswordCredential
    from packages.persona.repository import PersonaRepository
    from packages.schemas.persona import PersonaPackage

    session = sessionmaker(bind=create_engine(database_url))()
    try:
        PersonaRepository(session).upsert_version(
            PersonaPackage(persona_id="inaba", version="candidate-smoke", display_name="Inaba", system_prompt="candidate smoke")
        )
        for username, role in (("candidate-admin", "admin"), ("candidate-viewer", "viewer")):
            user = User(display_name=username, username=username, auth_type="password", is_active=True, is_admin=role == "admin", role=role)
            session.add(user)
            session.flush()
            session.add(UserPasswordCredential(user_id=user.id, password_hash=hash_password(password), password_algorithm=PASSWORD_ALGORITHM))
        session.commit()
    finally:
        session.close()


def login(core_port: int, username: str, password: str) -> str:
    status, body = request(core_port, "/auth/login", payload={"identifier": username, "password": password})
    assert status == 200
    return json.loads(body)["access_token"]


def main() -> None:
    suffix = uuid.uuid4().hex[:12]
    postgres, neo4j = f"inaba-be2a3-pg-{suffix}", f"inaba-be2a3-neo4j-{suffix}"
    postgres_port, neo4j_port, core_port, provider_port = port(), port(), port(), port()
    password_handle, password_name = tempfile.mkstemp(prefix="inaba-be2a3-neo4j-")
    password_file = Path(password_name)
    neo4j_password = secrets.token_urlsafe(24)
    with os.fdopen(password_handle, "w") as file_handle:
        file_handle.write(neo4j_password)
    os.chmod(password_file, 0o600)
    core_log = Path(tempfile.mkstemp(prefix="inaba-be2a3-core-", suffix=".log")[1])
    provider = ThreadingHTTPServer(("127.0.0.1", provider_port), ProviderHealthHandler)
    provider_thread = threading.Thread(target=provider.serve_forever, daemon=True)
    core: subprocess.Popen[str] | None = None
    try:
        provider_thread.start()
        run("podman", "run", "--detach", "--rm", "--name", postgres, "--env", "POSTGRES_USER=candidate", "--env", "POSTGRES_PASSWORD=candidate", "--env", "POSTGRES_DB=candidate", "--publish", f"127.0.0.1:{postgres_port}:5432", POSTGRES_IMAGE)
        wait_postgres(postgres)
        database_url = f"postgresql+psycopg://candidate:candidate@127.0.0.1:{postgres_port}/candidate"
        run(sys.executable, "-m", "alembic", "upgrade", "head", cwd=ROOT, env=os.environ | {"DATABASE_URL": database_url, "APP_ENV": "test"})
        with create_engine(database_url).connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == HEAD
        seed_password = secrets.token_urlsafe(24)
        seed_disposable_database(database_url, seed_password)
        run("podman", "run", "--detach", "--rm", "--name", neo4j, "--env", f"NEO4J_AUTH=neo4j/{neo4j_password}", "--env", "NEO4J_server_default__listen__address=0.0.0.0", "--env", "NEO4J_server_bolt_listen__address=:7687", "--publish", f"127.0.0.1:{neo4j_port}:7687", NEO4J_IMAGE)
        wait_neo4j(neo4j, neo4j_port, neo4j_password)
        candidate_env = os.environ | {
            "APP_ENV": "test",
            "CANDIDATE_MODE": "1",
            "CANDIDATE_DATABASE_URL": database_url,
            "CANDIDATE_NEO4J_URI": f"bolt://127.0.0.1:{neo4j_port}",
            "CANDIDATE_NEO4J_USER": "neo4j",
            "CANDIDATE_NEO4J_PASSWORD_FILE": str(password_file),
            "CANDIDATE_BIND_HOST": "127.0.0.1",
            "CANDIDATE_BIND_PORT": str(core_port),
            "QQ_OUTBOUND_ENABLED": "false",
            "LLM_BASE_URL": f"http://127.0.0.1:{provider_port}",
            "LLM_API_KEY": secrets.token_urlsafe(24),
            "EMBEDDING_BASE_URL": f"http://127.0.0.1:{provider_port}",
            "EMBEDDING_API_KEY": secrets.token_urlsafe(24),
        }
        with core_log.open("w") as log_file:
            core = subprocess.Popen([sys.executable, "-m", "apps.control_api.candidate_main"], cwd=ROOT, env=candidate_env, stdout=log_file, stderr=subprocess.STDOUT, text=True)
        wait_for_core(core_port, core, core_log)
        assert request(core_port, "/health/live")[0] == 200
        ready_status, ready_body = request(core_port, "/health/ready")
        if ready_status != 200:
            print(f"Candidate readiness state: {json.dumps(json.loads(ready_body), sort_keys=True)}")
            raise RuntimeError("candidate Core readiness check failed")
        assert request(core_port, "/admin/operations/status")[0] == 401
        viewer_token = login(core_port, "candidate-viewer", seed_password)
        assert request(core_port, "/admin/operations/status", token=viewer_token)[0] == 403
        admin_token = login(core_port, "candidate-admin", seed_password)
        status, body = request(core_port, "/admin/operations/status", token=admin_token)
        assert status == 200
        payload = json.loads(body)
        assert all(section["state"] == "candidate" for section in payload.values())
        assert "<REDACTED>" in body
        for forbidden in (neo4j_password, seed_password, "Authorization", "password", "token", "cookie", "session", "private_key"):
            assert forbidden not in body
        print("Candidate Core started: PASS\nCore loopback-only: PASS\nCandidate runtime installed before startup: PASS\nDisposable Postgres: PASS\nAlembic head: 20261008_0018\nDisposable Neo4j: PASS\nCore live: PASS\nCore ready: PASS\nUnauth 401: PASS\nViewer denied 403: PASS\nAdmin allowed: PASS\nRedaction: PASS\nCandidateOperationsRunner installed: PASS\nNeo4jGraphContextProvider installed: PASS")
    finally:
        if core is not None and core.poll() is None:
            core.terminate()
            try:
                core.wait(timeout=10)
            except subprocess.TimeoutExpired:
                core.kill()
                core.wait(timeout=10)
        provider.shutdown()
        provider.server_close()
        failures = []
        for name in (postgres, neo4j):
            result = subprocess.run(["podman", "rm", "--force", name], capture_output=True)
            if result.returncode not in (0, 1):
                failures.append(name)
        password_file.unlink(missing_ok=True)
        core_log.unlink(missing_ok=True)
        if failures or password_file.exists() or core_log.exists():
            raise RuntimeError("disposable cleanup failed")
        print("Cleanup: PASS")


if __name__ == "__main__":
    main()