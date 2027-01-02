import re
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
    batch_window_ms: int | None = Field(default=None, ge=0, le=3000)
    batch_max_wait_ms: int | None = Field(default=None, ge=1000, le=10000)
    batch_max_items: int | None = Field(default=None, ge=2, le=10)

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
    batch_window_ms: int
    batch_max_wait_ms: int
    batch_max_items: int
    inference_enabled: bool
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
    trigger_reason: str | None = None
    model_provider: str | None = None
    reply_preview: str | None = None
    created_at: datetime


QQReplyMode = Literal["off", "mention", "mention_or_keyword", "all"]
_QQ_ID = re.compile(r"^[0-9]{5,20}$")


class QQGroupPolicyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_phrase: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    enabled: bool = True
    reply_mode: QQReplyMode = "mention"
    nickname_keywords: list[str] = Field(default_factory=list, max_length=8)
    cooldown_seconds: int = Field(default=0, ge=0, le=3600)
    per_minute_limit: int = Field(default=10, ge=1, le=100)
    user_allowlist: list[str] = Field(default_factory=list, max_length=200)
    user_blocklist: list[str] = Field(default_factory=list, max_length=200)
    admin_bypass_cooldown: bool = True

    @model_validator(mode="after")
    def validate_lists(self) -> "QQGroupPolicyWrite":
        if not all(_QQ_ID.fullmatch(value) for value in (*self.user_allowlist, *self.user_blocklist)):
            raise ValueError("QQ user identifiers must be numeric")
        if set(self.user_allowlist) & set(self.user_blocklist):
            raise ValueError("a QQ user cannot be both allowlisted and blocklisted")
        keywords = [keyword.strip() for keyword in self.nickname_keywords]
        if any(not keyword or len(keyword) > 16 for keyword in keywords):
            raise ValueError("nickname keywords must be 1-16 characters")
        self.nickname_keywords = list(dict.fromkeys(keywords))
        self.user_allowlist = list(dict.fromkeys(self.user_allowlist))
        self.user_blocklist = list(dict.fromkeys(self.user_blocklist))
        if self.reply_mode == "mention_or_keyword" and not self.nickname_keywords:
            raise ValueError("mention_or_keyword requires at least one nickname keyword")
        return self


class QQGroupPolicyRead(BaseModel):
    group_id: str
    group_id_masked: str
    allowlisted_by_deployment: bool
    configured: bool
    enabled: bool
    reply_mode: QQReplyMode
    nickname_keywords: list[str]
    cooldown_seconds: int
    per_minute_limit: int
    user_allowlist_masked: list[str]
    user_blocklist_masked: list[str]
    admin_bypass_cooldown: bool
    updated_at: datetime | None = None


class QQEventTraceRead(BaseModel):
    trace_id: UUID
    created_at: datetime
    post_type: str
    message_type: str | None
    notice_type: str | None
    group_id_masked: str | None
    user_id_masked: str | None
    message_id: str | None
    decision: str
    reason: str
    content_preview: str | None
    channel_event_id: UUID | None


class QQTransportStatusRead(BaseModel):
    inbound_enabled: bool
    outbound_sink: Literal["disabled", "contract_capture", "onebot_unverified", "unreachable"]
    real_qq_login: Literal[False] = False
    napcat_state: Literal["not_deployed", "broker_unhealthy", "broker_healthy"]
    inference_enabled: bool
    emergency_stop: bool
    buffered_messages: int
    recoverable_messages: int


class QQBufferRecoveryRead(BaseModel):
    recovered_batches: int
    recovered_messages: int
    discarded_messages: int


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
