from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from packages.schemas.qq import OneBotEvent


ReviewModeName = Literal["off", "review", "training_only"]
ReviewDecisionKind = Literal["candidate", "free_text", "edited", "not_send", "training_only", "silence"]
PreferenceScopeName = Literal["session", "user", "group_user", "global"]
TrainingSampleKind = Literal["sft", "dpo", "proactive", "ranking"]


class ReviewModeWrite(BaseModel):
    scope_type: Literal["global", "group", "private"]
    scope_id: str | None = Field(default=None, min_length=1, max_length=256)
    mode: ReviewModeName
    passive_enabled: bool = True
    proactive_enabled: bool = False

    @model_validator(mode="after")
    def validate_scope(self) -> "ReviewModeWrite":
        if self.scope_type == "global" and self.scope_id is not None:
            raise ValueError("global scope must not include scope_id")
        if self.scope_type != "global" and self.scope_id is None:
            raise ValueError("group and private scopes require scope_id")
        return self


class ReviewModeRead(BaseModel):
    scope_type: str
    scope_id: str | None
    mode: ReviewModeName
    passive_enabled: bool
    proactive_enabled: bool


class ReviewEventIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_identity: str = Field(min_length=1, max_length=128)
    event: OneBotEvent


class ReviewEventIngestRead(BaseModel):
    action: Literal["continue", "review", "duplicate", "ignored"]
    review_event_id: UUID | None = None
    status: str
    generation_error: str | None = None


class ReviewSendPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_identity: str = Field(min_length=1, max_length=128)
    target_type: Literal["private", "group"]
    target_id: str = Field(min_length=1, max_length=128)


class ReviewSendPolicyRead(BaseModel):
    blocked: bool
    mode: ReviewModeName


class ReviewProactiveCreate(BaseModel):
    connection_identity: str = Field(min_length=1, max_length=128)
    target_type: Literal["private", "group"]
    target_id: str = Field(min_length=1, max_length=128)
    idempotency_key: str = Field(min_length=1, max_length=128)
    intent: str = Field(min_length=1, max_length=4000)


class ReviewCandidateRead(BaseModel):
    id: UUID
    generation: int
    source_order: int
    display_order: int
    content: str
    model_version: str | None
    preference_score: float | None = None
    ranking_reasons: list[str] = Field(default_factory=list)
    ranker_version: str | None = None
    is_valid: bool
    invalid_reason: str | None


class ReviewDecisionRead(BaseModel):
    id: UUID
    decision_kind: ReviewDecisionKind
    candidate_id: UUID | None
    final_text: str | None
    send_requested: bool
    created_at: str


class ReviewOutboxRead(BaseModel):
    id: UUID
    target_type: str
    target_id: str
    message_class: str
    status: str
    attempt_count: int
    error_code: str | None
    external_message_id: str | None
    created_at: str


class ReviewEventRead(BaseModel):
    id: UUID
    connection_identity: str
    event_type: str
    message_type: str
    session_id: str
    target_id: str
    message_id: str
    input_text: str
    status: str
    is_proactive: bool
    proactive_intent: str | None
    persona_id: str | None
    persona_version: str | None
    model_version: str | None
    generation_parameters: dict[str, Any]
    created_at: str
    candidates: list[ReviewCandidateRead] = Field(default_factory=list)
    decision: ReviewDecisionRead | None = None
    outbox: ReviewOutboxRead | None = None
    context_snapshot: dict[str, Any] | None = None


class ReviewDecisionWrite(BaseModel):
    decision_kind: ReviewDecisionKind
    candidate_order: int | None = Field(default=None, ge=1, le=4)
    final_text: str | None = Field(default=None, max_length=8000)
    send: bool = False


class ReviewReviewerWrite(BaseModel):
    connection_identity: str = Field(min_length=1, max_length=128)
    qq_user_id: str = Field(min_length=1, max_length=128)
    is_active: bool = True


class ReviewReviewerRead(BaseModel):
    connection_identity: str
    qq_user_id: str
    is_active: bool
    created_at: str


class ReviewCommandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connection_identity: str = Field(min_length=1, max_length=128)
    event: OneBotEvent


class ReviewCommandRead(BaseModel):
    action: Literal["unauthorized", "ignored", "list", "selected", "edited", "free_text", "not_send", "regenerated", "silence"]
    review_event_id: UUID | None = None
    status: str
    message: str | None = None


class ReviewOutboxClaimRequest(BaseModel):
    connection_identity: str = Field(min_length=1, max_length=128)
    limit: int = Field(default=1, ge=1, le=20)


class ReviewOutboxClaimItem(BaseModel):
    id: UUID
    target_type: str
    target_id: str
    message_class: str
    content: str
    attempt_count: int


class ReviewOutboxClaimRead(BaseModel):
    items: list[ReviewOutboxClaimItem]


class ReviewOutboxResultRequest(BaseModel):
    connection_identity: str = Field(min_length=1, max_length=128)
    outcome: Literal["sent", "failed", "unknown"]
    error_code: str | None = Field(default=None, max_length=64)
    message_id: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def validate_message_id(self) -> "ReviewOutboxResultRequest":
        if self.outcome == "sent" and not self.message_id:
            raise ValueError("sent_result_requires_message_id")
        if self.outcome == "failed" and self.message_id is not None:
            raise ValueError("failed_result_must_not_include_message_id")
        return self


class PreferenceSignalRead(BaseModel):
    key: str
    value: str
    topic_type: str
    confidence: float
    evidence_type: str
    reason: str


class PreferenceProfileRead(BaseModel):
    scope_type: PreferenceScopeName
    scope_key: str
    version: int
    state: dict[str, Any]
    history: list[dict[str, Any]] = Field(default_factory=list)
    expires_at: str | None = None
    created_at: str


class PreferenceFeedbackRead(BaseModel):
    review_feedback_id: UUID
    review_event_id: UUID
    decision_kind: ReviewDecisionKind
    topic_type: str
    analysis: dict[str, Any]
    created_at: str


class PreferenceRollbackRequest(BaseModel):
    target_version: int = Field(ge=1)


class PreferenceGlobalApprovalRequest(BaseModel):
    signal_key: str = Field(min_length=1, max_length=48)
    signal_value: str = Field(min_length=1, max_length=64)


class PreferenceConfigRead(BaseModel):
    ranking_enabled: bool
    prompt_adaptation_enabled: bool
    ranker_version: str


class PreferenceConfigWrite(BaseModel):
    ranking_enabled: bool
    prompt_adaptation_enabled: bool


class TrainingSampleRead(BaseModel):
    id: UUID
    review_feedback_id: UUID
    sample_type: TrainingSampleKind
    status: Literal["pending_review", "approved", "rejected", "frozen"]
    preview: str | None
    quality_flags: list[str]
    created_at: str
    reviewed_at: str | None
    frozen_dataset_id: UUID | None


class TrainingSampleDecisionWrite(BaseModel):
    approved: bool


class TrainingDatasetFreezeRequest(BaseModel):
    dataset_kind: TrainingSampleKind
    version: str = Field(min_length=1, max_length=128)


class TrainingDatasetRead(BaseModel):
    id: UUID
    dataset_kind: TrainingSampleKind
    version: str
    status: Literal["frozen", "exported"]
    sample_count: int
    sha256: str
    local_model_dataset_id: str | None
    created_at: str


class TrainingDatasetExportRead(TrainingDatasetRead):
    jsonl_content: str


class PreferenceEvaluationRunRead(BaseModel):
    id: UUID
    dataset_version: str
    seed: int
    metrics: dict[str, Any]
    cases: list[dict[str, Any]]
    created_at: str


class PreferenceEvaluationRunRequest(BaseModel):
    seed: int = Field(default=12, ge=0, le=2_147_483_647)
