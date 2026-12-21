from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


QQLoginAction = Literal["start", "stop", "prepare", "cancel", "test_send"]


class QQLoginStatusRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["unavailable", "not_configured", "stopped", "starting", "ready", "login_pending", "authenticated", "failed"]
    runtime_available: bool
    login_state: Literal["unavailable", "idle", "pending", "authenticated", "expired", "failed"]
    qr_available: bool
    expires_at: datetime | None = None
    test_send_available: bool
    broker_state: Literal["disabled", "unavailable", "healthy"] = "disabled"
    test_send_state: Literal["disabled", "not_configured", "ready"] = "disabled"
    outbound_enabled: bool = False
    public_exposure: bool = False
    last_error_category: str | None = None


class QQLoginActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_phrase: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    reason: str | None = Field(default=None, max_length=256)


class QQLoginActionRead(BaseModel):
    action: QQLoginAction
    result: Literal["success", "rejected", "failed", "unavailable"]
    request_id: str
    confirmation_matched: bool
    status: QQLoginStatusRead