"""QQ (OneBot/NapCat) channel offline validation.

Covers the inbound adapter, the outbound NapCat HTTP sender, the inbound
authorization guard, and the end-to-end QQ channel service flow (dedup,
persona binding, reply, outbound status) against an in-memory SQLite DB.
"""
import httpx
import pytest
from fastapi import HTTPException
from pydantic import BaseModel, SecretStr

from apps.control_api import dependencies
from packages.channels.outbound import (
    NapCatHttpQQOutboundSender,
    QQOutboundError,
    QQOutboundResult,
)
from packages.channels.qq import (
    QQChannelService,
    onebot_to_channel_message,
    outbound_error_code,
)
from packages.persona.repository import PersonaRepository
from packages.persistence.models import CharacterCard, CharacterScopeBinding
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse, ChatRequest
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
    assert adapted.message.raw_event_id == "message:99"
    assert adapted.display_name == "Tester"
    assert adapted.message_id == "99"
    assert adapted.outbound_kind == "private"
    assert adapted.outbound_target == "12345"


def test_onebot_group_text_message_prefers_card_name():
    event = OneBotEvent(
        post_type="message", message_type="group", user_id=7, group_id=100,
        message_id=5, message="在吗", sender=OneBotSender(card="未梦小助手", nickname="小号"),
    )
    adapted = onebot_to_channel_message(event)
    assert adapted.message.channel_session_key == "group:100:user:7"
    assert adapted.outbound_kind == "group"
    assert adapted.outbound_target == "100"
    assert adapted.display_name == "未梦小助手"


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
        return httpx.Response(200, json={"status": "ok"})

    sender = _napcat_sender(ok)
    result = await sender.send_private_text("u1", "你好")
    assert result == QQOutboundResult(enabled=True, status="sent")
    assert captured["url"] == "http://127.0.0.1:3000/send_private_msg"
    assert captured["auth"] == "Bearer napcat-token"
    assert '"user_id":"u1"' in captured["json"]
    assert '"message":"你好"' in captured["json"]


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


# ---------------------------------------------------------------------------
# End-to-end channel service flow
# ---------------------------------------------------------------------------
class FakeProvider:
    name = "fake-api"
    model_id = "fake-model"

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        return AgentResponse(speech="你好，未梦。")


class RecordingSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send_private_text(self, user_id: str, text: str) -> QQOutboundResult:
        self.sent.append(("private", user_id, text))
        return QQOutboundResult(enabled=True, status="sent")

    async def send_group_text(self, group_id: str, text: str) -> QQOutboundResult:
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
