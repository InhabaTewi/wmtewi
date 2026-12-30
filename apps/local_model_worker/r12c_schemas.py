from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from packages.schemas.worker import WorkerCapability, WorkerHeartbeatRequest, WorkerRegisterRequest


class R12CTelemetry(BaseModel):
    capability_statuses: dict[
        WorkerCapability,
        Literal["installed", "available", "running", "not_configured", "unauthorized", "faulted"],
    ] = Field(default_factory=dict)
    gpu_utilization_percent: float | None = Field(default=None, ge=0, le=100)
    gpu_temperature_c: float | None = Field(default=None, ge=0, le=150)
    current_task_id: str | None = Field(default=None, max_length=128)
    service_version: str | None = Field(default=None, max_length=64)
    last_error_category: Literal["gpu_unavailable", "health_check_failed"] | None = None


class R12CWorkerRegisterRequest(R12CTelemetry, WorkerRegisterRequest):
    pass


class R12CWorkerHeartbeatRequest(R12CTelemetry, WorkerHeartbeatRequest):
    pass


WorkerControlAction = Literal["start", "stop", "restart"]
WorkerControlTaskStatus = Literal["PENDING", "CLAIMED", "SUCCEEDED", "FAILED", "EXPIRED"]
WorkerErrorCategory = Literal[
    "unknown", "gpu_unavailable", "model_load_failed", "model_load_timeout", "out_of_memory",
    "service_start_failed", "service_stop_failed", "service_restart_failed", "worker_busy",
    "health_check_failed", "configuration_invalid", "network_unavailable",
]


class WorkerControlTaskDispatch(BaseModel):
    task_id: UUID
    worker_id: str
    action: WorkerControlAction
    capability: WorkerCapability
    idempotency_key: str
    expires_at: datetime


class WorkerControlTaskResultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: WorkerControlTaskStatus
    error_category: WorkerErrorCategory | None = None


class WorkerControlTaskRead(WorkerControlTaskDispatch):
    status: WorkerControlTaskStatus
    requested_by_user_id: UUID
    created_at: datetime
    claimed_at: datetime | None
    completed_at: datetime | None
    error_category: WorkerErrorCategory | None
