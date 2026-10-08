"""Run local-only candidate graph projection and operations smoke checks."""

import copy
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from neo4j import GraphDatabase
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from t09_16d_be2a2_min_lifecycle import HEAD, NEO4J_IMAGE, POSTGRES_IMAGE, port, run, wait_neo4j, wait_postgres
from t09_16d_be2a3_core_smoke import ProviderHealthHandler, login, request, seed_disposable_database, wait_for_core


class CandidateProviderHandler(ProviderHealthHandler):
    def do_POST(self) -> None:
        if self.path == "/embeddings":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"embedding": [0.0] * 1536}]}).encode())
            return
        if self.path == "/chat/completions":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"choices":[{"message":{"content":"{\\"speech\\":\\"Candidate graph reply.\\"}"}}]}')
            return
        self.send_error(404)


def seed_card(database_url: str) -> None:
    from packages.persistence.models import CharacterCard

    session = sessionmaker(bind=create_engine(database_url))()
    try:
        session.add(CharacterCard(card_id="inaba-miyume", name="Inaba Miyume"))
        session.commit()
    finally:
        session.close()


def graphiti_fixture() -> dict:
    return json.loads((ROOT / "tests/fixtures/inaba_miyume_graphiti_sanitized_sample.json").read_text())


def assert_neo4j_graph(neo4j_port: int, password: str) -> None:
    driver = GraphDatabase.driver(f"bolt://127.0.0.1:{neo4j_port}", auth=("neo4j", password))
    try:
        with driver.session() as session:
            assert session.run("MATCH (n:GraphMemory {character_key: $key}) RETURN count(n) AS count", key="inaba-miyume").single()["count"] >= 2
            assert session.run("MATCH (:GraphMemory {character_key: $key})-[r:GRAPH_RELATION]->() RETURN count(r) AS count", key="inaba-miyume").single()["count"] >= 1
    finally:
        driver.close()


def audit_count(database_url: str) -> int:
    with create_engine(database_url).connect() as connection:
        return int(connection.scalar(text("SELECT count(*) FROM admin_operation_audit_events WHERE action = 'napcat.start'")) or 0)


def main() -> None:
    suffix = uuid.uuid4().hex[:12]
    postgres, neo4j = f"inaba-be2a4-pg-{suffix}", f"inaba-be2a4-neo4j-{suffix}"
    postgres_port, neo4j_port, core_port, provider_port = port(), port(), port(), port()
    password_handle, password_name = tempfile.mkstemp(prefix="inaba-be2a4-neo4j-")
    password_file = Path(password_name)
    neo4j_password = secrets.token_urlsafe(24)
    with os.fdopen(password_handle, "w") as file_handle:
        file_handle.write(neo4j_password)
    os.chmod(password_file, 0o600)
    core_log = Path(tempfile.mkstemp(prefix="inaba-be2a4-core-", suffix=".log")[1])
    provider = ThreadingHTTPServer(("127.0.0.1", provider_port), CandidateProviderHandler)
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
        user_password = secrets.token_urlsafe(24)
        seed_disposable_database(database_url, user_password)
        seed_card(database_url)
        run("podman", "run", "--detach", "--rm", "--name", neo4j, "--env", f"NEO4J_AUTH=neo4j/{neo4j_password}", "--env", "NEO4J_server_default__listen__address=0.0.0.0", "--env", "NEO4J_server_bolt_listen__address=:7687", "--publish", f"127.0.0.1:{neo4j_port}:7687", NEO4J_IMAGE)
        wait_neo4j(neo4j, neo4j_port, neo4j_password)
        core_env = os.environ | {
            "APP_ENV": "test", "CANDIDATE_MODE": "1", "CANDIDATE_DATABASE_URL": database_url,
            "CANDIDATE_NEO4J_URI": f"bolt://127.0.0.1:{neo4j_port}", "CANDIDATE_NEO4J_USER": "neo4j",
            "CANDIDATE_NEO4J_PASSWORD_FILE": str(password_file), "CANDIDATE_BIND_HOST": "127.0.0.1",
            "CANDIDATE_BIND_PORT": str(core_port), "QQ_OUTBOUND_ENABLED": "false",
            "LLM_BASE_URL": f"http://127.0.0.1:{provider_port}", "LLM_API_KEY": secrets.token_urlsafe(24),
            "EMBEDDING_BASE_URL": f"http://127.0.0.1:{provider_port}", "EMBEDDING_API_KEY": secrets.token_urlsafe(24),
        }
        with core_log.open("w") as log_file:
            core = subprocess.Popen([sys.executable, "-m", "apps.control_api.candidate_main"], cwd=ROOT, env=core_env, stdout=log_file, stderr=subprocess.STDOUT, text=True)
        wait_for_core(core_port, core, core_log)
        assert request(core_port, "/health/live")[0] == 200
        assert request(core_port, "/health/ready")[0] == 200
        viewer_token = login(core_port, "candidate-viewer", user_password)
        admin_token = login(core_port, "candidate-admin", user_password)

        fixture = graphiti_fixture()
        path = "/admin/import/inaba-miyume/graphiti-memory"
        assert request(core_port, path, token=viewer_token, payload=fixture)[0] == 403
        imported_status, imported_body = request(core_port, path, token=admin_token, payload=fixture)
        assert imported_status == 200
        assert json.loads(imported_body)["adapter_status"] == "neo4j"
        assert_neo4j_graph(neo4j_port, neo4j_password)
        sensitive = copy.deepcopy(fixture)
        sensitive["facts"][0]["summary"] = "token value"
        assert request(core_port, path, token=admin_token, payload=sensitive)[0] == 422
        qq_identifier = copy.deepcopy(fixture)
        qq_identifier["facts"][0]["summary"] = "identity 55555"
        assert request(core_port, path, token=admin_token, payload=qq_identifier)[0] == 422

        debug_status, debug_body = request(core_port, "/admin/dialogue-lab/debug-sessions", token=admin_token, payload={"card_id": "inaba-miyume"})
        assert debug_status == 201
        debug_id = json.loads(debug_body)["id"]
        projection_status, projection_body = request(core_port, f"/admin/dialogue-lab/debug-sessions/{debug_id}/messages", token=admin_token, payload={"content": "tea", "raw_debug": True})
        assert projection_status == 200
        projection = json.loads(projection_body)
        assert projection["graph_memory_context"]["source_marker"] == "graph_memory"
        assert "Prefers warm tea" in projection_body
        fixed_qa = {
            "import_version": "candidate-v1", "source": "qqbot_sanitized", "character_key": "inaba-miyume",
            "sensitive_fields_excluded": True, "qq_identifiers_excluded": True,
            "entries": [{"question": "tea", "answer": "fixed candidate answer", "match_type": "exact", "priority": 1}],
        }
        assert request(core_port, "/admin/fixed-qa/import", token=admin_token, payload=fixed_qa)[0] == 200
        fixed_status, fixed_body = request(core_port, f"/admin/dialogue-lab/debug-sessions/{debug_id}/messages", token=admin_token, payload={"content": "tea", "raw_debug": True})
        assert fixed_status == 200
        fixed = json.loads(fixed_body)
        assert fixed["response_source"] == "fixed_qa" and fixed["assistant_message"] == "fixed candidate answer"

        operation_path = "/admin/operations/napcat/start"
        assert request(core_port, operation_path, token=viewer_token, payload={"confirm_phrase": "START NAPCAT CANARY", "request_id": "viewer"})[0] == 403
        assert request(core_port, operation_path, token=admin_token, payload={"confirm_phrase": "wrong", "request_id": "wrong"})[0] == 422
        operation_status, operation_body = request(core_port, operation_path, token=admin_token, payload={"confirm_phrase": "START NAPCAT CANARY", "request_id": "candidate-start", "reason": "candidate smoke"})
        assert operation_status == 200
        operation = json.loads(operation_body)
        assert operation["result"] == "success" and "candidate" in operation["redacted_summary"]
        assert audit_count(database_url) == 2
        status_code, status_body = request(core_port, "/admin/operations/status", token=admin_token)
        assert status_code == 200 and all(section["state"] == "candidate" for section in json.loads(status_body).values())
        assert '"qq_outbound_enabled":"<REDACTED>"' in status_body
        for forbidden in (neo4j_password, user_password, "55555"):
            assert forbidden not in imported_body + projection_body + fixed_body + operation_body + status_body
        print("Disposable Postgres: PASS\nAlembic head: 20261008_0018\nDisposable Neo4j: PASS\nCandidate Core live/ready: PASS\nGraph import writes to disposable Neo4j: PASS\nSensitive fields rejected: PASS\nQQ identifiers rejected: PASS\nDialogue Debug Neo4j-backed projection: PASS\nDialogue Debug graph source marker: PASS\nFixed QA priority retained: PASS\nAdmin Operations fake runner: PASS\nAudit records: PASS\nRBAC: PASS\nRedaction: PASS")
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