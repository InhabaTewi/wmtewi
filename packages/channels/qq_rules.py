"""Per-group QQ reply rules, inbound decision traces and the persistent batch buffer."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.channels.qq import OneBotAdaptation
from packages.persistence.models import ChannelEvent, QQEventTrace, QQGroupPolicy, QQInboundBuffer
from packages.schemas.channel import ChannelMessage
from packages.schemas.qq import OneBotEvent

_COUNTED_STATUSES = ("PROCESSING", "GENERATED", "SENDING", "SENT", "DELIVERY_UNKNOWN", "FAILED")
_VOCATIVE_TAIL = re.compile(r"^(?:$|[\s,，。.!！?？:：~～、]+)")
BUFFER_CLAIM_STALE_SECONDS = 120


@dataclass(frozen=True)
class GroupDecision:
    allowed: bool
    reason: str
    trigger: str | None = None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def addressed_by_nickname(content: str, keywords: list[str]) -> bool:
    """Only a vocative use of the nickname at the start of the message counts as addressing the bot."""
    text = content.lstrip()
    for keyword in keywords:
        if keyword and text.startswith(keyword) and _VOCATIVE_TAIL.match(text[len(keyword):]):
            return True
    return False


def quotes_bot_reply(session: Session, adapted: OneBotAdaptation) -> bool:
    if not adapted.reply_to_message_id or not adapted.bot_id or adapted.message is None:
        return False
    group_id = adapted.message.metadata.get("onebot_group_id") or None
    return session.scalar(
        select(func.count()).select_from(ChannelEvent).where(
            ChannelEvent.channel == "qq",
            ChannelEvent.bot_id == adapted.bot_id,
            ChannelEvent.group_id == group_id,
            ChannelEvent.outbound_message_id == adapted.reply_to_message_id,
        )
    ) > 0


def evaluate_group_rules(
    session: Session,
    adapted: OneBotAdaptation,
    *,
    require_mention_default: bool,
    follow_up_pending: bool = False,
) -> GroupDecision:
    assert adapted.message is not None
    group_id = str(adapted.message.metadata.get("onebot_group_id") or "")
    row = session.get(QQGroupPolicy, group_id)
    mode = row.reply_mode if row is not None else ("mention" if require_mention_default else "all")
    if row is not None and not row.enabled:
        return GroupDecision(False, "group_disabled")
    if mode == "off":
        return GroupDecision(False, "group_reply_off")
    user_key = adapted.message.channel_user_key
    if row is not None and user_key in row.user_blocklist:
        return GroupDecision(False, "user_blocklisted")
    if row is not None and row.user_allowlist and user_key not in row.user_allowlist:
        return GroupDecision(False, "user_not_allowlisted")

    if adapted.mentioned_bot:
        trigger = "mention"
    elif quotes_bot_reply(session, adapted):
        trigger = "quote_bot"
    elif mode == "mention_or_keyword" and row is not None and addressed_by_nickname(
        adapted.message.content, list(row.nickname_keywords),
    ):
        trigger = "nickname"
    elif mode == "all":
        trigger = "all"
    elif follow_up_pending:
        trigger = "batch_follow_up"
    else:
        return GroupDecision(False, "not_addressed")

    if trigger == "batch_follow_up" or row is None:
        return GroupDecision(True, "group_rules_passed", trigger)
    now = datetime.now(UTC)
    group_events = select(ChannelEvent.created_at).where(
        ChannelEvent.channel == "qq",
        ChannelEvent.group_id == group_id,
        ChannelEvent.status.in_(_COUNTED_STATUSES),
    )
    bypass = row.admin_bypass_cooldown and adapted.sender_role in {"admin", "owner"}
    if row.cooldown_seconds and not bypass:
        latest = session.scalar(group_events.order_by(ChannelEvent.created_at.desc()).limit(1))
        if latest is not None and _aware(latest) > now - timedelta(seconds=row.cooldown_seconds):
            return GroupDecision(False, "group_cooldown", trigger)
    recent = session.scalar(
        select(func.count()).select_from(group_events.where(
            ChannelEvent.created_at >= now - timedelta(minutes=1),
        ).subquery())
    ) or 0
    if recent >= row.per_minute_limit:
        return GroupDecision(False, "group_rate_limited", trigger)
    return GroupDecision(True, "group_rules_passed", trigger)


def record_trace(
    session: Session,
    event: OneBotEvent,
    *,
    decision: str,
    reason: str,
    adapted: OneBotAdaptation | None = None,
    channel_event_id: Any = None,
) -> None:
    message = adapted.message if adapted is not None else None
    content = message.content if message is not None else None
    session.add(QQEventTrace(
        post_type=str(event.post_type)[:16],
        message_type=str(event.message_type)[:16] if event.message_type else None,
        notice_type=str(event.notice_type)[:64] if event.notice_type else None,
        bot_id=str(event.self_id)[:32] if event.self_id is not None else None,
        group_id=str(event.group_id)[:32] if event.group_id is not None else None,
        channel_user_key=str(event.user_id)[:32] if event.user_id is not None else None,
        message_id=str(event.message_id)[:64] if event.message_id is not None else None,
        raw_event_id=message.raw_event_id[:256] if message is not None else None,
        decision=decision[:24],
        reason=reason[:64],
        content_preview=content[:200] if content else None,
        channel_event_id=channel_event_id,
    ))
    session.commit()


def serialize_adaptation(adapted: OneBotAdaptation, trigger: str | None) -> dict[str, Any]:
    assert adapted.message is not None
    return {
        "message": adapted.message.model_dump(mode="json"),
        "display_name": adapted.display_name,
        "message_id": adapted.message_id,
        "outbound_kind": adapted.outbound_kind,
        "outbound_target": adapted.outbound_target,
        "bot_id": adapted.bot_id,
        "mention_user_id": adapted.mention_user_id,
        "reply_to_message_id": adapted.reply_to_message_id,
        "sender_role": adapted.sender_role,
        "mentioned_bot": adapted.mentioned_bot,
        "trigger": trigger,
    }


def deserialize_adaptation(payload: dict[str, Any]) -> tuple[OneBotAdaptation, str | None]:
    return OneBotAdaptation(
        message=ChannelMessage.model_validate(payload["message"]),
        action="reply",
        display_name=payload.get("display_name"),
        message_id=payload.get("message_id"),
        outbound_kind=payload.get("outbound_kind"),
        outbound_target=payload.get("outbound_target"),
        bot_id=payload.get("bot_id"),
        mention_user_id=payload.get("mention_user_id"),
        reply_to_message_id=payload.get("reply_to_message_id"),
        sender_role=payload.get("sender_role"),
        mentioned_bot=bool(payload.get("mentioned_bot")),
    ), payload.get("trigger")


def batch_key(adapted: OneBotAdaptation) -> str:
    assert adapted.message is not None
    return f"{adapted.bot_id or 'unknown'}|{adapted.message.channel_session_key}"[:320]


def buffer_inbound(session: Session, adapted: OneBotAdaptation, trigger: str | None) -> bool:
    """Persist a message before it waits in the in-memory batch window; False when already known."""
    assert adapted.message is not None
    raw_event_id = adapted.message.raw_event_id
    if session.get(QQInboundBuffer, raw_event_id) is not None:
        return False
    session.add(QQInboundBuffer(
        raw_event_id=raw_event_id,
        batch_key=batch_key(adapted),
        bot_id=adapted.bot_id or "",
        message_id=adapted.message_id or "",
        payload=serialize_adaptation(adapted, trigger),
        state="BUFFERED",
    ))
    try:
        session.commit()
    except IntegrityError:
        # A concurrent duplicate delivery or an early recall tombstone claimed this id first.
        session.rollback()
        return False
    return True


def recalled_before_arrival(session: Session, adapted: OneBotAdaptation) -> bool:
    assert adapted.message is not None
    row = session.get(QQInboundBuffer, adapted.message.raw_event_id)
    return row is not None and row.state == "RECALLED"


def pending_follow_up(session: Session, adapted: OneBotAdaptation, max_wait_ms: int) -> bool:
    since = datetime.now(UTC) - timedelta(milliseconds=max_wait_ms)
    return session.scalar(
        select(func.count()).select_from(QQInboundBuffer).where(
            QQInboundBuffer.batch_key == batch_key(adapted),
            QQInboundBuffer.state == "BUFFERED",
            QQInboundBuffer.created_at >= since,
        )
    ) > 0


def _set_state(session: Session, raw_event_ids: list[str], state: str, *, from_states: tuple[str, ...]) -> int:
    if not raw_event_ids:
        return 0
    result = session.execute(
        update(QQInboundBuffer)
        .where(QQInboundBuffer.raw_event_id.in_(raw_event_ids), QQInboundBuffer.state.in_(from_states))
        .values(state=state, updated_at=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return result.rowcount or 0


def claim_buffered(session: Session, items: tuple[OneBotAdaptation, ...]) -> tuple[OneBotAdaptation, ...]:
    """Move buffered rows to CLAIMED and drop items that were recalled or claimed elsewhere."""
    ids = [item.message.raw_event_id for item in items if item.message is not None]
    rows = {
        row.raw_event_id: row.state
        for row in session.scalars(select(QQInboundBuffer).where(QQInboundBuffer.raw_event_id.in_(ids)))
    }
    keep = tuple(
        item for item in items
        if item.message is not None and rows.get(item.message.raw_event_id, "BUFFERED") == "BUFFERED"
    )
    _set_state(session, [item.message.raw_event_id for item in keep if item.message], "CLAIMED", from_states=("BUFFERED",))
    return keep


def finish_buffered(session: Session, items: tuple[OneBotAdaptation, ...], state: str = "CONSUMED") -> None:
    _set_state(
        session, [item.message.raw_event_id for item in items if item.message is not None], state,
        from_states=("BUFFERED", "CLAIMED"),
    )


def _recall_scope(event: OneBotEvent) -> str | None:
    if event.notice_type not in {"friend_recall", "group_recall"} or not (
        event.self_id and event.user_id and event.message_id
    ):
        return None
    if event.notice_type == "group_recall":
        return f"group:{event.group_id}:user:{event.user_id}" if event.group_id is not None else None
    return f"private:{event.user_id}"


def recall_buffered(session: Session, event: OneBotEvent) -> bool:
    scope = _recall_scope(event)
    if scope is None:
        return False
    row = session.scalar(select(QQInboundBuffer).where(
        QQInboundBuffer.batch_key == f"{event.self_id}|{scope}"[:320],
        QQInboundBuffer.message_id == str(event.message_id),
        QQInboundBuffer.state.in_(("BUFFERED", "CLAIMED")),
    ))
    if row is None:
        return False
    row.state = "RECALLED"
    row.updated_at = datetime.now(UTC)
    session.commit()
    return True


def remember_early_recall(session: Session, event: OneBotEvent) -> bool:
    """Tombstone a recall that overtook its own message so the late message is never answered.

    Webhook deliveries are concurrent, so a recall notice can be handled before the recalled message
    reaches the buffer. The tombstone uses the message's deterministic raw_event_id.
    """
    scope = _recall_scope(event)
    if scope is None or not str(event.message_id).isdecimal():
        return False
    raw_event_id = f"onebot:v11:bot:{event.self_id}:{scope}:message:{event.message_id}"
    if session.get(QQInboundBuffer, raw_event_id) is not None or session.scalar(
        select(ChannelEvent.id).where(ChannelEvent.channel == "qq", ChannelEvent.raw_event_id == raw_event_id)
    ) is not None:
        return False
    session.add(QQInboundBuffer(
        raw_event_id=raw_event_id, batch_key=f"{event.self_id}|{scope}"[:320], bot_id=str(event.self_id),
        message_id=str(event.message_id), payload={}, state="RECALLED",
    ))
    try:
        session.commit()
    except IntegrityError:
        # The message was buffered in the meantime; recall it through the normal path.
        session.rollback()
        return recall_buffered(session, event)
    return True


def stale_buffered_batches(
    session: Session, *, max_wait_ms: int, max_items: int,
) -> tuple[list[list[tuple[OneBotAdaptation, str | None]]], int]:
    """Return orphaned buffered batches (their webhook request died) and the number discarded as already handled."""
    now = datetime.now(UTC)
    buffered_before = now - timedelta(milliseconds=max_wait_ms + 10_000)
    claimed_before = now - timedelta(seconds=BUFFER_CLAIM_STALE_SECONDS)
    rows = list(session.scalars(
        select(QQInboundBuffer).where(
            ((QQInboundBuffer.state == "BUFFERED") & (QQInboundBuffer.created_at < buffered_before))
            | ((QQInboundBuffer.state == "CLAIMED") & (QQInboundBuffer.updated_at < claimed_before))
        ).order_by(QQInboundBuffer.batch_key, QQInboundBuffer.created_at)
    ))
    if not rows:
        return [], 0
    handled = set(session.scalars(select(ChannelEvent.raw_event_id).where(
        ChannelEvent.channel == "qq",
        ChannelEvent.raw_event_id.in_([row.raw_event_id for row in rows]),
    )))
    discarded = [row.raw_event_id for row in rows if row.raw_event_id in handled]
    _set_state(session, discarded, "DISCARDED", from_states=("BUFFERED", "CLAIMED"))
    batches: dict[str, list[tuple[OneBotAdaptation, str | None]]] = {}
    for row in rows:
        if row.raw_event_id in handled:
            continue
        batches.setdefault(row.batch_key, []).append(deserialize_adaptation(row.payload))
    result: list[list[tuple[OneBotAdaptation, str | None]]] = []
    for items in batches.values():
        for start in range(0, len(items), max_items):
            result.append(items[start:start + max_items])
    return result, len(discarded)


def buffer_counts(session: Session, *, max_wait_ms: int) -> tuple[int, int]:
    now = datetime.now(UTC)
    buffered = session.scalar(
        select(func.count()).select_from(QQInboundBuffer).where(QQInboundBuffer.state.in_(("BUFFERED", "CLAIMED")))
    ) or 0
    recoverable = session.scalar(
        select(func.count()).select_from(QQInboundBuffer).where(
            ((QQInboundBuffer.state == "BUFFERED")
             & (QQInboundBuffer.created_at < now - timedelta(milliseconds=max_wait_ms + 10_000)))
            | ((QQInboundBuffer.state == "CLAIMED")
               & (QQInboundBuffer.updated_at < now - timedelta(seconds=BUFFER_CLAIM_STALE_SECONDS)))
        )
    ) or 0
    return buffered, recoverable
