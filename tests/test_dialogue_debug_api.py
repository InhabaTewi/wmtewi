import json
from pathlib import Path
from uuid import UUID

import pytest
import httpx
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.persona.repository import PersonaRepository
from packages.dialogue_debug import DialogueDebugService
from packages.persistence.models import CharacterCard, DialogueProviderConfig, DialogueProviderProfile, DialogueSharedConfig, User
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.persona import PersonaPackage


class DebugProvider:
    name = "deterministic-debug"
    model_id = "deterministic-model"

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        return AgentResponse(speech="Deterministic debug reply.")


@pytest.fixture
def client(session, monkeypatch):
    def override_session():
        yield session

    def override_router():
        return ProviderRouter(external=DebugProvider())

    def override_knowledge():
        return None

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    PersonaRepository(session).upsert_version(PersonaPackage(persona_id="inaba", version="debug-test", display_name="Inaba", system_prompt="SYSTEM PROMPT SECRET"))
    session.commit()
    app.dependency_overrides = {dependencies.get_session: override_session, get_provider_router: override_router, get_knowledge_service: override_knowledge}
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def login(client: TestClient, username: str, admin: bool = False) -> str:
    return client.post("/auth/dev-login", json={"username": username, "admin": admin}).json()["access_token"]


def test_debug_sessions_are_admin_only_and_owner_isolated(client) -> None:
    user_token = login(client, "debug-user")
    admin_one = login(client, "debug-admin-one", admin=True)
    admin_two = login(client, "debug-admin-two", admin=True)
    path = "/admin/dialogue-lab/debug-sessions"

    assert client.post(path, json={}, headers=authorization(user_token)).status_code == 403
    assert client.post(path, json={}, headers=authorization("service-token")).status_code == 401
    created = client.post(path, json={"scope": "isolated-debug"}, headers=authorization(admin_one))
    assert created.status_code == 201
    debug_id = created.json()["id"]
    assert client.get(f"{path}/{debug_id}", headers=authorization(admin_two)).status_code == 404
    assert client.get(path, headers=authorization(admin_two)).json() == []


def test_debug_send_clear_and_safe_raw_projection(client) -> None:
    admin = login(client, "debug-admin", admin=True)
    headers = authorization(admin)
    path = "/admin/dialogue-lab/debug-sessions"
    created = client.post(path, json={}, headers=headers).json()
    debug_id = created["id"]
    secret = "USER MESSAGE SECRET"

    sent = client.post(f"{path}/{debug_id}/messages", json={"content": secret, "raw_debug": True}, headers=headers)
    assert sent.status_code == 200
    body = sent.json()
    assert body["assistant_message"] == "Deterministic debug reply."
    assert body["debug_payload_available"] is True
    assert isinstance(body["debug_payload"]["model_messages"]["content_hashes"], list)
    assert isinstance(body["debug_payload"]["model_messages"]["content_lengths"], list)
    assert secret not in sent.text
    assert "SYSTEM PROMPT SECRET" not in sent.text
    assert body["debug_payload"]["context"]["recent_message_count"] == 0
    assert body["timing"]["total_chat_ms"] >= 0

    detail = client.get(f"{path}/{debug_id}", headers=headers)
    assert detail.status_code == 200
    assert secret not in detail.text
    assert detail.json()["message_count"] == 2
    assert client.post(f"{path}/{debug_id}/clear", json={"confirm": "wrong"}, headers=headers).status_code == 422
    assert client.post(f"{path}/{debug_id}/clear", json={"confirm": "CLEAR_DEBUG_SESSION"}, headers=headers).status_code == 204
    cleared = client.get(f"{path}/{debug_id}", headers=headers).json()
    assert cleared["message_count"] == 0
    assert any(item["action"] == "clear" for item in cleared["audits"])
    assert "USER MESSAGE SECRET" not in str(cleared["audits"])


def test_debug_send_rejects_unsupported_runtime_override(client) -> None:
    admin = login(client, "debug-override-admin", admin=True)
    headers = authorization(admin)
    created = client.post("/admin/dialogue-lab/debug-sessions", json={}, headers=headers).json()
    response = client.post(f"/admin/dialogue-lab/debug-sessions/{created['id']}/messages", json={"content": "test", "provider_override": "external-openai", "model_override": "other-model"}, headers=headers)
    assert response.status_code == 409
    assert "other-model" not in response.text


def test_fixed_qa_import_is_admin_only_strict_and_precedes_provider(client, session) -> None:
    user_headers = authorization(login(client, "fixed-qa-user"))
    admin_headers = authorization(login(client, "fixed-qa-admin", admin=True))
    payload = {
        "import_version": "api-v1",
        "source": "qqbot_sanitized",
        "character_key": "inaba",
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
        "entries": [{"question": "fixed hello", "answer": "fixed reply", "match_type": "exact", "priority": 1}],
    }

    assert client.post("/admin/fixed-qa/import", json=payload, headers=user_headers).status_code == 403
    assert client.post("/admin/fixed-qa/import", json={**payload, "unexpected": True}, headers=admin_headers).status_code == 422
    imported = client.post("/admin/fixed-qa/import", json=payload, headers=admin_headers)
    assert imported.status_code == 200
    assert imported.json()["source_marker"] == "fixed_qa"

    session.add(CharacterCard(card_id="inaba", name="Inaba"))
    session.commit()
    debug = client.post("/admin/dialogue-lab/debug-sessions", json={"card_id": "inaba"}, headers=admin_headers).json()
    fixed = client.post(f"/admin/dialogue-lab/debug-sessions/{debug['id']}/messages", json={"content": "fixed hello", "raw_debug": True}, headers=admin_headers)
    fallback = client.post(f"/admin/dialogue-lab/debug-sessions/{debug['id']}/messages", json={"content": "provider fallback"}, headers=admin_headers)
    assert fixed.status_code == 200
    assert fixed.json()["response_source"] == "fixed_qa"
    assert fixed.json()["assistant_message"] == "fixed reply"
    assert fallback.status_code == 200
    assert fallback.json()["response_source"] == "provider"


def test_graph_memory_import_is_admin_only_and_returns_safe_summary(client) -> None:
    user_headers = authorization(login(client, "graph-user"))
    admin_headers = authorization(login(client, "graph-admin", admin=True))
    payload = {
        "import_version": "graph-v1",
        "source": "qqbot_sanitized",
        "character_key": "inaba",
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
        "nodes": [
            {"key": "inaba", "kind": "Character", "summary": "Enjoys tea", "topics": ["tea"]},
            {"key": "tea", "kind": "Topic", "summary": "A warm drink"},
        ],
        "relationships": [{"source_key": "inaba", "target_key": "tea", "relation": "PREFERS"}],
    }

    assert client.post("/admin/graph-memory/import", json=payload, headers=user_headers).status_code == 403
    imported = client.post("/admin/graph-memory/import", json=payload, headers=admin_headers)
    assert imported.status_code == 200
    assert imported.json()["adapter_status"] == "in_memory_candidate_only"
    queried = client.get("/admin/graph-memory/inaba", params={"topic": "tea"}, headers=admin_headers)
    assert queried.status_code == 200
    assert queried.json()["summaries"] == ["Enjoys tea"]


def test_graphiti_fixture_import_is_admin_only_and_projects_to_debug(client, session) -> None:
    fixture = json.loads((Path(__file__).parent / "fixtures" / "inaba_miyume_graphiti_sanitized_sample.json").read_text())
    user_headers = authorization(login(client, "graphiti-viewer"))
    admin_headers = authorization(login(client, "graphiti-admin", admin=True))
    path = "/admin/import/inaba-miyume/graphiti-memory"
    assert client.post(path, json=fixture).status_code == 401
    assert client.post(path, json=fixture, headers=user_headers).status_code == 403
    imported = client.post(path, json=fixture, headers=admin_headers)
    assert imported.status_code == 200
    assert imported.json()["source_marker"] == "graph_memory"
    assert "redacted_metadata" not in imported.text
    assert client.post(path, json={**fixture, "unsafe": True}, headers=admin_headers).status_code == 422
    session.add(CharacterCard(card_id="inaba-miyume", name="Inaba Miyume"))
    session.commit()
    debug = client.post("/admin/dialogue-lab/debug-sessions", json={"card_id": "inaba-miyume"}, headers=admin_headers).json()
    result = client.post(f"/admin/dialogue-lab/debug-sessions/{debug['id']}/messages", json={"content": "tea"}, headers=admin_headers)
    assert result.status_code == 200
    assert result.json()["graph_memory_context"]["source_marker"] == "graph_memory"


@pytest.mark.asyncio
async def test_approved_model_override_is_single_send_only(session) -> None:
    observed_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        observed_models.append(json.loads(request.content)["model"])
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"speech":"Override reply."}'}}]})

    actor = User(display_name="Override admin", username="override-direct", is_admin=True)
    profile = DialogueProviderProfile(profile_id="debug-profile", name="Debug", is_active=True, status="active")
    session.add_all([actor, profile])
    session.flush()
    session.add_all([
        DialogueSharedConfig(active_profile_id=profile.id),
        DialogueProviderConfig(profile_id=profile.id, provider_id="external-openai", default_model="base-model", model_catalog=["base-model", "one-shot-model"]),
    ])
    PersonaRepository(session).upsert_version(PersonaPackage(persona_id="inaba", version="override-test", display_name="Inaba", system_prompt="SECRET PROMPT"))
    session.commit()
    provider = ExternalOpenAIProvider(base_url="https://debug.invalid", api_key="server-only-key", model_id="base-model", transport=httpx.MockTransport(handler))
    service = DialogueDebugService(session, ProviderRouter(external=provider), None)
    debug = service.create(actor, "one-shot", None)

    result = await service.send(str(debug.id), "raw user secret", "external-openai", "one-shot-model", True, actor)

    assert observed_models == ["one-shot-model"]
    assert provider.model_id == "base-model"
    assert result.model_id == "one-shot-model"
    assert "raw user secret" not in str(result.debug_payload)
    assert "server-only-key" not in str(result.debug_payload)