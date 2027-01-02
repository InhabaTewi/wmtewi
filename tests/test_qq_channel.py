"""QQ (OneBot/NapCat) channel offline validation.

Covers the inbound adapter, the outbound NapCat HTTP sender, the inbound
authorization guard, and the end-to-end QQ channel service flow (dedup,
persona binding, reply, outbound status) against an in-memory SQLite DB.
"""
import asyncio
import json
from types import SimpleNamespace
import httpx
import pytest
from fastapi import HTTPException
from pydantic import BaseModel, SecretStr
from sqlalchemy import select
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.channels.outbound import (
    NapCatHttpQQOutboundSender,
    QQOutboundError,
    QQOutboundResult,
)
from packages.channels.qq import (
    QQChannelService,
    cancel_onebot_recalled_event,
    onebot_to_channel_message,
    outbound_error_code,
)
from packages.persona.repository import PersonaRepository
from packages.persistence.models import Base, ChannelEvent, CharacterCard, CharacterScopeBinding
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.channel import ChannelMessage
from packages.schemas.persona import PersonaPackage
from packages.schemas.qq import OneBotEvent, OneBotMessageSegment, OneBotSender


# ---------------------------------------------------------------------------
# Inbound adapter: onebot_to_channel_message
# ---------------------------------------------------------------------------
def test_onebot_private_text_message():
    event = OneBotEvent(
        post_type="message", message_type="private", user_id=12345,
        message_id=99, time=1700000000, message="你好",
        sender=OneBotSender(nickname="Tester"),
    )
    adapted = onebot_to_channel_message(event)
    assert adapted.action == "reply"
    assert adapted.message.channel == "qq"
    assert adapted.message.channel_user_key == "12345"
    assert adapted.message.channel_session_key == "private:12345"
    assert adapted.message.content == "你好"
    assert adapted.message.raw_event_id == "onebot:v11:bot:unknown:private:12345:message:99"
    assert adapted.display_name == "Tester"
    assert adapted.message_id == "99"
    assert adapted.outbound_kind == "private"
    assert adapted.outbound_target == "12345"


def test_onebot_group_text_message_prefers_card_name():
    event = OneBotEvent(
        post_type="message", self_id=900, message_type="group", user_id=7, group_id=100,
        message_id=5,
        message=[
            OneBotMessageSegment(type="at", data={"qq": "900"}),
            OneBotMessageSegment(type="text", data={"text": "在吗"}),
        ],
        sender=OneBotSender(card="未梦小助手", nickname="小号"),
    )
    adapted = onebot_to_channel_message(
        event, group_enabled=True, group_allowlist={"100"}, require_group_mention=True,
    )
    assert adapted.message.channel_session_key == "group:100:user:7"
    assert adapted.outbound_kind == "group"
    assert adapted.outbound_target == "100"
    assert adapted.display_name == "未梦小助手"
    assert adapted.mention_user_id == "7"


def test_onebot_ignores_non_message_post_type():
    event = OneBotEvent(post_type="notice", message_type="private", user_id=1, message="hi")
    adapted = onebot_to_channel_message(event)
    assert adapted.action == "ignored"
    assert adapted.message is None


def test_onebot_rejects_cq_code_string():
    event = OneBotEvent(
        post_type="message", message_type="private", user_id=1, message="[CQ:image,file=abc]",
    )
    adapted = onebot_to_channel_message(event)
    assert adapted.action == "unsupported"
    assert adapted.message is None


def test_onebot_ignores_blank_content():
    event = OneBotEvent(post_type="message", message_type="private", user_id=1, message="   ")
    assert onebot_to_channel_message(event).action == "ignored"


def test_onebot_ignores_group_without_group_id():
    event = OneBotEvent(post_type="message", message_type="group", user_id=1, message="hi")
    assert onebot_to_channel_message(event).action == "ignored"


def test_onebot_group_requires_explicit_enable_allowlist_and_mention():
    event = OneBotEvent(
        post_type="message", self_id=900, message_type="group",
        user_id=7, group_id=100, message="在吗",
    )
    assert onebot_to_channel_message(event, group_enabled=True, group_allowlist={"100"}).action == "ignored"
    assert onebot_to_channel_message(
        event, group_enabled=True, group_allowlist={"200"}, require_group_mention=False,
    ).action == "ignored"


def test_onebot_ignores_self_and_known_bot_messages():
    own = OneBotEvent(
        post_type="message", self_id=900, message_type="private", user_id=900, message="loop",
    )
    other_bot = OneBotEvent(
        post_type="message", self_id=900, message_type="private", user_id=901, message="bot",
    )
    assert onebot_to_channel_message(own).action == "ignored"
    assert onebot_to_channel_message(other_bot, known_bot_user_ids={"901"}).action == "ignored"


def test_onebot_namespaces_message_id_by_bot_and_conversation():
    private = OneBotEvent(
        post_type="message", self_id=900, message_type="private", user_id=7,
        message_id=5, message="hi",
    )
    group = OneBotEvent(
        post_type="message", self_id=900, message_type="group", user_id=7,
        group_id=100, message_id=5, message="hi",
    )
    private_message = onebot_to_channel_message(private).message
    group_message = onebot_to_channel_message(
        group, group_enabled=True, group_allowlist={"100"}, require_group_mention=False,
    ).message
    assert private_message.raw_event_id != group_message.raw_event_id


def test_onebot_extracts_mention_and_reply_segments():
    event = OneBotEvent(
        post_type="message", self_id=900, message_type="group", user_id=7,
        group_id=100, message_id=6,
        message=[
            OneBotMessageSegment(type="reply", data={"id": "5"}),
            OneBotMessageSegment(type="at", data={"qq": "900"}),
            OneBotMessageSegment(type="text", data={"text": " 你好"}),
        ],
    )
    adapted = onebot_to_channel_message(
        event, group_enabled=True, group_allowlist={"100"}, require_group_mention=True,
    )
    assert adapted.message.content == "你好"
    assert adapted.reply_to_message_id == "5"


def test_onebot_concatenates_text_segments():
    event = OneBotEvent(
        post_type="message", message_type="private", user_id=1,
        message=[
            OneBotMessageSegment(type="text", data={"text": "分段"}),
            OneBotMessageSegment(type="text", data={"text": "文本"}),
        ],
    )
    adapted = onebot_to_channel_message(event)
    assert adapted.message.content == "分段文本"


def test_onebot_rejects_mixed_segments_with_non_text():
    event = OneBotEvent(
        post_type="message", message_type="private", user_id=1,
        message=[
            OneBotMessageSegment(type="text", data={"text": "hi"}),
            OneBotMessageSegment(type="image", data={}),
        ],
    )
    assert onebot_to_channel_message(event).action == "unsupported"


def test_outbound_error_code_extracts_suffix():
    assert outbound_error_code(QQOutboundResult(enabled=True, status="failed:timeout")) == "timeout"
    assert outbound_error_code(QQOutboundResult(enabled=True, status="sent")) is None


# ---------------------------------------------------------------------------
# Outbound sender: NapCatHttpQQOutboundSender
# ---------------------------------------------------------------------------
def _napcat_sender(handler):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return NapCatHttpQQOutboundSender(
        base_url="http://127.0.0.1:3000",
        access_token="napcat-token",
        timeout_seconds=5.0,
        client=client,
    )


@pytest.mark.asyncio
async def test_napcat_private_send_success():
    captured = {}

    def ok(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers["Authorization"]
        captured["json"] = request.read().decode("utf-8")
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 88}})

    sender = _napcat_sender(ok)
    result = await sender.send_private_text("u1", "你好")
    assert result == QQOutboundResult(enabled=True, status="sent", message_id="88")
    assert captured["url"] == "http://127.0.0.1:3000/send_private_msg"
    assert captured["auth"] == "Bearer napcat-token"
    assert '"user_id":"u1"' in captured["json"]
    assert '"text":"你好"' in captured["json"]


@pytest.mark.asyncio
async def test_napcat_group_send_uses_typed_reply_and_mention_segments():
    captured = {}

    def ok(request: httpx.Request) -> httpx.Response:
        captured["payload"] = request.read().decode("utf-8")
        return httpx.Response(200, json={"status": "ok", "retcode": 0, "data": {"message_id": 88}})

    result = await _napcat_sender(ok).send_group_text(
        "100", "你好", mention_user_id="7", reply_to_message_id="6",
    )
    assert result.status == "sent"
    payload = json.loads(captured["payload"])
    assert payload["message"] == [
        {"type": "reply", "data": {"id": "6"}},
        {"type": "at", "data": {"qq": "7"}},
        {"type": "text", "data": {"text": "你好"}},
    ]


@pytest.mark.asyncio
async def test_napcat_rejects_onebot_api_failure_even_when_http_succeeds():
    def api_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "failed", "retcode": 100, "data": None})

    with pytest.raises(QQOutboundError) as exc:
        await _napcat_sender(api_error).send_private_text("u1", "hi")
    assert exc.value.code == "api_rejected"


@pytest.mark.asyncio
async def test_napcat_timeout_maps_to_timeout_code():
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timeout", request=request)

    with pytest.raises(QQOutboundError) as exc:
        await _napcat_sender(timeout).send_private_text("u1", "hi")
    assert exc.value.code == "timeout"


@pytest.mark.asyncio
async def test_napcat_http_error_maps_to_http_status_code():
    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    with pytest.raises(QQOutboundError) as exc:
        await _napcat_sender(server_error).send_group_text("g1", "hi")
    assert exc.value.code == "http_500"


@pytest.mark.asyncio
async def test_napcat_connect_error_maps_to_request_error():
    def connect_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    with pytest.raises(QQOutboundError) as exc:
        await _napcat_sender(connect_error).send_private_text("u1", "hi")
    assert exc.value.code == "request_error"


# ---------------------------------------------------------------------------
# Inbound authorization guard
# ---------------------------------------------------------------------------
def test_qq_authorization_requires_configured_token(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", None)
    with pytest.raises(HTTPException) as exc:
        dependencies.require_qq_channel_authorization("Bearer anything")
    assert exc.value.status_code == 401


def test_qq_authorization_rejects_missing_header(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-secret"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-secret"))
    with pytest.raises(HTTPException) as exc:
        dependencies.require_qq_channel_authorization(None)
    assert exc.value.status_code == 401


def test_qq_authorization_rejects_service_token(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("shared"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("shared"))
    with pytest.raises(HTTPException) as exc:
        dependencies.require_qq_channel_authorization("Bearer shared")
    assert exc.value.status_code == 401


def test_qq_authorization_rejects_mismatch(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-secret"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-secret"))
    with pytest.raises(HTTPException) as exc:
        dependencies.require_qq_channel_authorization("Bearer wrong")
    assert exc.value.status_code == 401


def test_qq_authorization_accepts_matching_token(monkeypatch):
    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr("qq-secret"))
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr("service-secret"))
    assert dependencies.require_qq_channel_authorization("Bearer qq-secret") is None


def _napcat_event_client(monkeypatch, token="qq-secret", service="service-secret"):
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setattr(dependencies.settings, "qq_channel_token", SecretStr(token) if token else None)
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr(service))
    probe = FastAPI()

    @probe.post("/events")
    async def events(event: OneBotEvent, _: None = Depends(dependencies.require_qq_onebot_event_authorization)):
        return {"post_type": event.post_type}

    return TestClient(probe)


def _napcat_signed(body: bytes, secret: str) -> dict[str, str]:
    import hashlib
    import hmac

    # Mirrors NapCat 4.18 OB11 http client: x-signature = "sha1=" + HMAC-SHA1(token, JSON.stringify(event)).
    return {
        "Content-Type": "application/json",
        "x-self-id": "1900000001",
        "x-signature": "sha1=" + hmac.new(secret.encode(), body, hashlib.sha1).hexdigest(),
    }


_NAPCAT_RECALL = json.dumps(
    {"time": 1800000000, "self_id": 1900000001, "post_type": "notice", "notice_type": "friend_recall",
     "user_id": 1900000002, "message_id": 123456},
    separators=(",", ":"),
).encode()


def test_qq_event_authorization_accepts_napcat_signature(monkeypatch):
    client = _napcat_event_client(monkeypatch)
    response = client.post("/events", content=_NAPCAT_RECALL, headers=_napcat_signed(_NAPCAT_RECALL, "qq-secret"))
    assert response.status_code == 200
    assert response.json() == {"post_type": "notice"}


@pytest.mark.parametrize(
    ("token", "service", "secret", "body"),
    [
        ("qq-secret", "service-secret", "wrong-secret", _NAPCAT_RECALL),
        ("qq-secret", "service-secret", "qq-secret", _NAPCAT_RECALL.replace(b"123456", b"654321")),
        (None, "service-secret", "qq-secret", _NAPCAT_RECALL),
        ("shared", "shared", "shared", _NAPCAT_RECALL),
    ],
    ids=["wrong-secret", "tampered-body", "token-unconfigured", "token-equals-service-token"],
)
def test_qq_event_authorization_rejects_invalid_napcat_signature(monkeypatch, token, service, secret, body):
    client = _napcat_event_client(monkeypatch, token=token, service=service)
    headers = _napcat_signed(_NAPCAT_RECALL, secret)
    assert client.post("/events", content=body, headers=headers).status_code == 401


def test_qq_event_authorization_rejects_malformed_signature_and_keeps_bearer(monkeypatch):
    client = _napcat_event_client(monkeypatch)
    plain = {"Content-Type": "application/json"}
    assert client.post("/events", content=_NAPCAT_RECALL, headers={**plain, "x-signature": "md5=abc"}).status_code == 401
    assert client.post("/events", content=_NAPCAT_RECALL, headers=plain).status_code == 401
    signed_with_bad_bearer = {**_napcat_signed(_NAPCAT_RECALL, "qq-secret"), "Authorization": "Bearer wrong"}
    assert client.post("/events", content=_NAPCAT_RECALL, headers=signed_with_bad_bearer).status_code == 401
    bearer = {**plain, "Authorization": "Bearer qq-secret"}
    assert client.post("/events", content=_NAPCAT_RECALL, headers=bearer).status_code == 200


# ---------------------------------------------------------------------------
# End-to-end channel service flow
# ---------------------------------------------------------------------------
class FakeProvider:
    name = "fake-api"
    model_id = "fake-model"

    def __init__(self) -> None:
        self.calls = 0

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        self.calls += 1
        return AgentResponse(speech="你好，未梦。")


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_private_text(
        self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del reply_to_message_id
        self.sent.append(("private", user_id, text))
        return QQOutboundResult(enabled=True, status="sent")

    async def send_group_text(
        self, group_id: str, text: str, *, mention_user_id: str | None = None,
        reply_to_message_id: str | None = None,
    ) -> QQOutboundResult:
        del mention_user_id, reply_to_message_id
        self.sent.append(("group", group_id, text))
        return QQOutboundResult(enabled=True, status="sent")


@pytest.mark.asyncio
async def test_qq_process_end_to_end_and_dedup(session):
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba",
                       system_prompt="Stay in character.")
    )
    card = CharacterCard(card_id="inaba-miyume", name="未梦", status="active")
    session.add(card)
    session.flush()
    session.add(CharacterScopeBinding(scope="qq-default", binding_type="card", card_id=card.id))
    session.flush()

    router = ProviderRouter(external=FakeProvider())
    sender = RecordingSender()
    message = ChannelMessage(
        channel="qq", channel_user_key="12345", channel_session_key="private:12345",
        message_type="text", content="你好", raw_event_id="message:1",
    )

    result = await QQChannelService(session, router).process(
        message, display_name="测试用户", message_id="1",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    )

    assert result.action == "reply"
    assert result.reply.content == "你好，未梦。"
    assert result.outbound == QQOutboundResult(enabled=True, status="sent")
    assert sender.sent == [("private", "12345", "你好，未梦。")]

    # Re-delivery of the same OneBot event is deduplicated, not re-sent.
    again = await QQChannelService(session, router).process(
        message, display_name="测试用户", message_id="1",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    )
    assert again.action == "reply"
    assert again.reply.content == "你好，未梦。"
    assert again.outbound == QQOutboundResult(enabled=True, status="skipped_duplicate")
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_qq_outbound_disabled_is_a_hard_no_send_gate(session):
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba",
                       system_prompt="Stay in character.")
    )
    provider = FakeProvider()
    sender = RecordingSender()
    message = ChannelMessage(
        channel="qq", channel_user_key="12345", channel_session_key="private:12345",
        message_type="text", content="你好", raw_event_id="message:no-outbound",
    )

    result = await QQChannelService(session, ProviderRouter(external=provider)).process(
        message, display_name="测试用户", message_id="2",
        outbound_sender=sender, outbound_enabled=False,
        outbound_kind="private", outbound_target="12345",
    )
    event = session.scalar(select(ChannelEvent).where(ChannelEvent.raw_event_id == "message:no-outbound"))
    assert event is not None
    assert result.outbound == QQOutboundResult(enabled=False, status="disabled")
    assert event.status == "GENERATED"
    assert sender.sent == []


@pytest.mark.asyncio
async def test_qq_delivery_timeout_is_unknown_and_never_automatically_retried(session):
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba",
                       system_prompt="Stay in character.")
    )

    class TimeoutSender(RecordingSender):
        async def send_private_text(
            self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
        ) -> QQOutboundResult:
            del reply_to_message_id
            self.sent.append(("private", user_id, text))
            raise QQOutboundError("timeout")

    provider = FakeProvider()
    sender = TimeoutSender()
    router = ProviderRouter(external=provider)
    service = QQChannelService(session, router)
    message = ChannelMessage(
        channel="qq", channel_user_key="12345", channel_session_key="private:12345",
        message_type="text", content="你好", raw_event_id="message:timeout",
    )
    first = await service.process(
        message, display_name="测试用户", message_id="3",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    )
    second = await service.process(
        message, display_name="测试用户", message_id="3",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    )
    event = session.scalar(select(ChannelEvent).where(ChannelEvent.raw_event_id == "message:timeout"))
    assert event is not None
    assert first.outbound == QQOutboundResult(enabled=True, status="delivery_unknown")
    assert event.status == "DELIVERY_UNKNOWN"
    assert second.outbound.status == "skipped_duplicate"
    assert provider.calls == 1
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_duplicate_during_outbound_claim_does_not_start_second_delivery(session):
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba",
                       system_prompt="Stay in character.")
    )

    class BlockingSender(RecordingSender):
        def __init__(self) -> None:
            super().__init__()
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def send_private_text(
            self, user_id: str, text: str, *, reply_to_message_id: str | None = None,
        ) -> QQOutboundResult:
            del reply_to_message_id
            self.sent.append(("private", user_id, text))
            self.started.set()
            await self.release.wait()
            return QQOutboundResult(enabled=True, status="sent")

    provider = FakeProvider()
    sender = BlockingSender()
    service = QQChannelService(session, ProviderRouter(external=provider))
    message = ChannelMessage(
        channel="qq", channel_user_key="12345", channel_session_key="private:12345",
        message_type="text", content="你好", raw_event_id="message:sending",
    )
    first_task = asyncio.create_task(service.process(
        message, display_name="测试用户", message_id="5",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    ))
    await asyncio.wait_for(sender.started.wait(), timeout=2)
    duplicate = await service.process(
        message, display_name="测试用户", message_id="5",
        outbound_sender=sender, outbound_enabled=True,
        outbound_kind="private", outbound_target="12345",
    )
    sender.release.set()
    first = await first_task
    assert duplicate.outbound == QQOutboundResult(enabled=True, status="skipped_duplicate")
    assert first.outbound == QQOutboundResult(enabled=True, status="sent")
    assert provider.calls == 1
    assert len(sender.sent) == 1


@pytest.mark.asyncio
async def test_recall_during_generation_cancels_before_outbound(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'qq-recall.db'}")
    Base.metadata.create_all(engine)
    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed_chat(*args, **kwargs):
        del args, kwargs
        started.set()
        await release.wait()
        return SimpleNamespace(response=AgentResponse(speech="must not be sent"))

    monkeypatch.setattr("packages.channels.qq.ChatService.chat", delayed_chat)
    with Session(engine) as session:
        PersonaRepository(session).upsert_version(
            PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba",
                           system_prompt="Stay in character.")
        )
        sender = RecordingSender()
        service = QQChannelService(session, ProviderRouter(external=FakeProvider()))
        message = ChannelMessage(
            channel="qq", channel_user_key="12345", channel_session_key="private:12345",
            message_type="text", content="please recall", raw_event_id="message:recall",
            metadata={"onebot_bot_id": "100", "onebot_message_type": "private"},
        )
        task = asyncio.create_task(service.process(
            message, display_name="测试用户", message_id="44",
            outbound_sender=sender, outbound_enabled=True,
            outbound_kind="private", outbound_target="12345",
        ))
        await asyncio.wait_for(started.wait(), timeout=2)
        with Session(engine) as recall_session:
            cancelled = cancel_onebot_recalled_event(
                recall_session,
                OneBotEvent(
                    post_type="notice", notice_type="friend_recall",
                    self_id="100", message_id="44", user_id="12345",
                ),
            )
        assert cancelled is True
        release.set()
        result = await task
        event = session.scalar(select(ChannelEvent).where(ChannelEvent.raw_event_id == "message:recall"))
        assert event is not None
        assert event.status == "CANCELLED"
        assert result.action == "ignored"
        assert sender.sent == []
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "binding", "expected_owner"),
    [("private", None, False), ("private", "active", True), ("private", "revoked", False), ("group", "active", False)],
)
async def test_qq_personal_memory_only_for_bound_private_identity(session, monkeypatch, kind, binding, expected_owner):
    from datetime import UTC, datetime

    from packages.chat import service as chat_service
    from packages.persistence.models import QQIdentityBinding, User

    web_user = User(display_name="web", username="web-a", auth_type="password", is_active=True)
    session.add(web_user)
    session.flush()
    if binding is not None:
        session.add(QQIdentityBinding(
            provider_subject="12345", user_id=web_user.id,
            revoked_at=datetime.now(UTC) if binding == "revoked" else None,
        ))
        session.flush()
    captured: dict[str, object] = {}

    async def fake_chat(self, request, debug_observer=None, **kwargs):
        captured["session_id"] = request.session_id
        captured["memory_owner"] = kwargs.get("memory_owner")
        raise RuntimeError("stop")

    monkeypatch.setattr(chat_service.ChatService, "chat", fake_chat)
    session_key = "private:12345" if kind == "private" else "group:555:user:12345"
    message = ChannelMessage(
        channel="qq", channel_user_key="12345", channel_session_key=session_key,
        message_type="text", content="记住我喜欢青绿色", raw_event_id=f"message:{kind}:{binding}",
    )
    with pytest.raises(RuntimeError):
        await QQChannelService(session, ProviderRouter(external=FakeProvider())).process(
            message, display_name="测试用户", message_id="9",
            outbound_sender=RecordingSender(), outbound_enabled=False,
            outbound_kind=kind, outbound_target="12345" if kind == "private" else "555",
            personal_memory=True,
        )
    assert captured["memory_owner"] == (web_user.id if expected_owner else None)


def test_personal_memory_recalled_in_owned_qq_private_session_but_not_group(session):
    from packages.memory.service import MemoryService
    from packages.persistence.models import MemoryAtomRecord, SessionRecord, User

    owner = User(display_name="web", username="web-b", auth_type="password", is_active=True)
    session.add(owner)
    session.flush()
    session.add(MemoryAtomRecord(
        type="preference", subject_id=str(owner.id), persona_id="inaba", content="我喜欢青绿色",
        scope="personal", importance=0.7, confidence=1.0, confirmed=True, source_runtime_mode="human",
    ))
    session.add_all([
        SessionRecord(id="qq:private:12345", channel="qq", user_id=str(owner.id),
                      owner_user_id=owner.id, channel_user_key="12345"),
        SessionRecord(id="qq:group:555:user:12345", channel="qq", user_id=str(owner.id),
                      owner_user_id=owner.id, channel_user_key="12345"),
    ])
    session.flush()
    service = MemoryService(session)

    def recalled(session_id: str) -> list[str]:
        return [atom.content for atom in service.by_context(
            persona_id="inaba", subject_id=str(owner.id), session_id=session_id, allow_personal=True,
        )]

    assert recalled("qq:private:12345") == ["我喜欢青绿色"]
    assert recalled("qq:group:555:user:12345") == []