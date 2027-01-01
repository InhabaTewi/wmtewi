import re

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, aliased

from packages.memory.extraction import may_store
from packages.persistence.models import InteractionTrace, MemoryAtomRecord, Message, SessionRecord
from packages.persistence.ordering import message_order_desc
from packages.schemas.chat import SessionSummaryEntry

SESSION_GOAL = re.compile(
    r"^(?:this session\b|today we(?: will|'ll)\b|our task is\b|本次会话|今天我们(?:要|需要)|我们本次的任务)", re.I,
)


def visible_history(
    session_id: str, user_id: str, channel: str, *, external_only: bool = False,
) -> Select[tuple[Message]]:
    source = aliased(Message)
    history = select(Message).join(SessionRecord, SessionRecord.id == Message.session_id).where(
        Message.session_id == session_id, SessionRecord.user_id == user_id, SessionRecord.channel == channel,
        ~select(MemoryAtomRecord.id).where(
            MemoryAtomRecord.source_message_id.in_(
                select(source.id).where(
                    source.session_id == Message.session_id,
                    (source.id == Message.id) | ((Message.trace_id.is_not(None)) & (source.trace_id == Message.trace_id)),
                ).correlate(Message)
            ),
            MemoryAtomRecord.scope == "personal", MemoryAtomRecord.valid_to.is_not(None),
        ).exists(),
    )
    if external_only:
        history = history.where(Message.trace_id.in_(select(InteractionTrace.id).where(
            InteractionTrace.payload["runtime_mode"].as_string() == "api",
        )))
    return history.order_by(*message_order_desc())


def summarize_history(session: Session, history: Select[tuple[Message]]) -> list[SessionSummaryEntry]:
    summary = []
    for message in session.scalars(history.offset(12).limit(60)):
        statement = " ".join(message.content.split())
        if (
            message.role == "user" and SESSION_GOAL.match(statement)
            and may_store(statement) and len(statement.encode("utf-8")) <= 400
        ):
            summary.append(SessionSummaryEntry(source_message_id=message.id, content=statement))
            if len(summary) == 3:
                break
    return summary
