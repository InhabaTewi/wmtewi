"""Run the local-only T09-16D candidate browser E2E stack without artifacts."""

import http.client
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = Path("/opt/inaba-build/t09-16c3-web/apps/web")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from neo4j import GraphDatabase
from sqlalchemy import create_engine, text
from t09_16d_be2a2_min_lifecycle import HEAD, NEO4J_IMAGE, POSTGRES_IMAGE, port, run, wait_neo4j, wait_postgres
from t09_16d_be2a3_core_smoke import login, request, seed_disposable_database, wait_for_core
from t09_16d_be2a4_graph_ops_smoke import CandidateProviderHandler, assert_neo4j_graph, graphiti_fixture, seed_card


class CandidateWebHandler(BaseHTTPRequestHandler):
    core_port = 0

    def do_GET(self) -> None:
        self._serve()

    def do_POST(self) -> None:
        self._serve()

    def do_PATCH(self) -> None:
        self._serve()

    def _serve(self) -> None:
        if self.path.startswith("/tewi/auth") or self.path.startswith("/tewi/me") or self.path.startswith("/tewi/user") or self.path.startswith("/tewi/admin"):
            self._proxy()
            return
        relative = self.path.split("?", 1)[0].removeprefix("/tewi/")
        candidate = WEB_ROOT / "dist" / (relative or "index.html")
        if not candidate.is_file():
            candidate = WEB_ROOT / "dist/index.html"
        content = candidate.read_bytes()
        self.send_response(200)
        if candidate.suffix == ".json":
            self.send_header("Content-Type", "application/json")
        elif candidate.suffix == ".js":
            self.send_header("Content-Type", "text/javascript")
        elif candidate.suffix == ".css":
            self.send_header("Content-Type", "text/css")
        else:
            self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(content)

    def _proxy(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        path = self.path.removeprefix("/tewi")
        connection = http.client.HTTPConnection("127.0.0.1", self.core_port, timeout=10)
        headers = {key: value for key, value in self.headers.items() if key.lower() not in {"host", "connection"}}
        connection.request(self.command, path, body=body, headers=headers)
        response = connection.getresponse()
        content = response.read()
        self.send_response(response.status)
        for key, value in response.getheaders():
            if key.lower() not in {"connection", "transfer-encoding"}:
                self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(content)
        except BrokenPipeError:
            pass
        connection.close()

    def log_message(self, *_: object) -> None:
        return


def api(core_port: int, path: str, token: str, payload: dict) -> tuple[int, str]:
    return request(core_port, path, token=token, payload=payload)


def browser_check(web_port: int, admin_password: str) -> None:
    program = r'''
import { chromium } from 'playwright'
const base = process.argv[1]
const password = process.argv[2]
const browser = await chromium.launch({ headless: true })
const context = await browser.newContext()
const page = await context.newPage()
const requested = []
page.on('request', request => requested.push(new URL(request.url()).pathname))
await page.goto(`${base}/tewi/`)
await page.getByLabel('用户名或邮箱').fill('candidate-admin')
await page.getByLabel('密码').fill(password)
await page.getByRole('button', { name: '登录', exact: true }).click()
await page.getByRole('button', { name: '运维控制台' }).waitFor()
await page.getByRole('button', { name: '运维控制台' }).click()
await page.getByRole('heading', { name: '运维控制台' }).waitFor()
await page.getByRole('button', { name: '刷新状态' }).click()
await page.getByRole('button', { name: '启动 canary' }).click()
await page.getByRole('dialog').getByLabel('确认短语').fill('wrong')
if (!(await page.getByRole('dialog').getByRole('button', { name: '确认执行' }).isDisabled())) throw new Error('wrong confirmation was accepted')
await page.getByRole('dialog').getByLabel('确认短语').fill('START NAPCAT CANARY')
await page.getByRole('dialog').getByRole('button', { name: '确认执行' }).click()
await page.getByText('操作请求已安全记录。').waitFor()
await page.setViewportSize({ width: 390, height: 844 })
if (!(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))) throw new Error('operations overflow at 390px')
await page.getByRole('button', { name: '退出登录' }).click()
await page.getByLabel('用户名或邮箱').fill('candidate-viewer')
await page.getByLabel('密码').fill(password)
await page.getByRole('button', { name: '登录', exact: true }).click()
if (await page.getByRole('button', { name: '运维控制台' }).count()) throw new Error('viewer saw operations control')
await page.getByRole('button', { name: '退出登录' }).click()
await page.getByLabel('用户名或邮箱').fill('candidate-admin')
await page.getByLabel('密码').fill(password)
await page.getByRole('button', { name: '登录', exact: true }).click()
await page.getByRole('button', { name: '对话实验室' }).click()
await page.getByRole('button', { name: '会话调试' }).click()
await page.getByLabel('创建调试会话的角色卡').selectOption('inaba-miyume')
await page.getByRole('button', { name: '创建调试会话' }).click()
await page.getByRole('textbox', { name: '调试消息', exact: true }).fill('tea')
await page.getByRole('button', { name: '发送调试消息' }).click()
await page.getByText('fixed candidate answer').waitFor()
if (!(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))) throw new Error('dialogue overflow at 390px')
if (requested.some(path => path === '/auth/login')) throw new Error('root auth path used')
if ((await page.locator('body').innerText()).match(/password|token|cookie|Authorization|private_key/i)) throw new Error('secret-like UI text exposed')
await context.close(); await browser.close()
'''
    result = subprocess.run(["node", "--input-type=module", "-e", program, f"http://127.0.0.1:{web_port}", admin_password], cwd=WEB_ROOT, capture_output=True, text=True)
    if result.returncode:
        detail = (result.stderr or result.stdout)[-1000:].replace(admin_password, "<redacted>")
        raise RuntimeError(f"candidate browser E2E failed: {detail}")


def main() -> None:
    suffix = uuid.uuid4().hex[:12]
    postgres, neo4j, core_name = f"inaba-final-pg-{suffix}", f"inaba-final-neo4j-{suffix}", f"inaba-final-core-{suffix}"
    postgres_port, neo4j_port, core_port, provider_port, web_port = port(), port(), port(), port(), port()
    password_handle, password_name = tempfile.mkstemp(prefix="inaba-final-neo4j-")
    password_file = Path(password_name)
    neo4j_password = secrets.token_urlsafe(24)
    with os.fdopen(password_handle, "w") as handle:
        handle.write(neo4j_password)
    os.chown(password_file, 10001, 10001)
    os.chmod(password_file, 0o600)
    core_log = Path(tempfile.mkstemp(prefix="inaba-final-core-", suffix=".log")[1])
    provider = ThreadingHTTPServer(("127.0.0.1", provider_port), CandidateProviderHandler)
    web_server = ThreadingHTTPServer(("127.0.0.1", web_port), CandidateWebHandler)
    web_server.RequestHandlerClass.core_port = core_port
    core: subprocess.Popen[str] | None = None
    web_started = False
    try:
        threading.Thread(target=provider.serve_forever, daemon=True).start()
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
        core_env = {"APP_ENV": "test", "CANDIDATE_MODE": "1", "CANDIDATE_DATABASE_URL": database_url, "CANDIDATE_NEO4J_URI": f"bolt://127.0.0.1:{neo4j_port}", "CANDIDATE_NEO4J_USER": "neo4j", "CANDIDATE_NEO4J_PASSWORD_FILE": str(password_file), "CANDIDATE_BIND_PORT": str(core_port), "QQ_OUTBOUND_ENABLED": "false", "LLM_BASE_URL": f"http://127.0.0.1:{provider_port}", "LLM_API_KEY": secrets.token_urlsafe(24), "EMBEDDING_BASE_URL": f"http://127.0.0.1:{provider_port}", "EMBEDDING_API_KEY": secrets.token_urlsafe(24)}
        with core_log.open("w") as log_file:
            core = subprocess.Popen(["podman", "run", "--rm", "--name", core_name, "--network", "host", "--volume", f"{password_file}:{password_file}:ro", *sum((["--env", f"{key}={value}"] for key, value in core_env.items()), []), "localhost/inaba-core:t09-16-admin-ops-b3bc318", "python", "-m", "apps.control_api.candidate_main"], stdout=log_file, stderr=subprocess.STDOUT, text=True)
        wait_for_core(core_port, core, core_log)
        assert request(core_port, "/health/ready")[0] == 200
        admin_token = login(core_port, "candidate-admin", user_password)
        fixture = graphiti_fixture()
        assert api(core_port, "/admin/import/inaba-miyume/graphiti-memory", admin_token, fixture)[0] == 200
        assert_neo4j_graph(neo4j_port, neo4j_password)
        fixed = {"import_version": "final-v1", "source": "qqbot_sanitized", "character_key": "inaba-miyume", "sensitive_fields_excluded": True, "qq_identifiers_excluded": True, "entries": [{"question": "tea", "answer": "fixed candidate answer", "match_type": "exact", "priority": 1}]}
        assert api(core_port, "/admin/fixed-qa/import", admin_token, fixed)[0] == 200
        threading.Thread(target=web_server.serve_forever, daemon=True).start()
        web_started = True
        assert urlopen(f"http://127.0.0.1:{web_port}/tewi/build-info.json").status == 200
        browser_check(web_port, user_password)
        with create_engine(database_url).connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM admin_operation_audit_events")) >= 1
        print("Disposable Postgres: PASS\nAlembic head: 20261008_0018\nDisposable Neo4j: PASS\nCandidate Core live/ready: PASS\nCandidate Web preview: PASS\nBuild-info: PASS\nGraph import: PASS\nFixed QA match: PASS\nAdmin Operations fake runner: PASS\nAudit records: PASS\nBrowser E2E: PASS\n390px: PASS\nSecret leakage: PASS")
    finally:
        if core is not None and core.poll() is None:
            core.terminate(); core.wait(timeout=15)
        if web_started:
            web_server.shutdown()
        web_server.server_close(); provider.shutdown(); provider.server_close()
        for name in (core_name, postgres, neo4j):
            subprocess.run(["podman", "rm", "--force", name], capture_output=True)
        password_file.unlink(missing_ok=True); core_log.unlink(missing_ok=True)
        print("Cleanup: PASS")


if __name__ == "__main__":
    main()