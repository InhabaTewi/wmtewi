from pydantic import BaseModel, SecretStr
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persona.repository import PersonaRepository
from packages.persistence.models import ChannelEvent, Message, OAuthAccount, SessionRecord, User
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
        return AgentResponse(speech="QQ deterministic reply.")


def qq_headers(token: str = "qq-channel-token") -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def private_event(user_id: int, message_id: int, message: str = "Hello from QQ") -> dict:
    return {
        "post_type": "message",
        "message_type": "private",
        "user_id": user_id,
        "message_id": message_id,
        "time": 1_727_800_000,
        "message": message,
        "raw_message": message,
        "sender": {"nickname": f"QQ-{user_id}"},
    }


@pytest.fixture
def client(session, monkeypatch):
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="qq-channel-test",
            display_name="Inaba",
            system_prompt="Answer deterministically for tests.",
        )
    )
    session.commit()
    provider = DeterministicProvider()
    knowledge = KnowledgeService(session, HashEmbeddingProvider())

    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-channel-token"))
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


def test_qq_webhook_requires_a_distinct_channel_token(client) -> None:
    event = private_event(10001, 1)

    assert client.post("/channels/qq/onebot/events", json=event).status_code == 401
    assert client.post("/channels/qq/onebot/events", headers=qq_headers("wrong"), json=event).status_code == 401
    assert client.post("/channels/qq/onebot/events", headers=qq_headers("service-token"), json=event).status_code == 401
    assert client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event).status_code == 200


def test_qq_webhook_valid_auth_reaches_safe_body_validation(client) -> None:
    response = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=[])

    assert response.status_code == 422
    assert "qq-channel-token" not in response.text


def test_private_text_creates_and_reuses_qq_user_and_owned_session(client, session) -> None:
    first = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=private_event(10001, 11))
    second = client.post(
        "/channels/qq/onebot/events", headers=qq_headers(), json=private_event(10001, 12, "Second QQ message")
    )

    assert first.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "noop"}}
    assert second.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "noop"}}
    account = session.scalar(
        select(OAuthAccount).where(OAuthAccount.provider == "qq", OAuthAccount.provider_subject == "10001")
    )
    assert account is not None
    user = session.get(User, account.user_id)
    assert user is not None
    assert user.auth_type == "channel"
    sessions = session.scalars(select(SessionRecord).where(SessionRecord.channel == "qq")).all()
    assert len(sessions) == 1
    assert sessions[0].id == "qq:private:10001"
    assert sessions[0].owner_user_id == user.id
    assert sessions[0].channel_user_key == "10001"
    assert len(session.scalars(select(Message).where(Message.session_id == sessions[0].id)).all()) == 4


def test_qq_users_and_group_messages_use_isolated_owned_sessions(client, session) -> None:
    assert client.post("/channels/qq/onebot/events", headers=qq_headers(), json=private_event(10001, 21)).status_code == 200
    assert client.post("/channels/qq/onebot/events", headers=qq_headers(), json=private_event(10002, 22)).status_code == 200
    group_event = {
        **private_event(10001, 23, "Group hello"),
        "message_type": "group",
        "group_id": 9001,
        "sender": {"card": "Group card", "nickname": "QQ-10001"},
    }
    assert client.post("/channels/qq/onebot/events", headers=qq_headers(), json=group_event).json()["action"] == "reply"

    records = {record.id: record for record in session.scalars(select(SessionRecord).where(SessionRecord.channel == "qq")).all()}
    assert set(records) == {"qq:private:10001", "qq:private:10002", "qq:group:9001:user:10001"}
    assert records["qq:private:10001"].owner_user_id == records["qq:group:9001:user:10001"].owner_user_id
    assert records["qq:private:10001"].owner_user_id != records["qq:private:10002"].owner_user_id


def test_duplicate_onebot_event_returns_saved_reply_without_duplicate_messages(client, session) -> None:
    event = private_event(10001, 31)
    first = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event)
    second = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event)

    assert first.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "noop"}}
    assert second.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "skipped_duplicate"}}
    record = session.get(SessionRecord, "qq:private:10001")
    assert record is not None
    assert len(session.scalars(select(Message).where(Message.session_id == record.id)).all()) == 2
    events = session.scalars(select(ChannelEvent).where(ChannelEvent.channel == "qq")).all()
    assert len(events) == 1
    assert events[0].raw_event_id == "message:31"
    assert events[0].status == "replied"


def test_event_without_message_id_uses_a_deterministic_deduplication_hash(client, session) -> None:
    event = private_event(10001, 32)
    event.pop("message_id")
    first = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event)
    second = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event)

    assert first.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "noop"}}
    assert second.json() == {"action": "reply", "message": "QQ deterministic reply.", "outbound": {"enabled": False, "status": "skipped_duplicate"}}
    record = session.get(SessionRecord, "qq:private:10001")
    assert record is not None
    assert len(session.scalars(select(Message).where(Message.session_id == record.id)).all()) == 2
    event_record = session.scalar(select(ChannelEvent))
    assert event_record is not None
    assert event_record.raw_event_id.startswith("sha256:")


def test_non_message_and_non_text_onebot_events_are_not_sent_to_chat(client, session) -> None:
    ignored = client.post(
        "/channels/qq/onebot/events",
        headers=qq_headers(),
        json={"post_type": "meta_event", "time": 1_727_800_000},
    )
    unsupported = client.post(
        "/channels/qq/onebot/events",
        headers=qq_headers(),
        json={**private_event(10001, 41), "message": [{"type": "image", "data": {"file": "x.jpg"}}]},
    )
    blank = client.post(
        "/channels/qq/onebot/events", headers=qq_headers(), json={**private_event(10001, 42), "message": "   "}
    )

    assert ignored.json() == {"action": "ignored"}
    assert unsupported.json() == {"action": "unsupported"}
    assert blank.json() == {"action": "ignored"}
    assert session.scalars(select(ChannelEvent)).all() == []