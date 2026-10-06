from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persona.repository import PersonaRepository
from packages.persistence.models import InteractionTrace, Message, SessionRecord
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.persona import PersonaPackage


class DeterministicProvider:
    name = "deterministic-provider"
    model_id = "deterministic-model"

    async def health(self) -> bool:
        return True

    async def generate(self, messages: list[dict[str, str]], response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        del messages, response_schema, trace_id
        return AgentResponse(speech="Deterministic assistant reply.")


@pytest.fixture
def client(session, monkeypatch):
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="user-chat-test",
            display_name="Inaba",
            system_prompt="Answer deterministically for tests.",
        )
    )
    session.commit()
    provider = DeterministicProvider()
    knowledge = KnowledgeService(session, HashEmbeddingProvider())

    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    app.dependency_overrides = {
        dependencies.get_session: override_session,
        get_provider_router: lambda: ProviderRouter(external=provider),
        get_knowledge_service: lambda: knowledge,
    }
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def login(client: TestClient, username: str) -> str:
    response = client.post("/auth/dev-login", json={"username": username})

    assert response.status_code == 200
    return response.json()["access_token"]


def authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_session(client: TestClient, token: str) -> str:
    response = client.post("/user/sessions", headers=authorization(token), json={})

    assert response.status_code == 201
    return response.json()["id"]


def test_user_can_send_message_and_receive_persisted_assistant_reply(client, session) -> None:
    token = login(client, "chat-owner")
    session_id = create_session(client, token)
    record = session.get(SessionRecord, session_id)
    assert record is not None
    record.updated_at = datetime(2000, 1, 1, tzinfo=UTC)
    session.commit()

    response = client.post(
        f"/user/sessions/{session_id}/messages",
        headers=authorization(token),
        json={"content": "  Tell me something useful.  ", "metadata": {"client": "test"}},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["session_id"] == session_id
    assert payload["user_message"]["content"] == "Tell me something useful."
    assert payload["assistant_message"]["content"] == "Deterministic assistant reply."
    assert payload["trace_id"]
    assert payload["provider"] == "deterministic-provider"
    assert payload["runtime_mode"] == "api"

    messages = session.scalars(select(Message).where(Message.session_id == session_id).order_by(Message.created_at)).all()
    assert [(message.role, message.content) for message in messages] == [
        ("user", "Tell me something useful."),
        ("assistant", "Deterministic assistant reply."),
    ]
    assert len(session.scalars(select(InteractionTrace)).all()) == 1
    session.refresh(record)
    assert record.title == "Tell me something useful."
    assert record.updated_at.year != 2000

    history = client.get(f"/user/sessions/{session_id}/messages", headers=authorization(token))
    assert history.status_code == 200
    assert [message["role"] for message in history.json()] == ["user", "assistant"]


def test_user_chat_enforces_ownership_and_token_boundaries(client) -> None:
    owner_token = login(client, "chat-owner")
    other_token = login(client, "chat-other")
    session_id = create_session(client, owner_token)

    assert client.post(f"/user/sessions/{session_id}/messages", json={"content": "Hello"}).status_code == 401
    assert (
        client.post(
            f"/user/sessions/{session_id}/messages",
            headers=authorization("service-token"),
            json={"content": "Hello"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"/user/sessions/{session_id}/messages",
            headers=authorization(other_token),
            json={"content": "Hello"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/user/sessions/missing/messages",
            headers=authorization(owner_token),
            json={"content": "Hello"},
        ).status_code
        == 404
    )


def test_user_chat_rejects_blank_and_oversized_content(client) -> None:
    token = login(client, "chat-validation")
    session_id = create_session(client, token)

    assert (
        client.post(
            f"/user/sessions/{session_id}/messages",
            headers=authorization(token),
            json={"content": "   "},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/user/sessions/{session_id}/messages",
            headers=authorization(token),
            json={"content": "x" * 8001},
        ).status_code
        == 422
    )