import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.chat.service import ChatService
from packages.channels.outbound import QQOutboundError, QQOutboundResult, QQOutboundSender
from packages.knowledge.service import KnowledgeService
from packages.persistence.models import ChannelEvent, CharacterCard, CharacterScopeBinding, OAuthAccount, SessionRecord, User
from packages.providers.router import ProviderRouter
from packages.schemas.channel import ChannelMessage, ChannelReply
from packages.schemas.chat import ChatRequest
from packages.schemas.qq import OneBotEvent


@dataclass(frozen=True)
class OneBotAdaptation:
    message: ChannelMessage | None
    action: str
    display_name: str | None = None
    message_id: str | None = None
    outbound_kind: str | None = None
    outbound_target: str | None = None


@dataclass(frozen=True)
class ChannelProcessResult:
    reply: ChannelReply | None
    action: str
    outbound: QQOutboundResult | None = None


def onebot_to_channel_message(event: OneBotEvent) -> OneBotAdaptation:
    if event.post_type != "message" or event.message_type not in {"private", "group"} or event.user_id is None:
        return OneBotAdaptation(message=None, action="ignored")
    if event.message_type == "group" and event.group_id is None:
        return OneBotAdaptation(message=None, action="ignored")

    content = _text_content(event)
    if content is None:
        return OneBotAdaptation(message=None, action="unsupported")
    if not content:
        return OneBotAdaptation(message=None, action="ignored")

    channel_user_key = str(event.user_id)
    channel_session_key = (
        f"private:{channel_user_key}"
        if event.message_type == "private"
        else f"group:{event.group_id}:user:{channel_user_key}"
    )
    message_id = str(event.message_id) if event.message_id is not None else None
    raw_event_id = f"message:{message_id}" if message_id is not None else _fallback_event_id(
        channel_user_key, channel_session_key, content, event.time
    )
    display_name = (event.sender.card or event.sender.nickname or channel_user_key).strip()[:256] or channel_user_key
    return OneBotAdaptation(
        message=ChannelMessage(
            channel="qq",
            channel_user_key=channel_user_key,
            channel_session_key=channel_session_key,
            message_type="text",
            content=content,
            raw_event_id=raw_event_id,
            raw_timestamp=event.time,
            metadata={"onebot_message_type": event.message_type},
        ),
        action="reply",
        display_name=display_name,
        message_id=message_id,
        outbound_kind=event.message_type,
        outbound_target=channel_user_key if event.message_type == "private" else str(event.group_id),
    )


class QQChannelService:
    def __init__(self, session: Session, router: ProviderRouter, knowledge_service: KnowledgeService | None = None) -> None:
        self.session = session
        self.router = router
        self.knowledge_service = knowledge_service

    async def process(
        self,
        message: ChannelMessage,
        *,
        display_name: str,
        message_id: str | None,
        outbound_sender: QQOutboundSender,
        outbound_enabled: bool,
        outbound_kind: str,
        outbound_target: str,
    ) -> ChannelProcessResult:
        event = self.session.scalar(
            select(ChannelEvent).where(
                ChannelEvent.channel == message.channel,
                ChannelEvent.raw_event_id == message.raw_event_id,
            )
        )
        if event is not None:
            if event.status == "replied" and event.reply_content is not None:
                return ChannelProcessResult(
                    reply=ChannelReply(content=event.reply_content),
                    action="reply",
                    outbound=QQOutboundResult(enabled=outbound_enabled, status="skipped_duplicate"),
                )
            if event.status == "processing":
                return ChannelProcessResult(reply=None, action="ignored")

        user = self._resolve_user(message.channel_user_key, display_name)
        chat_session = self._resolve_session(message, user)
        if event is None:
            event = ChannelEvent(
                channel=message.channel,
                raw_event_id=message.raw_event_id,
                channel_user_key=message.channel_user_key,
                channel_session_key=message.channel_session_key,
                user_id=user.id,
                chat_session_id=chat_session.id,
                message_id=message_id,
                status="processing",
            )
            self.session.add(event)
        else:
            event.status = "processing"
        self.session.commit()

        try:
            card_id = self._resolve_card_id(outbound_kind, outbound_target)
            result = await ChatService(self.session, self.router, self.knowledge_service).chat(
                ChatRequest(
                    channel="qq",
                    session_id=chat_session.id,
                    user_id=str(user.id),
                    text=message.content,
                    metadata=message.metadata,
                    card_id=card_id,
                )
            )
        except Exception:
            event.status = "failed"
            self.session.commit()
            raise

        event.status = "replied"
        event.reply_content = result.response.speech
        self.session.commit()
        outbound = await self._send_outbound(outbound_sender, outbound_kind, outbound_target, result.response.speech)
        event.outbound_status = outbound.status
        if outbound.status == "sent":
            event.outbound_sent_at = datetime.now(UTC)
            event.outbound_error_code = None
        elif outbound.status.startswith("failed:"):
            event.outbound_error_code = outbound_error_code(outbound)
        self.session.commit()
        return ChannelProcessResult(reply=ChannelReply(content=result.response.speech), action="reply", outbound=outbound)

    def _resolve_card_id(self, outbound_kind: str, outbound_target: str) -> str | None:
        scopes = ["qq-default"]
        if outbound_kind == "group":
            scopes.insert(0, f"qq-group:{outbound_target}")
        for scope in scopes:
            binding = self.session.scalar(select(CharacterScopeBinding).where(CharacterScopeBinding.scope == scope))
            if binding is not None:
                card = self.session.get(CharacterCard, binding.card_id)
                if card is not None and card.status != "archived":
                    return card.card_id
        return None

    async def _send_outbound(
        self, sender: QQOutboundSender, outbound_kind: str, outbound_target: str, text: str
    ) -> QQOutboundResult:
        try:
            if outbound_kind == "private":
                return await sender.send_private_text(outbound_target, text)
            if outbound_kind == "group":
                return await sender.send_group_text(outbound_target, text)
        except QQOutboundError as exc:
            return QQOutboundResult(enabled=True, status=f"failed:{exc.code}")
        except Exception:
            return QQOutboundResult(enabled=True, status="failed:unexpected")
        return QQOutboundResult(enabled=False, status="noop")

    def _resolve_user(self, channel_user_key: str, display_name: str) -> User:
        account = self.session.scalar(
            select(OAuthAccount).where(
                OAuthAccount.provider == "qq",
                OAuthAccount.provider_subject == channel_user_key,
            )
        )
        if account is not None:
            user = self.session.get(User, account.user_id)
            if user is None or not user.is_active:
                raise PermissionError("QQ user is inactive")
            return user

        user = User(display_name=display_name, username=None, email=None, auth_type="channel", is_active=True)
        self.session.add(user)
        self.session.flush()
        self.session.add(OAuthAccount(user_id=user.id, provider="qq", provider_subject=channel_user_key, display_name=display_name))
        return user

    def _resolve_session(self, message: ChannelMessage, user: User) -> SessionRecord:
        session_id = f"qq:{message.channel_session_key}"
        record = self.session.get(SessionRecord, session_id)
        if record is None:
            record = SessionRecord(
                id=session_id,
                channel="qq",
                user_id=str(user.id),
                owner_user_id=user.id,
                channel_user_key=message.channel_user_key,
            )
            self.session.add(record)
            self.session.flush()
        elif record.owner_user_id != user.id:
            raise PermissionError("QQ session owner mismatch")
        return record


def _text_content(event: OneBotEvent) -> str | None:
    if isinstance(event.message, str):
        if "[CQ:" in event.message:
            return None
        return event.message.strip()
    if isinstance(event.message, list):
        if any(segment.type != "text" for segment in event.message):
            return None
        return "".join(str(segment.data.get("text", "")) for segment in event.message).strip()
    if event.raw_message is not None and "[CQ:" not in event.raw_message:
        return event.raw_message.strip()
    return ""


def _fallback_event_id(channel_user_key: str, channel_session_key: str, content: str, timestamp: int | None) -> str:
    source = "\x1f".join(["qq", channel_user_key, channel_session_key, content, str(timestamp or "")])
    return f"sha256:{hashlib.sha256(source.encode('utf-8')).hexdigest()}"


def outbound_error_code(result: QQOutboundResult) -> str | None:
    return result.status.partition(":")[2] or None