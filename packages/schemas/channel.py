from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ChannelMessage(BaseModel):
    channel: Literal["qq"]
    channel_user_key: str = Field(min_length=1, max_length=256)
    channel_session_key: str = Field(min_length=1, max_length=256)
    message_type: Literal["text"]
    content: str = Field(min_length=1, max_length=8000)
    raw_event_id: str = Field(min_length=1, max_length=256)
    raw_timestamp: datetime | int | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class ChannelReply(BaseModel):
    content: str
    metadata: dict[str, object] = Field(default_factory=dict)


class ChannelOutboundRead(BaseModel):
    enabled: bool
    status: Literal[
        "noop", "disabled", "sent", "failed", "delivery_unknown", "skipped_duplicate",
    ]


class ChannelWebhookResponse(BaseModel):
    action: Literal["reply", "ignored", "unsupported"]
    message: str | None = None
    outbound: ChannelOutboundRead | None = None