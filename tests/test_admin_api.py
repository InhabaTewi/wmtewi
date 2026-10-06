from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.persistence.models import (
    InteractionTrace,
    KnowledgeDocument,
    MemoryAtomRecord,
    Message,
    PersonaVersion,
    SessionRecord,
    WorkerNode,
)


@pytest.fixture
def client(session, monkeypatch):
    def override_session():
        yield session

    async def readiness():
        return {"status": "ready", "database": "ok", "persona": "ok", "llm": "healthy", "embedding": "healthy"}

    async def llm_readiness():
        return "healthy"

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    monkeypatch.setattr(dependencies, "readiness_report", readiness)
    monkeypatch.setattr(dependencies, "check_llm_readiness", llm_readiness)
    app.dependency_overrides[dependencies.get_session] = override_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login(client: TestClient, username: str, admin: bool = False) -> str:
    response = client.post("/auth/dev-login", json={"username": username, "admin": admin})

    assert response.status_code == 200
    assert response.json()["user"]["is_admin"] is admin
    return response.json()["access_token"]


def test_admin_routes_require_an_admin_user_and_reject_service_tokens(client) -> None:
    user_token = login(client, "normal-user")
    admin_token = login(client, "admin-user", admin=True)

    assert client.get("/admin/overview").status_code == 401
    assert client.get("/admin/overview", headers=authorization(user_token)).status_code == 403
    assert client.get("/admin/overview", headers=authorization("service-token")).status_code == 401
    assert client.get("/admin/overview", headers=authorization(admin_token)).status_code == 200


def test_dev_admin_login_is_disabled_with_dev_auth(session, monkeypatch) -> None:
    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", False)
    app.dependency_overrides[dependencies.get_session] = override_session
    try:
        response = TestClient(app).post("/auth/dev-login", json={"username": "admin", "admin": True})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_admin_read_only_resources_are_redacted(client, session) -> None:
    admin_token = login(client, "admin-seed", admin=True)
    admin_id = UUID(client.get("/me", headers=authorization(admin_token)).json()["id"])
    now = datetime.now(UTC)
    session.add_all(
        [
            PersonaVersion(
                persona_id="inaba",
                version="admin-test",
                display_name="Inaba",
                system_prompt="PERSONA PROMPT SECRET",
                is_active=True,
            ),
            KnowledgeDocument(source_uri="admin-test.md", sha256="a" * 64, version=1, content="Knowledge preview text", is_active=True),
            MemoryAtomRecord(
                type="preference",
                scope="user",
                content="Memory preview text",
                importance=0.5,
                confidence=0.5,
                confirmed=True,
                source_runtime_mode="api",
            ),
            SessionRecord(
                id="admin-session",
                channel="web",
                user_id=str(admin_id),
                owner_user_id=admin_id,
                title="Admin session",
            ),
            Message(session_id="admin-session", role="user", content="Last message preview", trace_id=None),
            WorkerNode(
                worker_id="worker-admin",
                node_name="worker-admin",
                status="ONLINE",
                capabilities=["llm.inference"],
                last_heartbeat_at=now,
                last_seen_at=now,
            ),
            InteractionTrace(
                id=uuid4(),
                event_id=uuid4(),
                payload={
                    "provider": "safe-provider",
                    "final_provider": "safe-provider",
                    "fallback_attempted": False,
                    "timing": {"total_chat_ms": 12},
                    "response": {"speech": "TRACE RESPONSE SECRET"},
                    "memory_ids": ["private-memory"],
                },
            ),
        ]
    )
    session.commit()

    overview = client.get("/admin/overview", headers=authorization(admin_token))
    assert overview.status_code == 200
    assert overview.json()["session_count"] == 1
    assert overview.json()["trace_count"] == 1
    assert "service-token" not in overview.text

    workers = client.get("/admin/workers", headers=authorization(admin_token))
    assert workers.status_code == 200
    assert workers.json()[0]["worker_id"] == "worker-admin"

    provider = client.get("/admin/provider", headers=authorization(admin_token))
    assert provider.status_code == 200
    assert "base_url" not in provider.json()
    assert "api_key" not in provider.json()

    knowledge = client.get("/admin/knowledge", headers=authorization(admin_token))
    memory = client.get("/admin/memory", headers=authorization(admin_token))
    persona = client.get("/admin/persona", headers=authorization(admin_token))
    sessions = client.get("/admin/sessions", headers=authorization(admin_token))
    traces = client.get("/admin/traces", headers=authorization(admin_token))
    assert knowledge.status_code == memory.status_code == persona.status_code == sessions.status_code == traces.status_code == 200
    assert knowledge.json()[0]["preview"] == "Knowledge preview text"
    assert memory.json()[0]["preview"] == "Memory preview text"
    assert "system_prompt" not in persona.json()[0]
    assert sessions.json()[0]["last_message_preview"] == "Last message preview"
    assert traces.json()[0]["provider"] == "safe-provider"
    assert "TRACE RESPONSE SECRET" not in traces.text
    assert "private-memory" not in traces.text


def test_dialogue_lab_projections_are_admin_only_and_redacted(client, monkeypatch) -> None:
    user_token = login(client, "dialogue-user")
    admin_token = login(client, "dialogue-admin", admin=True)
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-channel-secret"))
    monkeypatch.setattr(dependencies.settings, "qq_napcat_access_token", SecretStr("napcat-secret"))

    paths = [
        "/admin/dialogue-lab/capabilities",
        "/admin/dialogue-lab/overview",
        "/admin/dialogue-lab/personas",
        "/admin/dialogue-lab/model-runtime",
        "/admin/dialogue-lab/memory",
        "/admin/dialogue-lab/knowledge",
        "/admin/dialogue-lab/debug-context",
        "/admin/dialogue-lab/qq-channel",
        "/admin/dialogue-lab/traces",
    ]
    for path in paths:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=authorization(user_token)).status_code == 403
        assert client.get(path, headers=authorization("service-token")).status_code == 401

    capabilities = client.get("/admin/dialogue-lab/capabilities", headers=authorization(admin_token))
    overview = client.get("/admin/dialogue-lab/overview", headers=authorization(admin_token))
    runtime = client.get("/admin/dialogue-lab/model-runtime", headers=authorization(admin_token))
    debug_context = client.get("/admin/dialogue-lab/debug-context", headers=authorization(admin_token))
    qq_channel = client.get("/admin/dialogue-lab/qq-channel", headers=authorization(admin_token))

    assert capabilities.status_code == overview.status_code == runtime.status_code == debug_context.status_code == qq_channel.status_code == 200
    assert len(capabilities.json()) >= 30
    assert {"character_card_library", "trace_timing_view", "qq_runtime_control"} <= {item["id"] for item in capabilities.json()}
    assert overview.json()["capability_count"] == len(capabilities.json())
    assert runtime.json()["provider"]["mode"] == "cloud"
    assert debug_context.json()["raw_request_available"] is False
    assert qq_channel.json()["runtime_control_available"] is False
    payload = " ".join(response.text for response in (capabilities, overview, runtime, debug_context, qq_channel))
    assert "qq-channel-secret" not in payload
    assert "napcat-secret" not in payload