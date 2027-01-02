import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.chat.service import ChatService
from packages.channels.outbound import QQOutboundError, QQOutboundResult, QQOutboundSender
from packages.knowledge.service import KnowledgeService
from packages.memory.service import personal_memory_session
from packages.persistence.models import (
    ChannelEvent, CharacterCard, CharacterScopeBinding, OAuthAccount, QQIdentityBinding,
    SessionRecord, User,
)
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
    bot_id: str | None = None
    mention_user_id: str | None = None
    reply_to_message_id: str | None = None
    reason: str | None = None
    sender_role: str | None = None
    mentioned_bot: bool = False


@dataclass(frozen=True)
class ChannelProcessResult:
    reply: ChannelReply | None
    action: str
    outbound: QQOutboundResult | None = None


class QQRateLimitError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def onebot_to_channel_message(
    event: OneBotEvent,
    *,
    group_enabled: bool = False,
    group_allowlist: set[str] | frozenset[str] = frozenset(),
    require_group_mention: bool = True,
    known_bot_user_ids: set[str] | frozenset[str] = frozenset(),
) -> OneBotAdaptation:
    if event.post_type != "message" or event.message_type not in {"private", "group"} or event.user_id is None:
        return OneBotAdaptation(message=None, action="ignored", reason="not_a_message")
    channel_user_key = str(event.user_id)
    bot_id = str(event.self_id) if event.self_id is not None else None
    if not channel_user_key.isdecimal() or channel_user_key in known_bot_user_ids:
        return OneBotAdaptation(message=None, action="ignored", reason="known_bot_sender")
    if bot_id is not None and channel_user_key == bot_id:
        return OneBotAdaptation(message=None, action="ignored", reason="bot_self_event")

    if event.message_type == "group":
        group_reason = (
            "group_chat_disabled" if not group_enabled
            else "invalid_group" if event.group_id is None or not str(event.group_id).isdecimal()
            else "group_not_allowlisted" if str(event.group_id) not in group_allowlist
            else "anonymous_sender" if event.sub_type == "anonymous"
            else "bot_role_sender" if event.sender.role == "bot"
            else None
        )
        if group_reason is not None:
            return OneBotAdaptation(message=None, action="ignored", reason=group_reason)

    content, mentioned_bot, reply_to_message_id = _text_content(event, bot_id)
    if content is None:
        return OneBotAdaptation(message=None, action="unsupported", reason="unsupported_segment")
    if not content:
        return OneBotAdaptation(message=None, action="ignored", reason="empty_text")
    if event.message_type == "group" and require_group_mention and not mentioned_bot:
        return OneBotAdaptation(message=None, action="ignored", reason="mention_required")

    channel_session_key = (
        f"private:{channel_user_key}"
        if event.message_type == "private"
        else f"group:{event.group_id}:user:{channel_user_key}"
    )
    message_id = str(event.message_id) if event.message_id is not None else None
    if message_id is not None and not message_id.isdecimal():
        message_id = None
    event_scope = f"onebot:v11:bot:{bot_id or 'unknown'}:{channel_session_key}"
    raw_event_id = (
        f"{event_scope}:message:{message_id}"
        if message_id is not None
        else _fallback_event_id(event_scope, content, event.time)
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
            metadata={
                "onebot_message_type": event.message_type,
                "onebot_bot_id": bot_id or "",
                "onebot_group_id": str(event.group_id) if event.group_id is not None else "",
                "onebot_mentioned_bot": mentioned_bot,
                "onebot_reply_to_message_id": reply_to_message_id,
            },
        ),
        action="reply",
        display_name=display_name,
        message_id=message_id,
        outbound_kind=event.message_type,
        outbound_target=channel_user_key if event.message_type == "private" else str(event.group_id),
        bot_id=bot_id,
        mention_user_id=channel_user_key if event.message_type == "group" and mentioned_bot else None,
        reply_to_message_id=reply_to_message_id,
        reason="private_message" if event.message_type == "private" else "group_message",
        sender_role=event.sender.role,
        mentioned_bot=mentioned_bot,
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
        daily_reply_limit: int = 200,
        per_minute_reply_limit: int = 5,
        batch_tail: tuple[OneBotAdaptation, ...] = (),
        trigger_reason: str | None = None,
        personal_memory: bool = False,
        allow_knowledge_embedding: bool = True,
    ) -> ChannelProcessResult:
        self._lock_event_claim()
        if batch_tail:
            batch_messages = [(message, message_id)]
            for item in batch_tail:
                assert item.message is not None
                batch_messages.append((item.message, item.message_id))
            seen = set(self.session.scalars(select(ChannelEvent.raw_event_id).where(
                ChannelEvent.channel == message.channel,
                ChannelEvent.raw_event_id.in_([part.raw_event_id for part, _ in batch_messages]),
            )))
            new_messages = [(part, identifier) for part, identifier in batch_messages if part.raw_event_id not in seen]
            if not new_messages:
                self.session.rollback()
                return ChannelProcessResult(reply=None, action="ignored")
            message, message_id = new_messages[0]
        else:
            new_messages = [(message, message_id)]
        event = self.session.scalar(
            select(ChannelEvent).where(
                ChannelEvent.channel == message.channel,
                ChannelEvent.raw_event_id == message.raw_event_id,
            )
        )
        if event is not None:
            status = event.status.upper()
            if status in {"GENERATED", "SENDING", "SENT", "DELIVERY_UNKNOWN", "FAILED", "REPLIED"}:
                reply_content = event.reply_content
                self.session.rollback()
                if reply_content is None:
                    return ChannelProcessResult(reply=None, action="ignored")
                return ChannelProcessResult(
                    reply=ChannelReply(content=reply_content),
                    action="reply",
                    outbound=QQOutboundResult(enabled=outbound_enabled, status="skipped_duplicate"),
                )
            if status in {"PROCESSING", "CANCELLED", "MERGED"}:
                self.session.rollback()
                return ChannelProcessResult(reply=None, action="ignored")

        try:
            self._check_rate_limit(
                message.channel_user_key,
                daily_reply_limit,
                per_minute_reply_limit,
            )
            user = self._resolve_user(message.channel_user_key, display_name)
            chat_session = self._resolve_session(message, user)
        except (QQRateLimitError, PermissionError):
            self.session.rollback()
            raise
        def record(part: ChannelMessage, identifier: str | None, status: str) -> ChannelEvent:
            return ChannelEvent(
                channel=message.channel,
                raw_event_id=part.raw_event_id,
                channel_user_key=message.channel_user_key,
                channel_session_key=message.channel_session_key,
                bot_id=str(message.metadata.get("onebot_bot_id") or "") or None,
                message_type=str(message.metadata.get("onebot_message_type") or "") or None,
                group_id=str(message.metadata.get("onebot_group_id") or "") or None,
                user_id=user.id,
                chat_session_id=chat_session.id,
                message_id=identifier,
                status=status,
                outbound_target=outbound_target,
                trigger_reason=trigger_reason,
            )
        if event is None:
            event = record(message, message_id, "PROCESSING")
            self.session.add(event)
        else:
            event.status = "PROCESSING"
        self.session.add_all(record(part, identifier, "MERGED") for part, identifier in new_messages[1:])
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            existing = self.session.scalar(
                select(ChannelEvent).where(
                    ChannelEvent.channel == message.channel,
                    ChannelEvent.raw_event_id == message.raw_event_id,
                )
            )
            if existing is None:
                raise
            if existing.reply_content is not None:
                return ChannelProcessResult(
                    reply=ChannelReply(content=existing.reply_content),
                    action="reply",
                    outbound=QQOutboundResult(enabled=outbound_enabled, status="skipped_duplicate"),
                )
            return ChannelProcessResult(reply=None, action="ignored")
        try:
            card_id = self._resolve_card_id(outbound_kind, outbound_target)
            memory_owner = (
                user.id if personal_memory and outbound_kind == "private" and self._bound_identity(message.channel_user_key, user)
                and personal_memory_session(chat_session) and chat_session.owner_user_id == user.id
                else None
            )
            knowledge_reader = self.knowledge_service
            if memory_owner is not None and knowledge_reader is not None:
                knowledge_reader = knowledge_reader.for_user_chat(memory_owner)
            result = await ChatService(self.session, self.router, knowledge_reader).chat(
                ChatRequest(
                    channel="qq",
                    session_id=chat_session.id,
                    user_id=str(user.id),
                    text="\n".join(part.content for part, _ in new_messages),
                    metadata={
                        **message.metadata,
                        **({"onebot_batch_message_ids": [identifier for _, identifier in new_messages]}
                           if len(new_messages) > 1 else {}),
                    },
                    card_id=card_id,
                ),
                memory_owner=memory_owner,
                allow_knowledge_embedding=allow_knowledge_embedding,
            )
        except Exception:
            self.session.execute(
                update(ChannelEvent)
                .where(ChannelEvent.id == event.id, ChannelEvent.status == "PROCESSING")
                .values(status="FAILED", failure_category="generation_failed")
                .execution_options(synchronize_session=False)
            )
            self.session.commit()
            raise

        generated = self.session.execute(
            update(ChannelEvent)
            .where(ChannelEvent.id == event.id, ChannelEvent.status == "PROCESSING")
            .values(
                status="GENERATED", reply_content=result.response.speech, failure_category=None,
                model_provider=str(getattr(result, "provider", "") or "")[:64] or None,
            )
            .execution_options(synchronize_session=False)
        )
        self.session.commit()
        self.session.refresh(event)
        if generated.rowcount != 1 or event.status != "GENERATED":
            return ChannelProcessResult(reply=None, action="ignored")
        if outbound_enabled:
            claimed = self.session.execute(
                update(ChannelEvent)
                .where(ChannelEvent.id == event.id, ChannelEvent.status == "GENERATED")
                .values(status="SENDING", delivery_attempted_at=datetime.now(UTC))
                .execution_options(synchronize_session=False)
            )
            self.session.commit()
            self.session.refresh(event)
            if claimed.rowcount != 1 or event.status != "SENDING":
                return ChannelProcessResult(reply=None, action="ignored")
        try:
            outbound = await self._send_outbound(
                outbound_sender,
                outbound_kind,
                outbound_target,
                result.response.speech,
                enabled=outbound_enabled,
                mention_user_id=message.channel_user_key if outbound_kind == "group" else None,
                reply_to_message_id=message.metadata.get("onebot_reply_to_message_id"),
            )
        except Exception as exc:
            event.status = "DELIVERY_UNKNOWN"
            event.outbound_status = "delivery_unknown"
            event.failure_category = "delivery_unknown"
            event.outbound_error_code = type(exc).__name__[:64]
            self.session.commit()
            raise
        event.outbound_status = outbound.status
        if outbound.status == "sent":
            event.outbound_sent_at = datetime.now(UTC)
            event.outbound_error_code = None
            event.outbound_message_id = outbound.message_id
            event.status = "SENT"
        elif outbound.status == "delivery_unknown":
            event.status = "DELIVERY_UNKNOWN"
            event.failure_category = "delivery_unknown"
            event.outbound_error_code = outbound_error_code(outbound)
        elif outbound.status.startswith("failed:"):
            event.status = "FAILED"
            event.failure_category = "delivery_failed"
            event.outbound_error_code = outbound_error_code(outbound)
        self.session.commit()
        return ChannelProcessResult(reply=ChannelReply(content=result.response.speech), action="reply", outbound=outbound)

    def _lock_event_claim(self) -> None:
        dialect = self.session.get_bind().dialect.name
        if dialect == "sqlite":
            if self.session.in_transaction():
                self.session.commit()
            self.session.execute(text("BEGIN IMMEDIATE"))
        elif dialect == "postgresql":
            self.session.execute(text("SELECT pg_advisory_xact_lock(130909)"))

    def _check_rate_limit(
        self,
        channel_user_key: str,
        daily_limit: int,
        per_minute_limit: int,
    ) -> None:
        now = datetime.now(UTC)
        count_statement = select(func.count()).select_from(ChannelEvent).where(
            ChannelEvent.channel == "qq",
            ChannelEvent.channel_user_key == channel_user_key,
            ChannelEvent.status.in_((
                "PENDING", "PROCESSING", "GENERATED", "SENDING", "SENT", "DELIVERY_UNKNOWN", "FAILED",
                "pending", "processing", "replied", "failed",
            )),
        )
        daily_count = self.session.scalar(
            count_statement.where(ChannelEvent.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0))
        ) or 0
        if daily_count >= daily_limit:
            raise QQRateLimitError("daily_limit")
        minute_count = self.session.scalar(
            count_statement.where(ChannelEvent.created_at >= now - timedelta(minutes=1))
        ) or 0
        if minute_count >= per_minute_limit:
            raise QQRateLimitError("per_minute_limit")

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
        self,
        sender: QQOutboundSender,
        outbound_kind: str,
        outbound_target: str,
        text: str,
        *,
        enabled: bool,
        mention_user_id: str | None = None,
        reply_to_message_id: object = None,
    ) -> QQOutboundResult:
        if not enabled:
            return QQOutboundResult(enabled=False, status="disabled")
        quote_id = reply_to_message_id if isinstance(reply_to_message_id, str) else None
        try:
            if outbound_kind == "private":
                return await sender.send_private_text(
                    outbound_target, text, reply_to_message_id=quote_id,
                )
            if outbound_kind == "group":
                return await sender.send_group_text(
                    outbound_target, text, mention_user_id=mention_user_id,
                    reply_to_message_id=quote_id,
                )
        except QQOutboundError as exc:
            if (
                exc.code in {"timeout", "request_error", "invalid_response"}
                or exc.code.startswith("http_5")
            ):
                return QQOutboundResult(enabled=True, status="delivery_unknown")
            return QQOutboundResult(enabled=True, status=f"failed:{exc.code}")
        return QQOutboundResult(enabled=False, status="disabled")

    def _bound_identity(self, channel_user_key: str, user: User) -> bool:
        binding = self.session.get(QQIdentityBinding, channel_user_key)
        return binding is not None and binding.revoked_at is None and binding.user_id == user.id

    def _resolve_user(self, channel_user_key: str, display_name: str) -> User:
        binding = self.session.get(QQIdentityBinding, channel_user_key)
        if binding is not None and binding.revoked_at is None:
            bound_user = self.session.get(User, binding.user_id)
            if bound_user is None or not bound_user.is_active:
                raise PermissionError("QQ binding owner is inactive")
            return bound_user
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
        if record is not None and record.owner_user_id != user.id:
            session_id = f"{session_id}:owner:{user.id}"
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


def _text_content(event: OneBotEvent, bot_id: str | None) -> tuple[str | None, bool, str | None]:
    if isinstance(event.message, str):
        source = event.message
    elif isinstance(event.message, list):
        parts: list[str] = []
        mentioned = False
        reply_id = None
        for segment in event.message:
            if segment.type == "text":
                text = segment.data.get("text", "")
                if not isinstance(text, str):
                    return None, False, None
                parts.append(text)
            elif segment.type == "at":
                target = segment.data.get("qq", segment.data.get("user_id"))
                if target is not None and bot_id is not None and str(target) == bot_id:
                    mentioned = True
            elif segment.type == "reply":
                value = segment.data.get("id")
                if value is not None and str(value).isdecimal():
                    reply_id = str(value)
            else:
                return None, False, None
        return "".join(parts).strip(), mentioned, reply_id
    elif event.raw_message is not None:
        source = event.raw_message
    else:
        return "", False, None

    cq_items = list(re.finditer(r"\[CQ:([a-zA-Z0-9_]+)(?:,([^\]]*))?\]", source))
    mention_ids: list[str] = []
    reply_id = None
    for item in cq_items:
        kind, arguments = item.group(1), item.group(2) or ""
        fields = dict(
            field.split("=", 1) for field in arguments.split(",")
            if "=" in field
        )
        if kind == "at" and fields.get("qq", "").isdecimal():
            mention_ids.append(fields["qq"])
        elif kind == "reply" and fields.get("id", "").isdecimal():
            reply_id = fields["id"]
        else:
            return None, False, None
    stripped = re.sub(r"\[CQ:[a-zA-Z0-9_]+(?:,[^\]]*)?\]", "", source).strip()
    if "[CQ:" in stripped:
        return None, False, None
    return stripped, bot_id is not None and bot_id in mention_ids, reply_id


def _fallback_event_id(event_scope: str, content: str, timestamp: int | None) -> str:
    source = "\x1f".join([event_scope, content, str(timestamp or "")])
    return f"sha256:{hashlib.sha256(source.encode('utf-8')).hexdigest()}"


def outbound_error_code(result: QQOutboundResult) -> str | None:
    return result.status.partition(":")[2] or None


def cancel_onebot_recalled_event(session: Session, event: OneBotEvent) -> bool:
    if (
        event.post_type != "notice"
        or event.notice_type not in {"group_recall", "friend_recall"}
        or event.self_id is None
        or event.message_id is None
        or event.user_id is None
    ):
        return False
    statement = select(ChannelEvent).where(
        ChannelEvent.channel == "qq",
        ChannelEvent.bot_id == str(event.self_id),
        ChannelEvent.message_id == str(event.message_id),
        ChannelEvent.channel_user_key == str(event.user_id),
        ChannelEvent.status.in_(("PENDING", "PROCESSING", "GENERATED")),
    )
    if event.notice_type == "group_recall":
        if event.group_id is None:
            return False
        statement = statement.where(ChannelEvent.group_id == str(event.group_id))
    else:
        statement = statement.where(ChannelEvent.group_id.is_(None))
    channel_event = session.scalar(statement)
    if channel_event is None:
        return False
    channel_event.status = "CANCELLED"
    channel_event.failure_category = "message_recalled"
    session.commit()
    return True