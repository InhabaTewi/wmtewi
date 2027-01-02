from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.qq import OneBotEvent


QQChatMode = Literal["LOCAL_ONLY", "EXTERNAL_ONLY", "HYBRID_AGENT"]


class QQRuntimePolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_phrase: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    chat_mode: QQChatMode | None = None
    group_chat_enabled: bool | None = None
    external_analysis_enabled: bool | None = None
    outbound_enabled: bool | None = None
    emergency_stop: bool | None = None
    daily_reply_limit: int | None = Field(default=None, ge=1, le=5000)
    per_minute_reply_limit: int | None = Field(default=None, ge=1, le=100)

    @model_validator(mode="after")
    def require_a_change(self) -> "QQRuntimePolicyPatch":
        if not self.model_fields_set.difference({"confirm_phrase", "request_id"}):
            raise ValueError("at least one QQ policy field must be provided")
        return self


class QQRuntimePolicyRead(BaseModel):
    chat_mode: QQChatMode
    effective_chat_mode: QQChatMode
    group_chat_enabled: bool
    effective_group_chat_enabled: bool
    external_analysis_enabled: bool
    effective_external_analysis_enabled: bool
    outbound_enabled: bool
    effective_outbound_enabled: bool
    emergency_stop: bool
    daily_reply_limit: int
    per_minute_reply_limit: int
    updated_at: datetime


class QQBindingChallengeCreated(BaseModel):
    challenge_id: UUID
    one_time_code: str
    expires_at: datetime


class QQBindingChallengeStatus(BaseModel):
    challenge_id: UUID
    state: Literal["waiting_for_qq", "waiting_for_web_confirmation", "expired", "completed"]
    qq_subject_masked: str | None
    expires_at: datetime


class QQBindingConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_phrase: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class QQBindingRead(BaseModel):
    is_bound: bool
    qq_subject_masked: str | None = None
    bound_at: datetime | None = None


class QQChannelEventRead(BaseModel):
    event_id: UUID
    bot_id: str | None
    message_type: str | None
    group_id_masked: str | None
    user_id_masked: str
    status: str
    outbound_status: str | None
    failure_category: str | None
    created_at: datetime


class QQSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: OneBotEvent


class QQSimulationRead(BaseModel):
    action: Literal["reply", "ignored", "unsupported"]
    trigger_model: Literal[False] = False
    allow_reply: bool
    memory_scope: Literal["none", "qq-private-session", "qq-group"]
    outbound_target_masked: str | None
    reason: str
