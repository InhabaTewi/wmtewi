from hashlib import sha256

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.channels.qq import QQChannelService, QQRateLimitError, cancel_onebot_recalled_event
from packages.channels.qq_identity import (
    QQBindingError,
    accept_qq_binding_code,
    binding_challenge_status,
    confirm_qq_binding,
    create_qq_binding_challenge,
    current_qq_binding,
    revoke_qq_binding,
)
from packages.channels.qq_policy import get_qq_runtime_policy, read_qq_runtime_policy, update_qq_runtime_policy
from packages.persistence.config import settings
from packages.persistence.models import (
    ChannelEvent, QQBindingAttempt, SessionRecord, User,
)
from packages.schemas.channel import ChannelMessage
from packages.schemas.qq_management import QQRuntimePolicyPatch
from packages.schemas.qq import OneBotEvent
from packages.providers.router import ProviderRouter


def _user(session: Session, *, admin: bool = False) -> User:
    user = User(
        display_name="QQ test owner",
        username=None,
        email=None,
        auth_type="password",
        is_active=True,
        is_admin=admin,
        role="admin" if admin else "viewer",
    )
    session.add(user)
    session.flush()
    return user


@pytest.mark.parametrize("group", [None, "1900000100"])
def test_qq_recall_scopes_colliding_message_ids_to_sender(session, group):
    entries = []
    for sender in ("1900001001", "1900001002"):
        scope = f"group:{group}:user:{sender}" if group else f"private:{sender}"
        owner = _user(session)
        session.add(SessionRecord(
            id=f"qq:{scope}", channel="qq", user_id=str(owner.id),
            owner_user_id=owner.id, channel_user_key=sender,
        ))
        session.flush()
        entry = ChannelEvent(
            channel="qq", raw_event_id=f"bot:1900000000:{scope}:message:1",
            bot_id="1900000000", group_id=group, message_id="1",
            channel_user_key=sender, channel_session_key=scope, status="GENERATED",
            user_id=owner.id, chat_session_id=f"qq:{scope}",
        )
        session.add(entry)
        entries.append(entry)
    session.commit()
    recall = OneBotEvent(
        post_type="notice", notice_type="group_recall" if group else "friend_recall",
        self_id="1900000000", message_id="1", group_id=group, user_id="1900001002",
    )
    assert cancel_onebot_recalled_event(session, recall)
    assert [entry.status for entry in entries] == ["GENERATED", "CANCELLED"]
    assert not cancel_onebot_recalled_event(session, recall.model_copy(update={"user_id": None}))
    assert entries[0].status == "GENERATED"


def test_qq_binding_requires_proof_on_both_channels_and_revokes(session):
    owner = _user(session)
    session.commit()
    challenge, code = create_qq_binding_challenge(session, owner)

    assert challenge.code_hash == sha256(code.encode("utf-8")).hexdigest()
    with pytest.raises(QQBindingError, match="challenge_not_ready"):
        confirm_qq_binding(session, owner, challenge.id, "confirm-before-qq")

    assert not accept_qq_binding_code(
        session, "12345678", "wrong-code", raw_event_id="private-event:wrong",
    )
    assert accept_qq_binding_code(
        session, "12345678", code, raw_event_id="private-event:valid",
    )
    assert accept_qq_binding_code(
        session, "12345678", code, raw_event_id="private-event:valid",
    )
    challenge, state = binding_challenge_status(session, owner, challenge.id)
    assert state == "waiting_for_web_confirmation"
    assert challenge.qq_subject == "12345678"

    binding = confirm_qq_binding(session, owner, challenge.id, "confirm-from-web")
    assert binding.user_id == owner.id
    binding = current_qq_binding(session, owner)
    assert binding is not None
    assert binding.provider_subject == "12345678"

    assert revoke_qq_binding(session, owner, "revoke-from-web")
    assert current_qq_binding(session, owner) is None


def test_qq_binding_code_attempts_are_rate_limited_and_event_idempotent(session):
    owner = _user(session)
    session.commit()
    create_qq_binding_challenge(session, owner)

    assert not accept_qq_binding_code(
        session, "12345678", "wrong", raw_event_id="attempt:0",
    )
    assert not accept_qq_binding_code(
        session, "12345678", "wrong", raw_event_id="attempt:0",
    )
    assert session.scalar(select(QQBindingAttempt.id).where(
        QQBindingAttempt.raw_event_id == "attempt:0",
    )) is not None
    for index in range(1, 5):
        assert not accept_qq_binding_code(
            session, "12345678", "wrong", raw_event_id=f"attempt:{index}",
        )
    assert not accept_qq_binding_code(
        session, "12345678", "wrong", raw_event_id="attempt:blocked",
    )
    attempt_count = session.scalar(
        select(func.count()).select_from(QQBindingAttempt).where(
            QQBindingAttempt.channel_user_key == "12345678",
        )
    )
    assert attempt_count == 5


def test_qq_runtime_policy_is_default_deny_and_environment_is_a_hard_ceiling(session, monkeypatch):
    admin = _user(session, admin=True)
    policy = get_qq_runtime_policy(session)
    defaults = read_qq_runtime_policy(policy)
    assert defaults.chat_mode == "LOCAL_ONLY"
    assert not defaults.effective_group_chat_enabled
    assert not defaults.effective_external_analysis_enabled
    assert not defaults.effective_outbound_enabled
    assert defaults.emergency_stop

    updated = update_qq_runtime_policy(
        session,
        admin,
        QQRuntimePolicyPatch(
            confirm_phrase="UPDATE QQ SAFETY POLICY",
            request_id="policy-test",
            chat_mode="HYBRID_AGENT",
            group_chat_enabled=True,
            external_analysis_enabled=True,
            outbound_enabled=True,
            emergency_stop=False,
        ),
    )
    monkeypatch.setattr(settings, "qq_chat_mode", "HYBRID_AGENT")
    monkeypatch.setattr(settings, "qq_group_enabled", True)
    monkeypatch.setattr(settings, "qq_allow_external_analysis", True)
    monkeypatch.setattr(settings, "qq_outbound_enabled", True)
    effective = read_qq_runtime_policy(updated)
    assert effective.effective_group_chat_enabled
    assert effective.effective_external_analysis_enabled
    assert effective.effective_outbound_enabled

    monkeypatch.setattr(settings, "qq_outbound_enabled", False)
    assert not read_qq_runtime_policy(updated).effective_outbound_enabled


@pytest.mark.asyncio
async def test_qq_daily_rate_limit_blocks_generation_before_provider(session):
    user = _user(session)
    session.add(SessionRecord(
        id="qq:private:12345678",
        channel="qq",
        user_id=str(user.id),
        owner_user_id=user.id,
        channel_user_key="12345678",
    ))
    session.add(ChannelEvent(
        channel="qq",
        raw_event_id="existing-event",
        channel_user_key="12345678",
        channel_session_key="private:12345678",
        user_id=user.id,
        chat_session_id="qq:private:12345678",
        status="SENT",
    ))
    session.commit()

    service = QQChannelService(session, ProviderRouter(external=None))
    with pytest.raises(QQRateLimitError, match="daily_limit"):
        await service.process(
            ChannelMessage(
                channel="qq",
                channel_user_key="12345678",
                channel_session_key="private:12345678",
                message_type="text",
                content="This must be rate limited",
                raw_event_id="next-event",
            ),
            display_name="test",
            message_id="2",
            outbound_sender=object(),
            outbound_enabled=False,
            outbound_kind="private",
            outbound_target="12345678",
            daily_reply_limit=1,
            per_minute_reply_limit=1,
        )
    assert not session.in_transaction()
