import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.channels.outbound import NapCatHttpQQOutboundSender, QQOutboundError, QQOutboundResult
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persona.repository import PersonaRepository
from packages.persistence.models import ChannelEvent, Message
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
        return AgentResponse(speech="Outbound deterministic reply.")


class RecordingSender:
    def __init__(self, failure_code: str | None = None) -> None:
        self.calls: list[tuple[str, str, str]] = []
        self.failure_code = failure_code

    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult:
        self.calls.append(("private", user_id, text))
        if self.failure_code:
            raise QQOutboundError(self.failure_code)
        return QQOutboundResult(enabled=True, status="sent")

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult:
        self.calls.append(("group", group_id, text))
        if self.failure_code:
            raise QQOutboundError(self.failure_code)
        return QQOutboundResult(enabled=True, status="sent")


def qq_headers() -> dict[str, str]:
    return {"Authorization": "Bearer qq-channel-token"}


def event(message_id: int, *, group: bool = False) -> dict:
    payload = {
        "post_type": "message",
        "message_type": "group" if group else "private",
        "user_id": 10001,
        "message_id": message_id,
        "time": 1_727_800_000,
        "message": "Outbound message",
        "sender": {"nickname": "QQ-10001"},
    }
    if group:
        payload["group_id"] = 9001
    return payload


@pytest.fixture
def client(session, monkeypatch):
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="qq-outbound-test",
            display_name="Inaba",
            system_prompt="Answer deterministically for tests.",
        )
    )
    session.commit()
    knowledge = KnowledgeService(session, HashEmbeddingProvider())

    def override_session():
        yield session

    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-channel-token"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-token"))
    monkeypatch.setattr(dependencies.settings, "qq_outbound_enabled", True)
    app.dependency_overrides = {
        dependencies.get_session: override_session,
        get_provider_router: lambda: ProviderRouter(external=DeterministicProvider()),
        get_knowledge_service: lambda: knowledge,
    }
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_outbound_private_and_group_use_sender_once_per_event(client, session) -> None:
    sender = RecordingSender()
    app.dependency_overrides[dependencies.get_qq_outbound_sender] = lambda: sender

    private = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event(1))
    group = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event(2, group=True))

    assert private.json() == {"action": "reply", "message": "Outbound deterministic reply.", "outbound": {"enabled": True, "status": "sent"}}
    assert group.json()["outbound"] == {"enabled": True, "status": "sent"}
    assert sender.calls == [
        ("private", "10001", "Outbound deterministic reply."),
        ("group", "9001", "Outbound deterministic reply."),
    ]
    events = session.scalars(select(ChannelEvent).order_by(ChannelEvent.message_id)).all()
    assert [item.outbound_status for item in events] == ["sent", "sent"]
    assert all(item.outbound_sent_at is not None for item in events)


def test_outbound_failure_preserves_reply_and_duplicate_does_not_resend(client, session) -> None:
    sender = RecordingSender(failure_code="http_500")
    app.dependency_overrides[dependencies.get_qq_outbound_sender] = lambda: sender

    first = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event(3))
    duplicate = client.post("/channels/qq/onebot/events", headers=qq_headers(), json=event(3))

    assert first.json() == {"action": "reply", "message": "Outbound deterministic reply.", "outbound": {"enabled": True, "status": "failed"}}
    assert duplicate.json()["outbound"] == {"enabled": True, "status": "skipped_duplicate"}
    assert len(sender.calls) == 1
    stored_event = session.scalar(select(ChannelEvent))
    assert stored_event is not None
    assert stored_event.status == "replied"
    assert stored_event.outbound_status == "failed:http_500"
    assert stored_event.outbound_error_code == "http_500"
    assert len(session.scalars(select(Message).where(Message.session_id == "qq:private:10001")).all()) == 2


@pytest.mark.asyncio
async def test_napcat_http_sender_uses_bearer_header_without_exposing_token() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"status": "ok"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    sender = NapCatHttpQQOutboundSender(
        base_url="http://napcat.test/api",
        access_token=SecretStr("napcat-secret"),
        timeout_seconds=1,
        client=client,
    )
    private = await sender.send_private_text("10001", "hello")
    group = await sender.send_group_text("9001", "world")
    await client.aclose()

    assert private == QQOutboundResult(enabled=True, status="sent")
    assert group == QQOutboundResult(enabled=True, status="sent")
    assert [request.url.path for request in requests] == ["/api/send_private_msg", "/api/send_group_msg"]
    assert all(request.headers["Authorization"] == "Bearer napcat-secret" for request in requests)
    assert "napcat-secret" not in str(private)