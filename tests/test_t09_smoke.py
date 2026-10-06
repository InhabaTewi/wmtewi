from pydantic import BaseModel, SecretStr
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persona.repository import PersonaRepository
from packages.persistence.models import ChannelEvent, Message, SessionRecord
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.persona import PersonaPackage


class T09DeterministicProvider:
    name = "t09-smoke-provider"
    model_id = "t09-smoke-model"

    async def health(self) -> bool:
        return True

    async def generate(self, messages: list[dict[str, str]], response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        del messages, response_schema, trace_id
        return AgentResponse(speech="T09 smoke assistant reply.")


def _authorization(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _qq_event(message_id: int, *, group: bool = False) -> dict:
    event = {
        "post_type": "message",
        "message_type": "group" if group else "private",
        "user_id": 10001,
        "message_id": message_id,
        "time": 1_727_800_000,
        "message": "T09 smoke QQ message",
        "sender": {"nickname": "T09 QQ"},
    }
    if group:
        event["group_id"] = 9001
    return event


def test_t09_composition_smoke(session, monkeypatch) -> None:
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="t09-smoke",
            display_name="Inaba",
            system_prompt="Use the deterministic test provider.",
        )
    )
    session.commit()
    provider = T09DeterministicProvider()
    knowledge = KnowledgeService(session, HashEmbeddingProvider())

    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "enable_dev_auth", True)
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("t09-qq-token"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("t09-service-token"))
    app.dependency_overrides = {
        dependencies.get_session: override_session,
        get_provider_router: lambda: ProviderRouter(external=provider),
        get_knowledge_service: lambda: knowledge,
    }
    try:
        with TestClient(app) as client:
            user_login = client.post("/auth/dev-login", json={"username": "t09-user"})
            assert user_login.status_code == 200
            user_token = user_login.json()["access_token"]
            created = client.post("/user/sessions", headers=_authorization(user_token), json={})
            assert created.status_code == 201
            session_id = created.json()["id"]
            sent = client.post(
                f"/user/sessions/{session_id}/messages",
                headers=_authorization(user_token),
                json={"content": "T09 web message"},
            )
            assert sent.status_code == 200
            assert sent.json()["assistant_message"]["content"] == "T09 smoke assistant reply."
            history = client.get(f"/user/sessions/{session_id}/messages", headers=_authorization(user_token))
            assert [item["role"] for item in history.json()] == ["user", "assistant"]

            admin_login = client.post("/auth/dev-login", json={"username": "t09-admin", "admin": True})
            admin_token = admin_login.json()["access_token"]
            overview = client.get("/admin/overview", headers=_authorization(admin_token))
            assert overview.status_code == 200
            assert overview.json()["session_count"] == 1
            assert client.get("/admin/overview", headers=_authorization(user_token)).status_code == 403

            qq_headers = {"Authorization": "Bearer t09-qq-token"}
            private = client.post("/channels/qq/onebot/events", headers=qq_headers, json=_qq_event(1))
            duplicate = client.post("/channels/qq/onebot/events", headers=qq_headers, json=_qq_event(1))
            group = client.post("/channels/qq/onebot/events", headers=qq_headers, json=_qq_event(2, group=True))
            assert private.json() == {"action": "reply", "message": "T09 smoke assistant reply.", "outbound": {"enabled": False, "status": "noop"}}
            assert duplicate.json() == {"action": "reply", "message": "T09 smoke assistant reply.", "outbound": {"enabled": False, "status": "skipped_duplicate"}}
            assert group.json()["action"] == "reply"
    finally:
        app.dependency_overrides.clear()

    records = {record.id for record in session.scalars(select(SessionRecord).where(SessionRecord.channel == "qq")).all()}
    assert records == {"qq:private:10001", "qq:group:9001:user:10001"}
    assert len(session.scalars(select(ChannelEvent)).all()) == 2
    private_messages = session.scalars(select(Message).where(Message.session_id == "qq:private:10001")).all()
    assert len(private_messages) == 2