from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class WorkerStatus(str, Enum):
    REGISTERING = "REGISTERING"
    ONLINE = "ONLINE"
    BUSY = "BUSY"
    TRAINING = "TRAINING"
    DEGRADED = "DEGRADED"
    OFFLINE = "OFFLINE"


def effective_worker_status(
    reported_status: WorkerStatus, heartbeat_at: datetime | None, now: datetime, timeout_seconds: int,
) -> WorkerStatus:
    if heartbeat_at is not None and heartbeat_at.tzinfo is None:
        heartbeat_at = heartbeat_at.replace(tzinfo=UTC)
    if heartbeat_at is None or heartbeat_at < now - timedelta(seconds=timeout_seconds):
        return WorkerStatus.OFFLINE
    return reported_status


class WorkerCapability(str, Enum):
    LLM_INFERENCE = "llm.inference"
    LLM_TRAINING = "llm.training"
    MODEL_TRAINING_QLORA = "model.training.qlora"
    ASR = "asr"
    TTS = "tts"
    VISION = "vision"


GPU_POOL_VERSION = "wmtewi.gpu-pool.v1"


class WorkerCapabilityStatus(str, Enum):
    LOADING = "loading"
    DRAINING = "draining"
    INFERENCING = "inferencing"
    INSTALLED = "installed"
    AVAILABLE = "available"
    RUNNING = "running"
    NOT_CONFIGURED = "not_configured"
    UNAUTHORIZED = "unauthorized"
    FAULTED = "faulted"


class WorkerControlAction(str, Enum):
    START = "start"
    STOP = "stop"
    RESTART = "restart"


class WorkerControlTaskStatus(str, Enum):
    PENDING = "PENDING"
    CLAIMED = "CLAIMED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"


class WorkerErrorCategory(str, Enum):
    UNKNOWN = "unknown"
    GPU_UNAVAILABLE = "gpu_unavailable"
    MODEL_LOAD_FAILED = "model_load_failed"
    MODEL_LOAD_TIMEOUT = "model_load_timeout"
    OUT_OF_MEMORY = "out_of_memory"
    SERVICE_START_FAILED = "service_start_failed"
    SERVICE_STOP_FAILED = "service_stop_failed"
    SERVICE_RESTART_FAILED = "service_restart_failed"
    WORKER_BUSY = "worker_busy"
    HEALTH_CHECK_FAILED = "health_check_failed"
    CONFIGURATION_INVALID = "configuration_invalid"
    NETWORK_UNAVAILABLE = "network_unavailable"


WorkerIdentifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
NonNegativeInteger = Annotated[int, Field(ge=0)]


class WorkerMetadata(BaseModel):
    status: WorkerStatus = WorkerStatus.ONLINE
    capabilities: list[WorkerCapability] = Field(default_factory=list)
    capability_statuses: dict[WorkerCapability, WorkerCapabilityStatus] = Field(default_factory=dict)
    gpu_name: str | None = Field(default=None, max_length=256)
    gpu_count: NonNegativeInteger | None = None
    vram_total_mb: NonNegativeInteger | None = None
    vram_used_mb: NonNegativeInteger | None = None
    vram_free_mb: NonNegativeInteger | None = None
    gpu_utilization_percent: float | None = Field(default=None, ge=0, le=100)
    gpu_temperature_c: float | None = Field(default=None, ge=0, le=150)
    loaded_model: str | None = Field(default=None, max_length=256)
    model_version: str | None = Field(default=None, max_length=256)
    model_alias: str | None = Field(default=None, max_length=128)
    current_task_id: str | None = Field(default=None, max_length=128)
    service_version: str | None = Field(default=None, max_length=64)
    last_error_category: WorkerErrorCategory | None = None

    @field_validator("capabilities")
    @classmethod
    def reject_duplicate_capabilities(cls, value: list[WorkerCapability]) -> list[WorkerCapability]:
        if len(value) != len(set(value)):
            raise ValueError("capabilities must not contain duplicates")
        return value

    @model_validator(mode="after")
    def reject_unregistered_capability_statuses(self) -> "WorkerMetadata":
        unavailable = {
            WorkerCapabilityStatus.NOT_CONFIGURED,
            WorkerCapabilityStatus.UNAUTHORIZED,
            WorkerCapabilityStatus.FAULTED,
        }
        if any(
            capability not in self.capabilities and status not in unavailable
            for capability, status in self.capability_statuses.items()
        ):
            raise ValueError("undeclared capabilities may only report unavailable statuses")
        return self


class WorkerRegisterRequest(WorkerMetadata):
    worker_id: WorkerIdentifier


class WorkerHeartbeatRequest(WorkerMetadata):
    pass


class WorkerInfo(WorkerMetadata):
    id: UUID
    worker_id: str
    enabled: bool = True
    effective_status: WorkerStatus
    last_heartbeat_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    updated_at: datetime


class WorkerControlTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: WorkerControlAction
    capability: WorkerCapability
    confirmation_phrase: str = Field(min_length=1, max_length=256)


class WorkerControlTaskResultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: WorkerControlTaskStatus
    error_category: WorkerErrorCategory | None = None

    @field_validator("status")
    @classmethod
    def require_terminal_result(cls, value: WorkerControlTaskStatus) -> WorkerControlTaskStatus:
        if value not in {WorkerControlTaskStatus.SUCCEEDED, WorkerControlTaskStatus.FAILED}:
            raise ValueError("control task result must be SUCCEEDED or FAILED")
        return value

    @model_validator(mode="after")
    def require_error_category_for_failure(self) -> "WorkerControlTaskResultRequest":
        if self.status == WorkerControlTaskStatus.FAILED and self.error_category is None:
            raise ValueError("error_category is required for a failed task")
        if self.status == WorkerControlTaskStatus.SUCCEEDED and self.error_category is not None:
            raise ValueError("error_category is only valid for a failed task")
        return self


class WorkerControlTaskRead(BaseModel):
    task_id: UUID
    worker_id: str
    action: WorkerControlAction
    capability: WorkerCapability
    status: WorkerControlTaskStatus
    idempotency_key: str
    requested_by_user_id: UUID
    created_at: datetime
    expires_at: datetime
    claimed_at: datetime | None
    completed_at: datetime | None
    error_category: WorkerErrorCategory | None


class WorkerControlTaskDispatch(BaseModel):
    task_id: UUID
    worker_id: str
    action: WorkerControlAction
    capability: WorkerCapability
    idempotency_key: str
    expires_at: datetime


class WorkerRegisterResponse(BaseModel):
    worker: WorkerInfo
    heartbeat_interval_seconds: int
    server_time: datetime
    worker_token: str | None = None


class WorkerHeartbeatResponse(WorkerRegisterResponse):
    pass