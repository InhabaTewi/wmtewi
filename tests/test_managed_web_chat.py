import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import socket
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from apps.control_api import dependencies, main
from packages.embedding_contract import GTE_MODEL_ID
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.memory.service import MemoryService
from packages.memory.work_runner import PersonalWorkRunner
from packages.persistence.models import (
    Base, KnowledgeCollection, KnowledgeDocument, ManagedModel, ManagedProvider, PersonalWork, PersonaVersion,
    User, UserPasswordCredential,
)
from packages.providers.managed_endpoint import ManagedOpenAIProvider
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.knowledge import KnowledgeDocumentCreate
from packages.schemas.model_routing import ModelInput, ProviderInput


class LocalContract:
    name = "synthetic-local"
    model_id = "synthetic-qwen"

    async def health(self):
        return True

    async def generate(self, messages, schema, trace):
        return AgentResponse(speech="Calibration data from the selected document.")


class ContractEmbedding(HashEmbeddingProvider):
    model_id = GTE_MODEL_ID

    async def aclose(self):
        pass


@pytest.fixture
def stack(tmp_path, monkeypatch):
    factory = sessionmaker(create_engine(f"sqlite:///{tmp_path / 'web-chat.db'}"),
                           autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(factory.kw["bind"])
    monkeypatch.setattr(dependencies, "SessionLocal", factory)
    monkeypatch.setattr(dependencies.settings, "web_managed_models_enabled", True)
    monkeypatch.setattr(dependencies.settings, "web_pool_worker_id", "")
    monkeypatch.setattr(dependencies.settings, "personal_background_work_enabled", True)
    monkeypatch.setattr(dependencies.settings, "personal_gte_enabled", False)
    monkeypatch.setenv("WMTEWI_EXTERNAL_KEY_CONTRACT", uuid4().hex)
    local = {"provider": LocalContract()}
    embedding = ContractEmbedding()
    monkeypatch.setitem(main.app.dependency_overrides, main.get_provider_router,
                        lambda: ProviderRouter(external=None, local=local["provider"]))
    monkeypatch.setattr(dependencies, "create_knowledge_service", lambda db: KnowledgeService(db, embedding))
    received = []

    async def reply(request):
        received.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({
            "speech": "External contract reply", "analysis": "Reference conclusion.",
        })}}], "usage": {"prompt_tokens": 20, "completion_tokens": 10}})

    async def prepare(self):
        self.transport = httpx.MockTransport(reply)

    monkeypatch.setattr(ManagedOpenAIProvider, "prepare", prepare)
    passwords = {name: f"Fixture!9{uuid4().hex}" for name in ("synth-a", "synth-b", "synth-admin")}
    with factory.begin() as db:
        accounts = {name: User(username=name, display_name=name, auth_type="password") for name in passwords}
        accounts["synth-admin"].is_admin = True
        accounts["synth-admin"].role = "admin"
        db.add_all(accounts.values())
        db.add(PersonaVersion(persona_id="inaba", version="test-v4", display_name="Test persona",
                              system_prompt="INTERNAL_WEB_CONTEXT", is_active=True))
        db.add(ManagedProvider(id="contract", config=ProviderInput(
            name="Fixture provider", protocol="openai", endpoint="https://api.openai.com/v1",
            secret_ref="CONTRACT", enabled=True,
        ).model_dump(mode="json")))
        db.flush()
        db.add(ManagedModel(id="contract-model", provider_id="contract", config=ModelInput(
            provider="contract", remote_model="synthetic-external", alias="Fixture external", enabled=True,
            default_for={"EXTERNAL_ONLY", "HYBRID_AGENT"}, modes={"EXTERNAL_ONLY", "HYBRID_AGENT"},
            allowed_scopes={"question", "knowledge", "history", "file"},
        ).model_dump(mode="json")))
        for name, account in accounts.items():
            db.add(UserPasswordCredential(user_id=account.id, password_hash=main.hash_password(passwords[name]),
                                          password_algorithm=main.PASSWORD_ALGORITHM))
        a, b = accounts["synth-a"].id, accounts["synth-b"].id
        MemoryService(db).set_policy(a, "off")
        collections = [
            KnowledgeCollection(owner_user_id=owner, name=name)
            for owner, name in ((a, "Calibration"), (a, "Other source"), (b, "Private source"))
        ]
        db.add_all(collections)
        db.flush()
        target, distractor, private = [KnowledgeService(db, embedding, row.id) for row in collections]
        old = target.ingest(KnowledgeDocumentCreate(source_uri="device.txt", content="Calibration old code ALPHA."))
        active = target.ingest(KnowledgeDocumentCreate(source_uri="device.txt", content="Calibration current code BETA."))
        duplicate = distractor.ingest(KnowledgeDocumentCreate(source_uri="device.txt", content="Calibration other code GAMMA."))
        hidden = private.ingest(KnowledgeDocumentCreate(source_uri="device.txt", content="Calibration private code DELTA."))
        failed = PersonalWork(owner_id=a, kind="index_document", target_id=collections[0].id, dedup_key=uuid4().hex,
                              data={"source": "retry.txt", "content": "Synthetic resubmitted calibration note.",
                                    "base_id": None, "next_version": 1},
                              state="failed", attempts=3, error="ProviderUnavailableError",
                              available_at=datetime.now(UTC))
        db.add(failed)
        db.flush()
        job = failed.id
    yield factory, passwords, local, received, (old.id, active.id, duplicate.id, hidden.id), job
    factory.kw["bind"].dispose()


def login(client, passwords, username="synth-a"):
    response = client.post("/auth/login", json={"identifier": username, "password": passwords[username]})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def test_managed_web_api_selects_document_by_id_and_model_by_session(stack):
    _, passwords, local, received, docs, _ = stack
    client = TestClient(main.app)
    a, b = login(client, passwords), login(client, passwords, "synth-b")
    sid = client.post("/user/sessions", headers=a, json={}).json()["id"]
    other = client.post("/user/sessions", headers=a, json={}).json()["id"]
    path = f"/user/sessions/{sid}/messages"
    catalog = client.get("/user/model-routing", headers=a).json()
    revision = catalog["models"][0]["target_revision"]
    assert "api.openai.com" not in json.dumps(catalog) and "secret_ref" not in json.dumps(catalog)
    assert client.get("/admin/model-routing", headers=a).status_code == 403
    admin_catalog = client.get("/admin/model-routing", headers=login(client, passwords, "synth-admin")).json()
    assert admin_catalog["providers"][0]["key_configured"] is True
    assert os.environ["WMTEWI_EXTERNAL_KEY_CONTRACT"] not in json.dumps(admin_catalog)
    assert admin_catalog["budgets"] == {
        "user_daily_cost_micros": {}, "provider_daily_cost_micros": {}, "system_daily_cost_micros": {},
    }
    for document in (docs[0], docs[3]):
        assert client.post(path, headers=a, json={"content": "Calibration", "knowledge_document_id": str(document)}).status_code == 404
    response = client.post(path, headers=a, json={"content": "Calibration", "knowledge_document_id": str(docs[1])})
    assert response.status_code == 200, response.text
    message = response.json()["assistant_message"]
    assert {(item["document_id"], item["document_version"]) for item in message["knowledge_sources"]} == {(str(docs[1]), 2)}
    assert message["inference"]["final_model"] == "synthetic-qwen"
    assert not received
    prefs = f"/user/model-routing/sessions/{sid}"
    external = {"mode": "EXTERNAL_ONLY", "model": "contract-model"}
    assert client.put(prefs, headers=a, json=external).status_code == 200
    assert client.get(prefs, headers=b).status_code == 404
    assert client.get(f"/user/model-routing/sessions/{other}", headers=a).json()["mode"] == "LOCAL_ONLY"
    assert client.post(path, headers=a, json={"content": "Implicit mode stays local"}).status_code == 200
    assert not received
    local["provider"] = None
    assert client.post(path, headers=a, json={"content": "No consent", "routing": external}).status_code == 403
    response = client.post(path, headers=a, json={"content": "External question", "routing": external, "consent_once": ["question"],
                                                 "consent_revision": revision})
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["content"] == "External contract reply"
    payload = json.dumps(received)
    assert "External question" in payload and "Calibration" not in payload and "INTERNAL_WEB_CONTEXT" not in payload
    assert client.get("/user/model-routing/usage", headers=b).json() == []
    assert len(client.get("/user/model-routing/usage", headers=a).json()) == 1
    assert client.post(path, headers=a, json={"content": "One-time consent is not persisted", "routing": external}).status_code == 403
    consent = {"model": "contract-model", "mode": "EXTERNAL_ONLY", "scopes": ["question"], "target_revision": revision}
    grant = f"/user/model-routing/consent?sid={sid}"
    assert client.put(grant, headers=b, json=consent).status_code == 404
    assert client.put(grant, headers=a, json=consent).status_code == 200
    assert client.post(path, headers=a, json={"content": "Session grant", "routing": external}).status_code == 200
    assert client.put(grant, headers=a, json={**consent, "scopes": []}).status_code == 200
    assert client.post(path, headers=a, json={"content": "Revoked grant", "routing": external}).status_code == 403


def test_restricted_model_requires_explicit_user_allowlist(stack):
    _, passwords, _, received, _, _ = stack
    client = TestClient(main.app)
    a, b = login(client, passwords), login(client, passwords, "synth-b")
    admin = login(client, passwords, "synth-admin")
    owner = client.get("/me", headers=a).json()["id"]
    catalog = client.get("/admin/model-routing", headers=admin).json()
    config = {**catalog["models"][0]["config"], "allowed_user_ids": [owner]}
    url = "/admin/model-routing/models/restricted-model"
    assert client.put(url, headers=admin, json={**config, "default_for": ["EXTERNAL_ONLY"]}).status_code == 422
    config["default_for"] = []
    assert client.put(url, headers=admin, json=config).status_code == 200
    models_a = client.get("/user/model-routing", headers=a).json()["models"]
    restricted = next(row for row in models_a if row["id"] == "restricted-model")
    assert "allowed_user_ids" not in restricted
    assert {row["id"] for row in client.get("/user/model-routing", headers=b).json()["models"]} == {"contract-model"}

    def generate(headers):
        sid = client.post("/user/sessions", headers=headers, json={}).json()["id"]
        return client.post(f"/user/sessions/{sid}/messages", headers=headers, json={
            "content": "Synthetic test", "routing": {"mode": "EXTERNAL_ONLY", "model": "restricted-model"},
            "consent_once": ["question"], "consent_revision": restricted["target_revision"],
        })

    assert generate(b).status_code == 503
    assert not received
    assert generate(a).status_code == 200
    assert len(received) == 1
    assert client.put(url, headers=admin, json={**config, "allowed_user_ids": []}).status_code == 200
    assert generate(a).status_code == 503
    assert len(received) == 1


def test_selected_file_requires_its_own_consent_not_chunk_consent(stack):
    _, passwords, _, received, docs, _ = stack
    client = TestClient(main.app)
    headers = login(client, passwords)
    sid = client.post("/user/sessions", headers=headers, json={}).json()["id"]
    model = client.get("/user/model-routing", headers=headers).json()["models"][0]
    path = f"/user/sessions/{sid}/messages"
    request = {
        "content": "What is the calibration code?",
        "routing": {"mode": "EXTERNAL_ONLY", "model": model["id"]},
        "consent_revision": model["target_revision"],
        "knowledge_document_id": str(docs[1]),
    }
    for options in ({"consent_once": ["question"]},
                    {"consent_once": ["question", "file"], "require_knowledge_sources": True}):
        response = client.post(path, headers=headers, json={**request, **options})
        assert response.status_code == 200
        assert response.json()["provider"] == "core-grounding"
    assert not received
    authorized = {**request, "consent_once": ["question", "file"]}
    assert client.post(path, headers=headers, json={**authorized, "knowledge_document_id": str(docs[3])}).status_code == 404
    response = client.post(path, headers=headers, json=authorized)
    assert response.status_code == 200
    assert response.json()["assistant_message"]["content"] == "External contract reply"
    assert response.json()["assistant_message"]["knowledge_sources"] == []
    assert len(received) == 1
    outbound = received[0]["messages"][-1]["content"]
    assert '"selected_file_text": "Calibration current code BETA."' in outbound
    assert '"knowledge"' not in outbound and "DELTA" not in outbound


def test_managed_web_maps_upstream_read_timeout_to_gateway_timeout(stack, monkeypatch):
    _, passwords, local, _, _, _ = stack
    local["provider"] = None

    async def prepare(self):
        async def slow(request):
            raise httpx.ReadTimeout("synthetic read timeout", request=request)
        self.transport = httpx.MockTransport(slow)

    monkeypatch.setattr(ManagedOpenAIProvider, "prepare", prepare)
    client = TestClient(main.app)
    headers = login(client, passwords)
    sid = client.post("/user/sessions", headers=headers, json={}).json()["id"]
    model = client.get("/user/model-routing", headers=headers).json()["models"][0]
    response = client.post(f"/user/sessions/{sid}/messages", headers=headers, json={
        "content": "Synthetic timeout", "routing": {"mode": "EXTERNAL_ONLY", "model": model["id"]},
        "consent_once": ["question"], "consent_revision": model["target_revision"],
    })
    assert response.status_code == 504
    usage = client.get("/user/model-routing/usage", headers=headers).json()
    assert len(usage) == 1 and usage[0]["status"] == "failed"


@pytest.mark.parametrize("mode", ["EXTERNAL_ONLY", "HYBRID_AGENT"])
def test_history_consent_does_not_export_previous_private_document_answer(stack, mode):
    _, passwords, _, received, docs, _ = stack
    client = TestClient(main.app)
    headers = login(client, passwords)
    sid = client.post("/user/sessions", headers=headers, json={}).json()["id"]
    path = f"/user/sessions/{sid}/messages"
    first = client.post(path, headers=headers, json={
        "content": "Previous user question about the calibration code", "knowledge_document_id": str(docs[1]),
    })
    assert first.status_code == 200
    assert first.json()["assistant_message"]["content"] == "Calibration data from the selected document."
    model = client.get("/user/model-routing", headers=headers).json()["models"][0]
    follow_up = client.post(path, headers=headers, json={
        "content": "New user question", "routing": {"mode": mode, "model": model["id"], "assist": "manual"},
        "consent_once": ["question", "history"], "consent_revision": model["target_revision"],
    })
    assert follow_up.status_code == 200
    assert len(received) == 1
    payload = json.dumps(received[0]["messages"])
    assert "Previous user question" in payload and "New user question" in payload
    assert "Calibration data from the selected document." not in payload
    assert "Calibration current code BETA." not in payload


def test_admin_model_probe_distinguishes_listed_from_inference_verified(stack, monkeypatch):
    _, passwords, _, _, _, _ = stack
    client = TestClient(main.app)
    headers = login(client, passwords, "synth-admin")

    async def prepare(self):
        async def models(request):
            assert request.method == "GET" and request.url.path.endswith("/models")
            return httpx.Response(200, json={"data": [{"id": "synthetic-external"}]})
        self.transport = httpx.MockTransport(models)

    monkeypatch.setattr(ManagedOpenAIProvider, "prepare", prepare)
    response = client.post("/admin/model-routing/models/contract-model/test", headers=headers)
    assert response.status_code == 200
    assert response.json() == {"state": "degraded", "detail": "configured model listed; inference not verified"}


@pytest.mark.asyncio
async def test_cancel_after_remote_response_and_before_chat_commit(stack, monkeypatch):
    _, passwords, _, _, _, _ = stack
    client = TestClient(main.app)
    headers = login(client, passwords)
    sid = client.post("/user/sessions", headers=headers, json={}).json()["id"]
    catalog = client.get("/user/model-routing", headers=headers).json()["models"][0]
    path = f"/user/sessions/{sid}/messages"
    generation = str(uuid4())
    sent, continue_save = asyncio.Event(), asyncio.Event()
    original = main.ManagedChatRouter.generate_scoped

    async def pause_after_reply(*args, **kwargs):
        result = await original(*args, **kwargs)
        sent.set()
        await continue_save.wait()
        return result

    monkeypatch.setattr(main.ManagedChatRouter, "generate_scoped", pause_after_reply)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test") as api:
        save = asyncio.create_task(api.post(path, headers=headers, json={
            "content": "Synthetic cancellation", "generation_id": generation, "consent_once": ["question"],
            "consent_revision": catalog["target_revision"], "routing": {"mode": "EXTERNAL_ONLY", "model": catalog["id"]},
        }))
        try:
            await asyncio.wait_for(sent.wait(), 5)
            cancel = await api.post(f"{path}/cancel", headers=headers, json={"generation_id": generation})
            assert cancel.status_code == 200 and cancel.json()["cancelled"]
        finally:
            continue_save.set()
        assert (await save).status_code == 409
        assert (await api.get(path, headers=headers)).json() == []
        assert (await api.get("/user/model-routing/usage", headers=headers)).json()[0]["status"] == "succeeded"


def test_password_change_revokes_only_the_callers_sessions(stack):
    _, passwords, _, _, _, _ = stack
    client = TestClient(main.app)
    a, second, b = login(client, passwords), login(client, passwords), login(client, passwords, "synth-b")
    new = f"Updated!9{uuid4().hex}"
    assert client.post("/me/password", headers=a, json={"current_password": new, "new_password": new}).status_code == 422
    assert client.get("/me", headers=second).status_code == 200
    response = client.post("/me/password", headers=a, json={"current_password": passwords["synth-a"], "new_password": new})
    assert response.status_code == 204, response.text
    assert client.get("/me", headers=a).status_code == client.get("/me", headers=second).status_code == 401
    assert client.get("/me", headers=b).status_code == 200
    assert client.post("/auth/login", json={"identifier": "synth-a", "password": passwords["synth-a"]}).status_code == 401
    assert login(client, {**passwords, "synth-a": new})


def test_browser_managed_routing_and_safe_manual_retry(stack):
    executable = os.getenv("WMTEWI_TEST_CHROMIUM")
    if not executable:
        pytest.skip("Requires private headless Chromium and a /tewi/ production Web build")
    from playwright.sync_api import expect, sync_playwright
    from starlette.applications import Starlette
    from starlette.responses import FileResponse
    from starlette.routing import Mount, Route
    from starlette.staticfiles import StaticFiles
    import uvicorn

    factory, passwords, _, received, _, job = stack
    dist = Path(__file__).resolve().parents[1] / "apps" / "web" / "dist"
    assert (dist / "index.html").is_file(), "Build Web with VITE_APP_BASE=/tewi/ first"
    site = Starlette(routes=[
        Route("/tewi/", lambda _: FileResponse(dist / "index.html")),
        Mount("/tewi/assets", StaticFiles(directory=dist / "assets")),
        Mount("/tewi", main.app),
    ])
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(site, lifespan="off", log_level="warning", access_log=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            until = monotonic() + 5
            while not server.started and thread.is_alive() and monotonic() < until:
                sleep(0.02)
            assert server.started
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=executable, headless=True)
                try:
                    page = browser.new_page(viewport={"width": 420, "height": 850})
                    page.set_default_timeout(8000)
                    page.goto(f"http://{host}:{port}/tewi/")
                    page.get_by_label("用户名或邮箱").fill("synth-a")
                    page.get_by_label("密码", exact=True).fill(passwords["synth-a"])
                    page.get_by_role("button", name="登录", exact=True).click()
                    page.get_by_role("button", name="新建会话").click()
                    mode = page.get_by_label("模型模式")
                    expect(mode).to_have_value("LOCAL_ONLY")
                    expect(mode).to_be_enabled()
                    mode.select_option("EXTERNAL_ONLY")
                    page.get_by_text("管理外发授权与用量").click()
                    page.get_by_label("当前问题", exact=True).check()
                    page.once("dialog", lambda dialog: dialog.accept())
                    page.get_by_role("button", name="仅授权下一次").click()
                    page.get_by_label("消息内容").fill("A safe synthetic external question")
                    page.get_by_role("button", name="发送", exact=True).click()
                    expect(page.get_by_text("External contract reply")).to_be_visible()
                    assert len(received) == 1
                    page.get_by_role("button", name="记忆与知识库").click()
                    page.get_by_role("button", name="刷新后台任务").click()
                    expect(page.get_by_text("永久失败", exact=False)).to_be_visible()
                    with page.expect_response(lambda response: response.url.endswith(f"/{job}/retry")) as retried:
                        page.get_by_role("button", name="重试", exact=True).click()
                    assert retried.value.status == 200 and retried.value.json()["state"] == "pending"
                    with factory() as db:
                        task = db.get(PersonalWork, job)
                        assert (task.state, task.attempts, task.error) == ("pending", 0, None)
                finally:
                    browser.close()
            assert asyncio.run(PersonalWorkRunner(factory, ContractEmbedding()).step())
            with factory() as db:
                task = db.get(PersonalWork, job)
                assert (task.state, task.attempts) == ("completed", 1)
                assert db.get(KnowledgeDocument, task.result_id).source_uri == "retry.txt"
        finally:
            server.should_exit = True
            thread.join(8)
            assert not thread.is_alive()
