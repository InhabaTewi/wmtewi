"""Deterministic message ordering helpers shared across read paths."""

from __future__ import annotations

from sqlalchemy import case, func
from sqlalchemy.sql.elements import ColumnElement

from packages.persistence.models import Message


def message_role_rank() -> ColumnElement[int]:
    return case(
        (Message.role == "user", 0),
        (Message.role == "assistant", 1),
        else_=2,
    )


def message_order_asc() -> tuple[ColumnElement[object], ...]:
    """Chronological ascending order that always places user before assistant within a turn."""
    turn_group = func.coalesce(Message.trace_id, Message.id)
    return (Message.created_at.asc(), turn_group.asc(), message_role_rank().asc(), Message.id.asc())


def message_order_desc() -> tuple[ColumnElement[object], ...]:
    """Reverse chronological order matching ``reversed(message_order_asc())``."""
    turn_group = func.coalesce(Message.trace_id, Message.id)
    return (Message.created_at.desc(), turn_group.desc(), message_role_rank().desc(), Message.id.desc())
