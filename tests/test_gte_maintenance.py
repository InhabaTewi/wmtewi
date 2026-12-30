import asyncio
import io
import importlib
import json
import secrets
import subprocess
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import sessionmaker

from apps.control_api import dependencies, gte_maintenance
from apps.control_api.cli import knowledge_import
from apps.control_api.main import app
from apps.windows_desktop_agent.speech import LocalSpeech
from packages.auth import hash_auth_token
from packages.knowledge.embedding import ExternalOpenAIEmbeddingProvider
from packages.knowledge.maintenance import (
    GTEGate, GTEGateUnavailable, GTEMaintenanceError, gate_table, request_table,
)
from packages.knowledge.service import KnowledgeService
from packages.persistence.models import AuthSession, KnowledgeDocument, R12C13ServiceCredential, User
from packages.providers.external_openai import ExternalOpenAIProvider


@pytest.fixture
def gate(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'gate.db'}", connect_args={"timeout": 10})
    gate_table.create(engine)
    request_table.create(engine)
    with engine.begin() as connection:
        connection.execute(insert(gate_table).values(id=1, enabled=False))
    yield GTEGate(engine, allow_sqlite=True)
    engine.dispose()


def provider(gate, handler):
    return ExternalOpenAIEmbeddingProvider(
        base_url="https://synthetic.invalid/v1", api_key="synthetic", model_id="gte-test",
        gate=gate, transport=httpx.MockTransport(handler), max_retries=0,
    )


@pytest.mark.asyncio
async def test_real_provider_admission_drain_and_resume(gate):
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    async def handler(request):
        calls.append(request.url.path)
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"data": [{"embedding": [0.0] * 1536}]})

    client = provider(gate, handler)
    task = asyncio.create_task(client.aembed(["synthetic"]))
    await asyncio.wait_for(entered.wait(), 3)
    assert gate.status(enabled=True) == {"maintenance": True, "in_flight": 1}
    with pytest.raises(GTEMaintenanceError, match="GTE_MAINTENANCE"):
        await client.aembed(["blocked"])
    assert (await client.health_status()).detail == "GTE_MAINTENANCE"
    assert calls == ["/v1/embeddings"]
    release.set()
    assert len((await asyncio.wait_for(task, 3))[0]) == 1536
    assert gate.status() == {"maintenance": True, "in_flight": 0}
    gate.status(enabled=False)
    assert len((await client.aembed(["resumed"]))[0]) == 1536
    assert gate.status()["in_flight"] == 0
    await client.aclose()


def test_admission_and_maintenance_are_atomic_across_connections(gate):
    for _ in range(20):
        gate.status(enabled=False)
        barrier = Barrier(2)

        def enter():
            barrier.wait()
            try:
                return gate.enter()
            except GTEMaintenanceError:
                return None

        def enable():
            barrier.wait()
            return gate.status(enabled=True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            entering = pool.submit(enter)
            enabling = pool.submit(enable)
            request_id, state = entering.result(), enabling.result()
        assert state == {"maintenance": True, "in_flight": int(request_id is not None)}
        with pytest.raises(GTEMaintenanceError):
            gate.enter()
        if request_id:
            gate.leave(request_id)
        assert gate.status()["in_flight"] == 0


@pytest.mark.asyncio
async def test_cancelled_request_releases_local_inflight_record(gate):
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Event().wait()

    client = provider(gate, handler)
    task = asyncio.create_task(client.aembed(["synthetic"]))
    await asyncio.wait_for(entered.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.status()["in_flight"] == 0
    await client.aclose()


@pytest.mark.asyncio
async def test_cancellation_during_admission_does_not_lose_ownership(gate, monkeypatch):
    started, release = Event(), Event()
    enter = gate.enter

    def delayed_enter():
        started.set()
        assert release.wait(3)
        return enter()

    monkeypatch.setattr(gate, "enter", delayed_enter)
    client = provider(gate, lambda request: httpx.Response(500))
    task = asyncio.create_task(client.aembed(["synthetic"]))
    assert await asyncio.to_thread(started.wait, 3)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert gate.status()["in_flight"] == 0
    await client.aclose()


def test_missing_gate_fails_closed(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'missing.db'}")
    with pytest.raises(GTEGateUnavailable):
        GTEGate(engine).enter()
    with pytest.raises(GTEGateUnavailable):
        GTEGate(engine, allow_sqlite=True).enter()
    engine.dispose()


@pytest.mark.asyncio
async def test_background_import_uses_gate_and_rolls_back(gate, session, tmp_path):
    file = tmp_path / "synthetic.txt"
    file.write_text("synthetic document", encoding="utf-8")
    calls = []
    client = provider(gate, lambda request: calls.append(request))
    service = KnowledgeService(session, client)
    gate.status(enabled=True)
    with pytest.raises(GTEMaintenanceError):
        await knowledge_import(service, file, dry_run=False, max_file_bytes=1024)
    session.rollback()
    assert session.scalars(select(KnowledgeDocument)).all() == []
    assert calls == []
    assert gate.status()["in_flight"] == 0
    await client.aclose()


@pytest.mark.parametrize("identity,success", [("admin", True), ("user", False), ("bad", False)])
def test_local_command_requires_valid_admin_session(gate, session, monkeypatch, capsys, identity, success):
    for name in ("admin", "user"):
        user = User(display_name=name, is_active=True, is_admin=name == "admin")
        session.add(user)
        session.flush()
        session.add(AuthSession(user_id=user.id, token_hash=hash_auth_token(name),
                                expires_at=datetime.now(UTC) + timedelta(minutes=5)))
    session.commit()
    monkeypatch.setattr(dependencies, "SessionLocal", sessionmaker(bind=session.get_bind()))
    monkeypatch.setattr(dependencies, "gate_engine", gate.engine)
    monkeypatch.setattr(dependencies.settings, "embedding_model", KnowledgeService.GTE_INSTRUCT_MODEL)
    monkeypatch.setattr(gte_maintenance, "GTEGate", lambda engine: GTEGate(engine, allow_sqlite=True))
    monkeypatch.setattr(gte_maintenance.getpass, "getpass", lambda prompt: identity)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys, "argv", ["gte_maintenance", "enable"])
    assert gte_maintenance.main() == (0 if success else 1)
    output = capsys.readouterr()
    assert identity not in output.out
    assert gate.status()["maintenance"] is success
    if success:
        monkeypatch.setattr(sys, "argv", ["gte_maintenance", "status"])
        assert gte_maintenance.main() == 0
        assert json.loads(capsys.readouterr().out) == {"maintenance": True, "in_flight": 0}
        monkeypatch.setattr(sys, "argv", ["gte_maintenance", "disable"])
        assert gte_maintenance.main() == 0
        assert gate.status()["maintenance"] is False


def test_factory_targets_only_the_pinned_gte_model(session, monkeypatch):
    monkeypatch.setattr(dependencies.settings, "embedding_model", KnowledgeService.GTE_INSTRUCT_MODEL)
    assert isinstance(dependencies.create_knowledge_service(session).embedding_provider.gate, GTEGate)
    monkeypatch.setattr(dependencies.settings, "embedding_model", "other-embedding-model")
    assert dependencies.create_knowledge_service(session).embedding_provider.gate is None


def test_crashed_process_record_remains_visible(gate):
    code = (
        "import os, sys; from sqlalchemy import create_engine; "
        "from packages.knowledge.maintenance import GTEGate; "
        "g=GTEGate(create_engine(sys.argv[1]), allow_sqlite=True); "
        "print(g.enter(), flush=True); os._exit(0)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(gate.engine.url)], capture_output=True, text=True, check=True, timeout=10,
    )
    request_id = result.stdout.strip()
    assert gate.status(enabled=True)["in_flight"] == 1
    with gate.engine.connect() as connection:
        assert connection.execute(select(request_table.c.id)).scalar_one() == request_id
    gate.leave(request_id)


def test_gate_state_is_shared_with_another_process(gate):
    gate.status(enabled=True)
    code = (
        "import sys\nfrom sqlalchemy import create_engine\n"
        "from packages.knowledge.maintenance import GTEGate, GTEMaintenanceError\n"
        "g=GTEGate(create_engine(sys.argv[1]), allow_sqlite=True)\n"
        "try:\n g.enter()\nexcept GTEMaintenanceError:\n print('rejected')\n"
        "else:\n raise SystemExit('unexpected admission')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(gate.engine.url)], capture_output=True, text=True, check=True, timeout=10,
    )
    assert result.stdout.strip() == "rejected"


def test_gate_migration_upgrade_and_downgrade(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    migration = importlib.import_module("migrations.versions.20261225_0038_gte_maintenance")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.execute(select(gate_table.c.enabled)).scalar_one() is False
            migration.downgrade()
    engine.dispose()


def test_actual_knowledge_api_reports_maintenance_and_rolls_back(gate, session, monkeypatch):
    factory = sessionmaker(bind=session.get_bind(), expire_on_commit=False)
    token = "r12c16_" + secrets.token_urlsafe(36)
    session.add(R12C13ServiceCredential(
        principal_id=uuid4(), token_hash=hash_auth_token(token), scope="r12c16.knowledge.synthetic",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    ))
    session.commit()
    client = provider(gate, lambda request: httpx.Response(
        200, json={"data": [{"embedding": [0.0] * 1536}]}))
    previous = app.dependency_overrides.copy()

    def override_session():
        with factory() as local_session:
            yield local_session

    def override_knowledge(local_session=Depends(dependencies.get_session)):
        yield KnowledgeService(local_session, client)

    monkeypatch.setattr(dependencies.settings, "app_env", "test")
    app.dependency_overrides[dependencies.get_session] = override_session
    app.dependency_overrides[dependencies.get_knowledge_service] = override_knowledge
    try:
        with TestClient(app) as api:
            headers = {"Authorization": f"Bearer {token}"}
            collection = api.post("/api/knowledge/collections", headers=headers, json={"name": "test"})
            assert collection.status_code == 201
            gate.status(enabled=True)
            response = api.post(
                f"/api/knowledge/collections/{collection.json()['id']}/documents", headers=headers,
                json={"source_uri": "synthetic://test", "content": "synthetic document"},
            )
            assert response.status_code == 503
            assert response.json()["detail"] == "GTE_MAINTENANCE"
            assert session.scalars(select(KnowledgeDocument)).all() == []
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        asyncio.run(client.aclose())


@pytest.mark.asyncio
async def test_synthetic_chat_and_tts_do_not_use_gte_gate(gate, monkeypatch):
    class Answer(BaseModel):
        text: str

    gate.status(enabled=True)
    chat = ExternalOpenAIProvider(
        base_url="https://synthetic.invalid/v1", api_key="synthetic", model_id="qwen-test",
        transport=httpx.MockTransport(lambda request: httpx.Response(
            200, json={"choices": [{"message": {"content": json.dumps({"text": "ok"})}}]})),
    )
    answer = await chat.generate([{"role": "user", "content": "test"}], Answer, "synthetic")
    assert answer.text == "ok"
    await chat.aclose()

    audio = io.BytesIO()
    with wave.open(audio, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(24000)
        output.writeframes(b"\x00\x00" * 10)

    class Input:
        def write(self, data):
            pass

        async def drain(self):
            pass

        def close(self):
            pass

    class Output:
        def __init__(self):
            self.data = audio.getvalue()

        async def read(self, size):
            data, self.data = self.data, b""
            return data

    class Process:
        stdin = Input()
        stdout = Output()
        returncode = None

        async def wait(self):
            self.returncode = 0
            return 0

    async def create_process(*args, **kwargs):
        return Process()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create_process)
    assert await LocalSpeech("synthetic", "synthetic").generate("test") == audio.getvalue()
    assert gate.status() == {"maintenance": True, "in_flight": 0}
