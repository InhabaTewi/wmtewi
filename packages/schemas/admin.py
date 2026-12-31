from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AdminOverviewRead(BaseModel):
    readiness: dict[str, str]
    provider_mode: str
    worker_statuses: dict[str, int]
    session_count: int
    message_count: int
    knowledge_document_count: int
    memory_count: int
    persona_count: int
    user_count: int
    trace_count: int
    queue: dict[str, int]
    training_queue: dict[str, int]


class AdminWorkerRead(BaseModel):
    worker_id: str
    status: str
    effective_status: str
    enabled: bool = True
    capabilities: list[str]
    capability_statuses: dict[str, str]
    gpu_name: str | None
    gpu_count: int | None
    vram_total_mb: int | None
    vram_used_mb: int | None
    vram_free_mb: int | None
    gpu_utilization_percent: float | None
    gpu_temperature_c: float | None
    loaded_model: str | None
    current_task_id: str | None
    service_version: str | None
    last_error_category: str | None
    last_heartbeat_at: datetime | None
    last_seen_at: datetime | None


class AdminWorkerTelemetrySampleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    observed_at: datetime
    status: str
    gpu_utilization_percent: float | None
    gpu_temperature_c: float | None
    vram_used_mb: int | None
    vram_total_mb: int | None
    current_task_id: str | None
    capabilities: list[str] | None
    capability_statuses: dict[str, str] | None


class AdminWorkerTelemetryHistoryRead(BaseModel):
    collection_enabled: bool
    retention_days: int
    samples: list[AdminWorkerTelemetrySampleRead]


class AdminJournalSourceRead(BaseModel):
    unit: str
    state: Literal["ok", "stale", "error", "unknown"]
    last_success: datetime | None


class AdminJournalEventRead(BaseModel):
    id: int
    unit: str
    timestamp: datetime
    priority: int | None
    trace_id: str | None
    job_id: str | None
    worker_fingerprint: str | None


class AdminJournalIndexRead(BaseModel):
    configured: bool
    sources: list[AdminJournalSourceRead]
    events: list[AdminJournalEventRead]
    next_after: int | None
    has_more: bool


class AdminJobObservationRead(BaseModel):
    job_id: UUID
    kind: Literal["inference", "training"]
    status: str
    worker_id: str | None
    started_at: datetime | None
    completed_at: datetime | None
    failed_at: datetime | None
    error_category: str | None
    trace_id: UUID | None
    trace_recorded: bool | None
    log_coverage: Literal["unavailable"]
    updated_at: datetime


class AdminWorkerJobRead(BaseModel):
    job_id: UUID
    kind: Literal["inference", "training"]
    status: str
    association: Literal["claimed", "targeted"]
    updated_at: datetime
    trace_id: UUID | None


class AdminProviderRead(BaseModel):
    mode: str
    readiness: Literal["healthy", "degraded", "unavailable"]
    cloud_configured: bool
    local_worker_enabled: bool
    fallback_enabled: bool


ProviderDiagnosticCategory = Literal[
    "configuration", "authentication_401", "authorization_403", "rate_limit_429",
    "upstream_5xx", "timeout", "network", "unexpected_response", "unsupported",
]
OperationsAlertCategory = ProviderDiagnosticCategory | Literal["worker_offline"]


class AdminProviderDiagnosticRead(BaseModel):
    state: Literal["healthy", "degraded", "unavailable", "unknown"]
    category: ProviderDiagnosticCategory | None


class AdminKnowledgeRead(BaseModel):
    id: UUID
    source_uri: str
    version: int
    is_active: bool
    chunk_count: int
    preview: str
    created_at: datetime
    updated_at: datetime


class AdminMemoryRead(BaseModel):
    id: UUID
    type: str
    scope: str
    confirmed: bool
    preview: str
    created_at: datetime
    updated_at: datetime


class AdminPersonaRead(BaseModel):
    id: UUID
    persona_id: str
    display_name: str
    version: str
    is_active: bool
    prompt_sha256: str
    content_sha256: str
    created_at: datetime
    updated_at: datetime


class AdminPersonaComparisonRead(BaseModel):
    left_prompt: str
    right_prompt: str
    diff: str


class AdminPersonaReviewWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Literal["web", "qq"]
    expected_revision: int = Field(ge=0, strict=True)
    expected_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["approved", "rejected"]
    confirmation_phrase: str = Field(min_length=1, max_length=128)
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def note_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("review note must not be blank")
        return value


class AdminPersonaReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channel: Literal["web", "qq"]
    revision: int
    content_sha256: str
    decision: Literal["approved", "rejected"]
    note: str
    actor_user_id: UUID
    created_at: datetime


class AdminEvaluationRecordRead(BaseModel):
    id: UUID
    name: str
    model_version: str | None
    dataset_id: str
    eval_type: str
    eval_mode: str
    status: str
    score: float | None
    created_at: datetime
    protocol_mode: Literal["system_only", "profile_only", "dual"] | None = None
    persona_version: str | None = None
    persona_sha256: str | None = None
    source_kind: Literal["reported_real_not_reverified"] | None = None


class AdminEvaluationCaseRead(BaseModel):
    id: UUID
    case_index: int
    question: str
    actual_response: str | None
    passed: bool | None
    score: float | None
    evaluation_method: str | None
    reason: str | None
    manual_score: float | None
    manual_note: str | None
    job_id: UUID | None
    job_status: str | None
    trace_id: UUID | None
    provider: str | None
    actual_model: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    source_trace_id: UUID | None = None
    safety_ok: bool | None = None


class AdminEvaluationReviewWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    expected_revision: int = Field(ge=0, strict=True)
    score: float = Field(ge=0, le=5, strict=True)
    note: str = Field(min_length=1, max_length=2000)

    @field_validator("note")
    @classmethod
    def note_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("review note must not be blank")
        return value


class AdminEvaluationReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    revision: int
    score: float
    note: str
    actor_user_id: UUID
    created_at: datetime


class AdminOperationEventRead(BaseModel):
    id: UUID
    category: Literal["worker", "qq", "training", "model", "provider", "persona", "ops", "other"]
    result: Literal["accepted", "rejected", "success", "failed", "unavailable", "degraded", "unknown"]
    request_fingerprint: str | None
    provider_error: ProviderDiagnosticCategory | None = None
    created_at: datetime


class AdminTimelineEventRead(BaseModel):
    id: UUID
    source: Literal["audit", "alert", "trace"]
    category: str
    event: str
    severity: Literal["info", "warning", "error", "unknown"]
    trace_id: UUID | None = None
    created_at: datetime


class OperationsAlertRead(BaseModel):
    id: UUID
    alert_key: str
    state: Literal["active", "resolved"]
    category: OperationsAlertCategory
    worker_id: str | None = None
    occurrences: int
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by_user_id: UUID | None

    model_config = {"from_attributes": True}


class OperationsAlertEventRead(BaseModel):
    id: UUID
    alert_id: UUID
    event_type: Literal["triggered", "changed", "resolved", "acknowledged"]
    category: OperationsAlertCategory
    actor_user_id: UUID | None
    created_at: datetime

    model_config = {"from_attributes": True}


class AdminSessionRead(BaseModel):
    id: str
    channel: str
    owner_user_id: UUID | None
    owner_display_name: str | None
    title: str | None
    message_count: int
    last_message_preview: str | None
    updated_at: datetime


class AdminTraceRead(BaseModel):
    id: UUID
    provider: str | None
    final_provider: str | None
    runtime_mode: str | None
    fallback_attempted: bool
    timing: dict[str, int | float | None] = Field(default_factory=dict)
    created_at: datetime


class DialogueLabCapabilityRead(BaseModel):
    id: str
    title: str
    domain: str
    legacy_baseline: str
    new_enhancement: str
    status: str
    target_stage: str
    risk_level: str
    enabled: bool
    requires_admin: bool
    destructive: bool
    redaction_required: bool


class DialogueLabOverviewRead(BaseModel):
    readiness: dict[str, str]
    capability_count: int
    enabled_count: int
    planned_count: int
    persona_count: int
    memory_count: int
    knowledge_document_count: int
    trace_count: int
    session_count: int


class DialogueLabModelRuntimeRead(BaseModel):
    provider: AdminProviderRead
    worker_statuses: dict[str, int]
    queue: dict[str, int]
    provider_mode: str = "unknown"
    active_profile: str | None = None
    active_provider: str = "not_configured"
    fallback_policy: dict[str, object] = Field(default_factory=dict)
    worker_summary: str = "unknown"
    queue_summary: str = "unknown"
    embedding_provider: str = "not_configured"
    embedding_model: str = "not_configured"
    embedding_dimension: int = 1536
    cloud_provider_status: str = "not_configured"
    local_worker_status: str = "unknown"
    knowledge_pgvector_status: str = "unknown"
    last_health_state: str = "unknown"


class DialogueLabDebugContextRead(BaseModel):
    raw_request_available: bool
    prompt_preview_mode: str
    message: str


class DialogueLabQQChannelRead(BaseModel):
    inbound_enabled: bool
    outbound_enabled: bool
    supported_message_types: list[str]
    deduplication_enabled: bool
    runtime_control_available: bool


class MemoryWorkspaceSummaryRead(BaseModel):
    memory_atoms: int
    timeline_events: int
    relationship_edges: int
    raw_turns: int
    training_examples: int


class MemoryWorkspaceAtomRead(BaseModel):
    id: UUID
    semantic_type: str
    scope: str
    subject_id: str | None
    session_id: str | None
    source: str
    confirmed: bool
    preview: str
    created_at: datetime


class MemoryWorkspaceTimelineRead(BaseModel):
    id: UUID
    event_type: str
    scope: str
    preview: str
    occurred_at: datetime


class MemoryWorkspaceRelationshipRead(BaseModel):
    source_id: UUID
    target_id: UUID
    relation: str


class MemoryWorkspaceTurnRead(BaseModel):
    id: UUID
    session_id: str
    role: str
    preview: str
    created_at: datetime


class MemoryWorkspaceTrainingRead(BaseModel):
    id: UUID
    kind: str
    status: str
    preview: str
    created_at: datetime


class MemoryWorkspaceCapabilitiesRead(BaseModel):
    edit: bool = False
    delete: bool = False
    clear: bool = False
    export: bool = True


class MemoryWorkspacePaginationRead(BaseModel):
    page: int
    page_size: int
    totals: dict[str, int]


class MemoryWorkspaceRead(BaseModel):
    summary: MemoryWorkspaceSummaryRead
    filters: dict[str, str | int | None]
    atoms: list[MemoryWorkspaceAtomRead]
    timeline: list[MemoryWorkspaceTimelineRead]
    relationships: list[MemoryWorkspaceRelationshipRead]
    turns: list[MemoryWorkspaceTurnRead]
    training_examples: list[MemoryWorkspaceTrainingRead]
    pagination: MemoryWorkspacePaginationRead
    capabilities: MemoryWorkspaceCapabilitiesRead = Field(default_factory=MemoryWorkspaceCapabilitiesRead)