from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.shared_config import reject_secret_fields

MemorySemanticType = Literal["preference", "stable_fact", "relationship", "promise", "state_change", "plot_point", "episodic_summary"]


class MemoryAtomEditPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    semantic_type: MemorySemanticType | None = None
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    importance: float | None = Field(default=None, ge=0, le=1)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def meaningful_and_safe(self):
        values = self.model_dump(exclude_none=True)
        if not values:
            raise ValueError("At least one editable field is required.")
        reject_secret_fields(values)
        if any("bearer " in value.lower() or "postgres://" in value.lower() or "mysql://" in value.lower() for value in values.values() if isinstance(value, str)):
            raise ValueError("Secret-like input is not accepted.")
        return self


class MemoryWorkspaceEditPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_hash: str = Field(min_length=64, max_length=64)
    confirm: str
    reason: str | None = Field(default=None, max_length=512)
    payload: MemoryAtomEditPayload


class MemoryWorkspaceDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_record_hash: str = Field(min_length=64, max_length=64)
    confirm: str
    reason: str | None = Field(default=None, max_length=512)


class MemoryWorkspaceDeleteSchemaRead(BaseModel):
    delete_supported: bool
    reason: str | None = None
    view_type: str
    record_id: str
    current_record_hash: str | None = None
    safe_record_preview: dict[str, object] = Field(default_factory=dict)
    requires_confirm: bool = True
    confirm_phrase: str = "DELETE_MEMORY_RECORD"
    destructive: bool = True
    soft_delete: bool = False


class MemoryWorkspaceDeleteResultRead(BaseModel):
    record_hash: str
    record: dict[str, object]
    soft_delete: bool = True


class MemoryWorkspaceClearPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view_type: str = "atom"
    scope: str | None = Field(default=None, max_length=256)
    card_id: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=256)
    semantic_type: MemorySemanticType | None = None
    keyword: str | None = Field(default=None, max_length=256)
    include_turns: bool = False
    include_training_examples: bool = False


class MemoryWorkspaceClearPreviewRead(BaseModel):
    clear_supported: bool
    preview_only: bool = True
    matched_counts: dict[str, int]
    sample_records: list[dict[str, object]] = Field(default_factory=list)
    requires_confirm: bool = True
    confirm_phrase: str = "CLEAR_MEMORY_RANGE"
    reason: str
    target_stage: str = "T09-11D-5B"


class MemoryWorkspaceEditSchemaRead(BaseModel):
    edit_supported: bool
    reason: str | None = None
    editable_fields: list[str]
    validation_rules: dict[str, str]
    current_record_hash: str | None = None
    safe_current_payload: dict[str, object] = Field(default_factory=dict)
    destructive: bool = False


class MemoryWorkspaceEditResultRead(BaseModel):
    record_hash: str
    record: dict[str, object]


class MemoryWorkspaceRevisionRead(BaseModel):
    revision_number: int
    changed_fields: list[str]
    record_hash_before: str
    record_hash_after: str
    edited_at: str
    edited_by_user_id: str | None
    reason: str | None
    safe_before_snapshot: dict[str, object]
    safe_after_snapshot: dict[str, object]


class MemoryWorkspaceAuditRead(BaseModel):
    action: str
    view_type: str
    record_id: str | None
    actor_user_id: str | None
    scope: str | None
    session_id: str | None
    result: str
    reason: str | None
    changed_fields: list[str]
    created_at: str