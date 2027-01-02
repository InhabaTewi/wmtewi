from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
import pytest
from pydantic import BaseModel
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api import main as control_main
from apps.control_api.main import app
from packages.channels.outbound import QQOutboundResult
from packages.channels.qq_rules import addressed_by_nickname
from packages.persistence.config import settings
from packages.persistence.models import (
    ChannelEvent, CharacterCard, CharacterScopeBinding, QQEventTrace, QQInboundBuffer, User,
)
from packages.persona.repository import PersonaRepository
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.persona import PersonaPackage

BOT = "1900000009"
GROUP = "1900000100"
CONFIRM = "UPDATE QQ SAFETY POLICY"


class FakeProvider:
    name = "fake-api"
    model_id = "fake-model"

    def __init__(self) -> None:
        self.calls = 0
        self.prompts: list[str] = []

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        self.calls += 1
        self.prompts.append(str(messages[-1]))
        return AgentResponse(speech=f"合成回复{self.calls}")


class CapturingSender:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_private_text(self, user_id, text, *, reply_to_message_id=None):
        self.sent.append({"kind": "private", "target": user_id, "text": text})
        return QQOutboundResult(enabled=True, status="sent", message_id=str(7000 + len(self.sent)))

    async def send_group_text(self, group_id, text, *, mention_user_id=None, reply_to_message_id=None):
        self.sent.append({"kind": "group", "target": group_id, "text": text, "mention": mention_user_id})
        return QQOutboundResult(enabled=True, status="sent", message_id=str(7000 + len(self.sent)))


@pytest.fixture
def qq(session, monkeypatch):
    PersonaRepository(session).upsert_version(
        PersonaPackage(persona_id="inaba", version="inaba-1", display_name="Inaba", system_prompt="Stay in character.")
    )
    card = CharacterCard(card_id="inaba-miyume", name="未梦", status="active")
    session.add(card)
    session.flush()
    session.add(CharacterScopeBinding(scope="qq-default", binding_type="card", card_id=card.id))
    admin = User(display_name="QQ rules admin", username="qq-rules-admin", auth_type="dev",
                 is_active=True, is_admin=True, role="admin")
    session.add(admin)
    session.commit()

    provider = FakeProvider()
    sender = CapturingSender()
    router = ProviderRouter(external=provider)

    def override_session():
        yield session

    overrides = {
        dependencies.get_session: override_session,
        dependencies.get_knowledge_service: lambda: None,
        dependencies.require_qq_channel_authorization: lambda: None,
        dependencies.require_qq_onebot_event_authorization: lambda: None,
        dependencies.require_current_admin_user: lambda: admin,
        dependencies.get_provider_router: lambda: router,
        dependencies.get_qq_outbound_sender: lambda: sender,
    }
    for key, value in overrides.items():
        monkeypatch.setitem(app.dependency_overrides, key, value)
    monkeypatch.setattr(control_main.web_models, "qq_chat_router", lambda configured, **_: configured)
    monkeypatch.setattr(control_main, "_qq_recovery_last_run", float("inf"))
    monkeypatch.setattr(settings, "qq_group_enabled", True)
    monkeypatch.setattr(settings, "qq_group_allowlist", frozenset({GROUP}))
    monkeypatch.setattr(settings, "qq_outbound_enabled", True)
    monkeypatch.setattr(settings, "qq_batch_window_ms", 0)
    client = TestClient(app)

    def policy(**fields):
        response = client.patch("/admin/dialogue-lab/qq-channel/policy", json={
            "confirm_phrase": CONFIRM, "request_id": f"p{len(fields)}{sorted(fields)[0]}", **fields,
        })
        assert response.status_code == 200, response.text
        return response.json()

    class Harness:
        pass

    harness = Harness()
    harness.client, harness.provider, harness.sender, harness.policy = client, provider, sender, policy
    return harness


def _group(message_id: int, user: str, segments, *, role: str = "member") -> dict:
    return {
        "post_type": "message", "self_id": BOT, "message_type": "group", "user_id": user, "group_id": GROUP,
        "message_id": message_id, "message": segments, "time": 1800000000 + message_id,
        "sender": {"nickname": f"合成{user[-2:]}", "role": role},
    }


def _text(value: str) -> list[dict]:
    return [{"type": "text", "data": {"text": value}}]


def _trace(session, message_id: int) -> QQEventTrace:
    return session.scalars(
        select(QQEventTrace).where(QQEventTrace.message_id == str(message_id)).order_by(QQEventTrace.created_at.desc())
    ).first()


def test_nickname_trigger_requires_vocative_position():
    assert addressed_by_nickname("未梦，今天天气怎么样", ["未梦"])
    assert addressed_by_nickname("  未梦 在吗", ["未梦"])
    assert addressed_by_nickname("未梦", ["未梦"])
    assert not addressed_by_nickname("我觉得未梦很可爱", ["未梦"])
    assert not addressed_by_nickname("未梦酱的设定是什么", ["未梦"])


def test_emergency_stop_blocks_inference_and_is_traced(session, qq):
    response = qq.client.post("/channels/qq/onebot/events", json={
        "post_type": "message", "self_id": BOT, "message_type": "private", "user_id": "1900001001",
        "message_id": 11, "message": _text("你好"),
    })
    assert response.json()["action"] == "ignored"
    assert qq.provider.calls == 0
    trace = _trace(session, 11)
    assert (trace.decision, trace.reason) == ("stopped", "emergency_stop")


def test_group_rules_nickname_quote_blocklist_cooldown_and_traces(session, qq):
    qq.policy(emergency_stop=False, outbound_enabled=True, group_chat_enabled=True)
    rule = qq.client.put(f"/admin/dialogue-lab/qq-channel/groups/{GROUP}", json={
        "confirm_phrase": CONFIRM, "request_id": "group-rule-1", "reply_mode": "mention_or_keyword",
        "nickname_keywords": ["未梦"], "cooldown_seconds": 600, "per_minute_limit": 10,
        "user_blocklist": ["1900001099"], "admin_bypass_cooldown": True,
    })
    assert rule.status_code == 200, rule.text
    assert rule.json()["user_blocklist_masked"] == ["190***99"]

    post = lambda payload: qq.client.post("/channels/qq/onebot/events", json=payload).json()
    assert post(_group(21, "1900001001", _text("今天吃什么")))["action"] == "ignored"
    assert _trace(session, 21).reason == "not_addressed"
    assert post(_group(22, "1900001099", _text("未梦，你好")))["action"] == "ignored"
    assert _trace(session, 22).reason == "user_blocklisted"
    assert post(_group(23, "1900001001", _text("未梦，你好")))["action"] == "reply"
    first = session.scalar(select(ChannelEvent).where(ChannelEvent.message_id == "23"))
    assert (first.trigger_reason, first.outbound_message_id, first.model_provider) == ("nickname", "7001", "fake-api")
    assert qq.sender.sent[0]["mention"] == "1900001001"

    quote = [{"type": "reply", "data": {"id": "7001"}}, *_text("接着说")]
    assert post(_group(24, "1900001002", quote))["action"] == "ignored"
    assert _trace(session, 24).reason == "group_cooldown"
    assert post(_group(25, "1900001003", quote, role="admin"))["action"] == "reply"
    assert session.scalar(select(ChannelEvent.trigger_reason).where(ChannelEvent.message_id == "25")) == "quote_bot"
    assert qq.provider.calls == 2

    traces = qq.client.get("/admin/dialogue-lab/qq-channel/traces?limit=20").json()
    assert {item["decision"] for item in traces} >= {"ignored", "replied"}
    events = qq.client.get("/admin/dialogue-lab/qq-channel/events").json()
    assert {item["trigger_reason"] for item in events} == {"nickname", "quote_bot"}


def test_group_policy_rejects_unallowlisted_group_and_conflicting_lists(qq):
    outside = qq.client.put("/admin/dialogue-lab/qq-channel/groups/1900000999", json={
        "confirm_phrase": CONFIRM, "request_id": "group-outside",
    })
    assert outside.status_code == 422
    assert outside.json()["detail"] == "group_not_allowlisted_by_deployment"
    conflict = qq.client.put(f"/admin/dialogue-lab/qq-channel/groups/{GROUP}", json={
        "confirm_phrase": CONFIRM, "request_id": "group-conflict",
        "user_allowlist": ["1900001001"], "user_blocklist": ["1900001001"],
    })
    assert conflict.status_code == 422


def test_batch_policy_bounds_are_validated(qq):
    assert qq.policy(batch_window_ms=2500, batch_max_wait_ms=6000, batch_max_items=6)["batch_window_ms"] == 2500
    rejected = qq.client.patch("/admin/dialogue-lab/qq-channel/policy", json={
        "confirm_phrase": CONFIRM, "request_id": "batch-bad", "batch_max_items": 11,
    })
    assert rejected.status_code == 422
    below = qq.client.patch("/admin/dialogue-lab/qq-channel/policy", json={
        "confirm_phrase": CONFIRM, "request_id": "batch-below", "batch_max_wait_ms": 2000,
    })
    assert below.status_code == 422
    assert below.json()["detail"] == "batch_max_wait_below_window"


def test_orphaned_buffer_is_recovered_once_and_recall_is_respected(session, qq):
    qq.policy(emergency_stop=False, outbound_enabled=True, batch_window_ms=800, batch_max_wait_ms=2000)
    old = datetime.now(UTC) - timedelta(minutes=5)
    for message_id, state in ((31, "BUFFERED"), (32, "BUFFERED"), (33, "RECALLED")):
        scope = "private:1900001001"
        session.add(QQInboundBuffer(
            raw_event_id=f"onebot:v11:bot:{BOT}:{scope}:message:{message_id}",
            batch_key=f"{BOT}|{scope}", bot_id=BOT, message_id=str(message_id), state=state,
            created_at=old, updated_at=old,
            payload={
                "message": {
                    "channel": "qq", "channel_user_key": "1900001001", "channel_session_key": scope,
                    "message_type": "text", "content": f"合成片段{message_id}",
                    "raw_event_id": f"onebot:v11:bot:{BOT}:{scope}:message:{message_id}",
                    "metadata": {"onebot_message_type": "private", "onebot_bot_id": BOT, "onebot_group_id": ""},
                },
                "display_name": "合成用户", "message_id": str(message_id), "outbound_kind": "private",
                "outbound_target": "1900001001", "bot_id": BOT, "trigger": "private",
            },
        ))
    session.commit()
    status = qq.client.get("/admin/dialogue-lab/qq-channel/transport").json()
    assert (status["buffered_messages"], status["recoverable_messages"], status["real_qq_login"]) == (2, 2, False)

    recovered = qq.client.post("/admin/dialogue-lab/qq-channel/recover-buffered").json()
    assert recovered == {"recovered_batches": 1, "recovered_messages": 2, "discarded_messages": 0}
    assert qq.provider.calls == 1
    assert "合成片段31" in qq.provider.prompts[0] and "合成片段33" not in qq.provider.prompts[0]
    states = dict(session.execute(select(QQInboundBuffer.message_id, QQInboundBuffer.state)).all())
    assert states == {"31": "CONSUMED", "32": "CONSUMED", "33": "RECALLED"}
    event = session.scalar(select(ChannelEvent).where(ChannelEvent.message_id == "31"))
    assert event.trigger_reason == "recovered:private"
    again = qq.client.post("/admin/dialogue-lab/qq-channel/recover-buffered").json()
    assert again["recovered_batches"] == 0 and qq.provider.calls == 1


def test_recall_of_buffered_message_is_traced(session, qq):
    scope = "group:1900000100:user:1900001001"
    session.add(QQInboundBuffer(
        raw_event_id="buffered-recall", batch_key=f"{BOT}|{scope}", bot_id=BOT, message_id="41",
        payload={}, state="BUFFERED",
    ))
    session.commit()
    response = qq.client.post("/channels/qq/onebot/events", json={
        "post_type": "notice", "notice_type": "group_recall", "self_id": BOT, "group_id": GROUP,
        "user_id": "1900001001", "message_id": 41,
    })
    assert response.json()["action"] == "ignored"
    assert session.get(QQInboundBuffer, "buffered-recall").state == "RECALLED"
    assert _trace(session, 41).decision == "recalled"


@pytest.mark.parametrize("window_ms", [0, 800])
def test_recall_that_overtakes_its_message_prevents_the_late_reply(session, qq, window_ms):
    qq.policy(emergency_stop=False, outbound_enabled=True, group_chat_enabled=True, batch_window_ms=window_ms)
    user = "1900001002"
    recall = qq.client.post("/channels/qq/onebot/events", json={
        "post_type": "notice", "notice_type": "group_recall", "self_id": BOT, "group_id": GROUP,
        "user_id": user, "message_id": 61,
    })
    assert recall.json()["action"] == "ignored"

    late = qq.client.post("/channels/qq/onebot/events", json=_group(61, user, [
        {"type": "at", "data": {"qq": BOT}}, {"type": "text", "data": {"text": " 马上撤回"}},
    ]))
    assert late.json()["action"] == "ignored"
    assert (qq.provider.calls, qq.sender.sent) == (0, [])
    reasons = session.scalars(select(QQEventTrace.reason).where(QQEventTrace.message_id == "61")).all()
    assert sorted(reasons) == ["recall_before_message", "recalled_before_arrival"]

    other = qq.client.post("/channels/qq/onebot/events", json=_group(62, user, [
        {"type": "at", "data": {"qq": BOT}}, {"type": "text", "data": {"text": " 没有撤回"}},
    ]))
    assert other.json()["action"] == "reply" and qq.provider.calls == 1


def test_napcat_signed_callbacks_drive_the_real_event_route(session, qq, monkeypatch):
    import hashlib
    import hmac
    import json

    from pydantic import SecretStr

    monkeypatch.delitem(app.dependency_overrides, dependencies.require_qq_onebot_event_authorization)
    monkeypatch.setattr(settings, "qq_channel_token", SecretStr("synthetic-napcat-callback"))
    monkeypatch.setattr(settings, "service_token", SecretStr("synthetic-service"))
    qq.policy(emergency_stop=False, outbound_enabled=True, group_chat_enabled=True)

    def napcat_post(event: dict, secret: str = "synthetic-napcat-callback"):
        # Byte-for-byte the NapCat 4.18 http client framing: compact JSON body + sha1 HMAC header.
        body = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()
        signature = "sha1=" + hmac.new(secret.encode(), body, hashlib.sha1).hexdigest()
        return qq.client.post("/channels/qq/onebot/events", content=body, headers={
            "Content-Type": "application/json", "x-self-id": BOT, "x-signature": signature,
        })

    user = 1900001077
    message = {
        "self_id": int(BOT), "user_id": user, "time": 1800000071, "message_id": 71, "message_seq": 71,
        "real_id": 71, "real_seq": "71", "message_type": "group", "sub_type": "normal", "group_id": int(GROUP),
        "sender": {"user_id": user, "nickname": "合成成员", "card": "", "role": "member"},
        "raw_message": f"[CQ:at,qq={BOT}] 签名回调", "font": 14, "message_format": "array", "post_type": "message",
        "message": [{"type": "at", "data": {"qq": BOT}}, {"type": "text", "data": {"text": " 签名回调"}}],
    }
    assert napcat_post(message, secret="wrong").status_code == 401
    assert (qq.provider.calls, qq.sender.sent) == (0, [])

    accepted = napcat_post(message)
    assert accepted.status_code == 200 and accepted.json()["action"] == "reply"
    assert "reply" not in accepted.json()  # NapCat quick-operation only acts on "reply"; must never double-send.
    assert qq.sender.sent[-1]["kind"] == "group" and qq.sender.sent[-1]["mention"] == str(user)

    recall = napcat_post({
        "time": 1800000072, "self_id": int(BOT), "post_type": "notice", "notice_type": "group_recall",
        "group_id": int(GROUP), "user_id": user, "operator_id": user, "message_id": 72,
    })
    assert recall.status_code == 200 and recall.json()["action"] == "ignored"
    assert _trace(session, 72).reason == "recall_before_message"
