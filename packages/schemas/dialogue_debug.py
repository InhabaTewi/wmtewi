from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class DebugSessionCreate(BaseModel):
    scope: str = Field(default="dialogue-debug", min_length=1, max_length=128)
    card_id: str | None = Field(default=None, max_length=128)


class DebugSessionSwitchCard(BaseModel):
    card_id: str | None = Field(default=None, max_length=128)


class DebugSessionClear(BaseModel):
    confirm: Literal["CLEAR_DEBUG_SESSION"]


class DebugSendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    provider_override: str | None = Field(default=None, max_length=128)
    model_override: str | None = Field(default=None, max_length=256)
    raw_debug: bool = False


class DebugSessionRead(BaseModel):
    id: UUID
    session_id: str
    scope: str
    card_id: str | None
    created_at: datetime
    updated_at: datetime


class DebugAuditRead(BaseModel):
    action: str
    result: str
    session_id: str | None
    scope: str | None
    card_id: str | None
    metadata: dict[str, object]
    created_at: datetime


class DebugSessionDetailRead(DebugSessionRead):
    message_count: int
    message_summary: list[dict[str, object]]
    audits: list[DebugAuditRead]


class DebugSendRead(BaseModel):
    session_id: str
    trace_id: UUID
    provider: str
    model_id: str | None
    runtime_mode: str
    assistant_message: str
    timing: dict[str, int | float | None]
    debug_payload_available: bool
    debug_payload: dict[str, object] | None = None
    response_source: Literal["provider", "fixed_qa"] = "provider"
    graph_memory_context: dict[str, object] | None = None