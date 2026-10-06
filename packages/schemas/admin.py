from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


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


class AdminWorkerRead(BaseModel):
    worker_id: str
    status: str
    effective_status: str
    capabilities: list[str]
    loaded_model: str | None
    last_heartbeat_at: datetime | None
    last_seen_at: datetime | None


class AdminProviderRead(BaseModel):
    mode: str
    readiness: Literal["healthy", "degraded", "unavailable"]
    cloud_configured: bool
    local_worker_enabled: bool
    fallback_enabled: bool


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
    created_at: datetime
    updated_at: datetime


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