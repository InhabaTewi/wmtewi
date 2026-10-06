from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


CardStatus = Literal["draft", "published", "archived"]


class PromptSummary(BaseModel):
    length: int
    sha256: str
    updated_at: datetime | None = None


class CharacterCardWrite(BaseModel):
    card_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=256)
    nickname: str | None = Field(default=None, max_length=256)
    creator: str | None = Field(default=None, max_length=256)
    version: str = Field(default="1.0", max_length=128)
    description: str = ""
    personality: str = ""
    scenario: str = ""
    system_prompt: str = ""
    post_history_instructions: str = ""
    greetings: list[str] = Field(default_factory=list)
    greetings_group_only: list[str] = Field(default_factory=list)
    notes: str = ""
    notes_multilingual: dict[str, str] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    message_examples: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    extensions: dict[str, Any] = Field(default_factory=dict)
    provider_override: str | None = Field(default=None, max_length=128)
    model_override: str | None = Field(default=None, max_length=256)
    speech_config: dict[str, Any] = Field(default_factory=dict)
    vrm_config: dict[str, Any] = Field(default_factory=dict)
    live2d_config: dict[str, Any] = Field(default_factory=dict)


class CharacterCardPatch(CharacterCardWrite):
    card_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str | None = Field(default=None, min_length=1, max_length=256)


class CharacterCardRead(BaseModel):
    id: UUID
    card_id: str
    name: str
    nickname: str | None
    creator: str | None
    version: str
    description: str
    personality: str
    scenario: str
    greetings: list[str]
    greetings_group_only: list[str]
    notes: str
    notes_multilingual: dict[str, str]
    tags: list[str]
    message_examples: list[str]
    metadata: dict[str, Any]
    extensions: dict[str, Any]
    provider_override: str | None
    model_override: str | None
    speech_config: dict[str, Any]
    vrm_config: dict[str, Any]
    live2d_config: dict[str, Any]
    status: CardStatus
    is_default_debug: bool
    is_default_bot: bool
    system_prompt: PromptSummary
    post_history_instructions: PromptSummary
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class CharacterCardRevisionRead(BaseModel):
    revision_number: int
    created_at: datetime
    note: str | None


class CharacterCardDetailRead(BaseModel):
    card: CharacterCardRead
    revisions: list[CharacterCardRevisionRead]


class ConfirmRequest(BaseModel):
    confirm: bool
    note: str | None = Field(default=None, max_length=512)


class RollbackRequest(ConfirmRequest):
    revision_number: int = Field(ge=1)


class CCv3ImportRequest(BaseModel):
    card: dict[str, Any]


class CharacterScopeBindingWrite(BaseModel):
    card_id: str
    active_session_id: str | None = None


class CharacterGroupBindingWrite(CharacterScopeBindingWrite):
    group_id: str = Field(min_length=1, max_length=256)


class CharacterScopeBindingRead(BaseModel):
    scope: str
    binding_type: str
    target_id: str | None
    card_id: str
    active_session_id: str | None
    updated_at: datetime