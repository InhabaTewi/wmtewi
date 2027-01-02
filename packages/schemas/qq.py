from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class OneBotSender(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nickname: str | None = Field(default=None, max_length=256)
    card: str | None = Field(default=None, max_length=256)
    role: str | None = Field(default=None, max_length=32)


class OneBotMessageSegment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str
    data: dict[str, Any] = Field(default_factory=dict)


class OneBotEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    post_type: str
    self_id: int | str | None = None
    message_type: Literal["private", "group"] | None = None
    sub_type: str | None = Field(default=None, max_length=32)
    notice_type: str | None = Field(default=None, max_length=64)
    user_id: int | str | None = None
    group_id: int | str | None = None
    message_id: int | str | None = None
    time: int | None = None
    message: str | list[OneBotMessageSegment] | None = None
    raw_message: str | None = None
    sender: OneBotSender = Field(default_factory=OneBotSender)

    @field_validator("self_id", "user_id", "group_id", "message_id", mode="before")
    @classmethod
    def stringify_identifiers(cls, value: object) -> str | None:
        return str(value) if value is not None else None