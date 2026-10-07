from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


OperationAction = Literal[
    "napcat.start",
    "napcat.stop",
    "napcat.login_gateway.create",
    "napcat.login_gateway.close",
]


class OperationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_phrase: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    reason: str | None = Field(default=None, max_length=256)


class OperationResultRead(BaseModel):
    action: str
    target: str
    result: Literal["success", "rejected", "failed", "unavailable"]
    request_id: str | None = None
    confirmation_matched: bool | None = None
    redacted_summary: str
    credential_generated: bool | None = None
    expires_at: datetime | None = None


class OperationsStatusRead(BaseModel):
    system: dict[str, object]
    napcat: dict[str, object]
    release: dict[str, object]


class OperationsReportsRead(BaseModel):
    reports: list[dict[str, object]]


class AdminOperationAuditRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    action: str
    target: str
    result: str
    request_id: str | None
    confirmation_matched: bool
    redacted_summary: str
    created_at: datetime