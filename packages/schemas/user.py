from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from packages.schemas.chat import KnowledgeSource
from packages.schemas.model_routing import RoutingMode, RoutingOptions, ScopeSet, TargetRevision


class DevLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str | None = Field(default=None, min_length=1, max_length=256)
    admin: bool = False


class PasswordLoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=320)
    password: SecretStr = Field(min_length=8, max_length=1024)

    @field_validator("identifier")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("identifier must not be blank")
        return value


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    username: str | None
    auth_type: str
    is_active: bool
    is_admin: bool
    role: Literal["admin", "operator", "editor", "viewer"] = "viewer"
    permissions: list[str] = Field(default_factory=list)


class UserManagementCreate(BaseModel):
    username: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.-]+$")
    display_name: str = Field(min_length=1, max_length=256)
    role: Literal["admin", "operator", "editor", "viewer"] = "viewer"
    initial_password: SecretStr = Field(min_length=12, max_length=1024)
    enabled: bool = True


class UserManagementRolePatch(BaseModel):
    role: Literal["admin", "operator", "editor", "viewer"]
    confirm: bool


class UserManagementStatusPatch(BaseModel):
    enabled: bool
    confirm: bool


class UserManagementPasswordReset(BaseModel):
    new_password: SecretStr = Field(min_length=12, max_length=1024)
    revoke_sessions: bool = True
    confirm: bool


class ChangeOwnPassword(BaseModel):
    current_password: SecretStr = Field(min_length=8, max_length=1024)
    new_password: SecretStr = Field(min_length=12, max_length=1024)


class UserManagementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str | None
    display_name: str
    role: Literal["admin", "operator", "editor", "viewer"]
    enabled: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None


class AuthTokenRead(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserRead


class UserSessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=256)


class UserSessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    channel: str
    title: str | None
    created_at: datetime
    updated_at: datetime


class UserMessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    content: str
    trace_id: UUID | None
    created_at: datetime
    knowledge_sources: list[KnowledgeSource] = Field(default_factory=list)
    inference: dict[str, str | int | bool | None] | None = None


ChatMode = RoutingMode


class UserChatMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    model_mode: ChatMode | None = None
    allow_external_analysis: bool = Field(default=False, strict=True)
    require_knowledge_sources: bool = Field(default=False, strict=True)
    metadata: dict[str, object] = Field(default_factory=dict)
    generation_id: UUID | None = None
    routing: RoutingOptions | None = None
    consent_once: ScopeSet | None = None
    consent_revision: TargetRevision | None = None
    knowledge_document_id: UUID | None = None

    @field_validator("content")
    @classmethod
    def require_nonempty_content(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("content must not be blank")
        return value


class UserChatMessageResult(BaseModel):
    session_id: str
    user_message: UserMessageRead
    assistant_message: UserMessageRead
    trace_id: UUID
    provider: str
    runtime_mode: Literal["local", "api"]