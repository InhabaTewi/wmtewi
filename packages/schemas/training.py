"""Pydantic schemas for the T09-25D Training Worker protocol.

These mirror the deployed cloud OpenAPI contract at ``https://wmtewi.space/tewi``
(fresh ``openapi.json``, extracted during T09-25D-2). They are intentionally a
faithful copy of the deployed schemas — NOT guessed — so the worker and the cloud
never drift on field names, types, requiredness, or enum values.

Worker-facing endpoints covered:
    GET  /api/training/jobs
    POST /api/training/jobs/claim
    POST /api/training/jobs/{job_id}/start
    POST /api/training/jobs/{job_id}/progress
    POST /api/training/jobs/{job_id}/complete
    POST /api/training/jobs/{job_id}/fail
    POST /api/training/jobs/{job_id}/adapter
"""

from datetime import datetime
from enum import Enum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from packages.schemas.training_execution import ResourceLimits, ResourceRequirements

from packages.schemas.worker import WorkerIdentifier
from packages.schemas.training_steps import MAX_TRAINING_STEPS
from packages.schemas.training_dataset import DatasetIdentifier, DatasetSha256, DatasetVersion, TrainingDatasetMetadata
from packages.schemas.training_metrics import MetricValue, ResultReference, TrainingExecutionEvidence, TrainingStage
from packages.schemas.training_parameters import LoraDropout
from packages.schemas.training_batch import BATCH_ALIASES, normalize_batch_parameters
from packages.schemas.training_model import TrainingModelMetadata
from packages.schemas.training_adapter import AdapterManifest

# SHA256 of a lowercase hex digest, matching the cloud's ``^[0-9a-f]{64}$`` pattern.
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class TrainingJobStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    QUEUED = "queued"
    CLAIMED = "claimed"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class TrainingMethod(str, Enum):
    LORA = "lora"
    QLORA = "qlora"
    FULL_FINETUNE = "full_finetune"


class TrainingJobRead(BaseModel):
    job_id: UUID
    job_name: str
    base_model: str
    dataset_id: str
    method: TrainingMethod
    output_model_name: str
    hyperparams: dict[str, Any] = Field(default_factory=dict)
    status: TrainingJobStatus
    worker_id: str | None = None
    progress: int = Field(default=0, ge=0, le=100)
    current_step: int = Field(default=0, ge=0)
    total_steps: int | None = None
    logs_summary: str = ""
    artifact_path: str | None = None
    checkpoint_path: str | None = None
    base_model_revision: str | None = None
    model_metadata: TrainingModelMetadata | None = None
    dataset_version: str | None = None
    dataset_sha256: str | None = None
    lora_rank: int | None = None
    lora_alpha: int | None = None
    lora_dropout: LoraDropout | None = None
    learning_rate: float | None = None
    max_seq_length: int | None = None
    batch_size: int | None = None
    micro_batch_size: int | None = None
    gradient_accumulation: int | None = None
    effective_batch_size: int | None = None
    max_steps: int | None = None
    epochs: float | None = None
    checkpoint_policy: str | None = None
    artifact_policy: str | None = None
    target_modules: list[str] | None = None
    seed: int | None = None
    quantization: str | None = None
    compute_dtype: str | None = None
    training_mode: str = "mock"
    target_worker_id: str | None = None
    claimed_by_worker_id: str | None = None
    error_category: str | None = None
    queued_at: datetime | None = None
    claimed_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    failed_at: datetime | None = None
    lease_expires_at: datetime | None = None
    cancel_requested: bool = False
    created_at: datetime
    updated_at: datetime
    training_stage: str | None = None
    execution_result: dict[str, Any] | None = None
    config_sha256: str | None = None
    execution_config: dict[str, Any] | None = None


class TrainingJobClaim(BaseModel):
    job_id: UUID
    worker_id: str
    claim_token: str
    lease_expires_at: datetime
    dataset_id: str
    dataset_version: str | None = None
    dataset_sha256: str | None = None
    base_model_id: str
    base_model_revision: str | None = None
    model_metadata: TrainingModelMetadata | None = None
    training_method: str
    output_model_name: str
    config: dict[str, Any] = Field(default_factory=dict)
    heartbeat_interval_seconds: int
    training_mode: Literal["real", "canary"] = "real"
    max_steps_limit: int | None = Field(default=None, strict=True, ge=1, le=MAX_TRAINING_STEPS)
    dataset_metadata: TrainingDatasetMetadata | None = None
    dataset_snapshot_id: UUID | None = None
    execution_config: dict | None = None
    config_sha256: Sha256Hex | None = None
    resource_limits: ResourceLimits | None = None


class TrainingStartRequest(BaseModel):
    worker_id: WorkerIdentifier
    claim_token: str
    base_model_id: str = Field(max_length=512)
    base_model_revision: str | None = Field(default=None, max_length=256)
    load_verification_ok: bool
    loaded_config: dict[str, Any] = Field(default_factory=dict)
    dataset_verification: TrainingDatasetMetadata | None = None
    model_verification: TrainingModelMetadata | None = None
    config_sha256: Sha256Hex | None = None
    effective_limits: ResourceLimits | None = None
    resource_observation: dict[str, Any] = Field(default_factory=dict)


class TrainingProgressRequest(BaseModel):
    worker_id: WorkerIdentifier
    claim_token: str
    current_step: int | None = Field(default=None, strict=True, ge=0)
    total_steps: int | None = Field(default=None, strict=True, ge=1)
    training_loss: MetricValue | None = None
    validation_loss: MetricValue | None = None
    learning_rate: MetricValue | None = None
    gradient_norm: MetricValue | None = None
    elapsed_seconds: MetricValue | None = None
    estimated_remaining_seconds: MetricValue | None = None
    gpu_peak_memory_mb: MetricValue | None = None
    checkpoint_count: int = Field(default=0, ge=0)
    current_status: str | None = Field(default=None, max_length=32)
    error_category: str | None = Field(default=None, max_length=64)
    dataset_verification: TrainingDatasetMetadata | None = None
    model_verification: TrainingModelMetadata | None = None
    training_stage: TrainingStage | None = None
    config_sha256: Sha256Hex | None = None


class TrainingCompleteRequest(BaseModel):
    worker_id: WorkerIdentifier
    claim_token: str
    current_step: int = Field(strict=True, ge=0)
    total_steps: int | None = Field(default=None, strict=True, ge=1)
    training_loss: MetricValue | None = None
    validation_loss: MetricValue | None = None
    final_metrics: dict[str, Any] = Field(default_factory=dict)
    adapter_sha256: Sha256Hex | None = None
    adapter_size_bytes: int | None = Field(default=None, ge=0)
    adapter_type: str = Field(default="lora", max_length=32)
    report_path: str | None = Field(default=None, max_length=1024)
    execution_result: TrainingExecutionEvidence | None = None


class TrainingFailRequest(BaseModel):
    worker_id: WorkerIdentifier
    claim_token: str
    error_category: str = Field(min_length=1, max_length=64)
    error_message: str = Field(min_length=1, max_length=2048)
    exit_code: int | None = Field(default=None, strict=True)
    completed_steps: int | None = Field(default=None, strict=True, ge=0, le=MAX_TRAINING_STEPS)
    stdout_ref: ResultReference | None = None
    stderr_ref: ResultReference | None = None
    config_sha256: Sha256Hex | None = None


class AdapterRegisterRequest(BaseModel):
    worker_id: WorkerIdentifier
    claim_token: str
    adapter_sha256: Sha256Hex
    adapter_size_bytes: int = Field(ge=1)
    adapter_type: str = Field(default="lora", max_length=32)
    storage_location: str = Field(max_length=1024)
    base_model_id: str = Field(max_length=512)
    base_model_revision: str | None = Field(default=None, max_length=256)
    dataset_version: str | None = Field(default=None, max_length=128)
    verification_status: str = Field(default="pending", max_length=32)
    adapter_manifest: AdapterManifest | None = None
    execution_result: TrainingExecutionEvidence | None = None


class AdapterArtifactRead(BaseModel):
    artifact_id: str
    training_job_id: UUID
    model_version_id: UUID | None = None
    base_model_id: str
    base_model_revision: str | None = None
    adapter_type: str
    size_bytes: int
    sha256: str
    dataset_version: str | None = None
    training_config: dict[str, Any] = Field(default_factory=dict)
    training_metrics: dict[str, Any] = Field(default_factory=dict)
    storage_location: str | None = None
    verification_status: str
    adapter_manifest: AdapterManifest | None = None
    created_at: datetime
    updated_at: datetime


class TrainingMetricRead(BaseModel):
    metric_id: UUID
    training_job_id: UUID
    source_worker_id: str
    current_step: int = Field(ge=0)
    total_steps: int | None = None
    training_loss: float | None = None
    validation_loss: float | None = None
    learning_rate: float | None = None
    gradient_norm: float | None = None
    elapsed_seconds: float | None = None
    estimated_remaining_seconds: float | None = None
    gpu_peak_memory_mb: float | None = None
    checkpoint_count: int = Field(default=0, ge=0)
    current_status: str | None = None
    error_category: str | None = None
    recorded_at: datetime


class RealTrainingJobCreate(BaseModel):
    """Admin creation of a real QLoRA training job (starts in ``draft``)."""
    model_config = ConfigDict(extra="forbid")

    job_name: str = Field(min_length=1, max_length=256)
    base_model_id: str = Field(min_length=1, max_length=512)
    base_model_revision: str | None = Field(default=None, max_length=256)
    model_metadata: TrainingModelMetadata | None = None
    dataset_id: DatasetIdentifier
    dataset_version: DatasetVersion | None = None
    dataset_sha256: DatasetSha256 | None = None
    training_method: str = "qlora"
    # ``real`` = production QLoRA dispatch; ``canary`` = one-shot smoke plan that
    # stays in DRAFT, is never approvable/queuable, and is never claimable.
    training_mode: Literal["real", "canary"] = "real"
    output_model_name: str = Field(min_length=1, max_length=256)
    target_worker_id: WorkerIdentifier | None = None
    # QLoRA parameters (server-validated; not hardcoded to a single config).
    lora_rank: int = Field(strict=True, ge=1, le=256)
    lora_alpha: int = Field(strict=True, ge=1, le=512)
    # Incomplete historical drafts remain readable; admission requires an explicit value.
    lora_dropout: LoraDropout | None = None
    target_modules: list[str] = Field(min_length=1)
    learning_rate: MetricValue = Field(gt=0, le=1e-1)
    max_seq_length: int = Field(strict=True, ge=64, le=32768)
    micro_batch_size: int = Field(strict=True, ge=1, le=256)
    gradient_accumulation: int = Field(strict=True, ge=1, le=64)
    effective_batch_size: int | None = Field(default=None, strict=True, ge=1)
    max_steps: int | None = Field(default=None, strict=True, ge=1, le=MAX_TRAINING_STEPS)
    execution_schema_version: Literal["wmtewi-training-execution-v1", "wmtewi-training-execution-v2"] = "wmtewi-training-execution-v1"
    num_train_epochs: float | None = Field(default=None, strict=True, gt=0, allow_inf_nan=False)
    max_steps_cap: int | None = Field(default=None, strict=True, ge=1, le=MAX_TRAINING_STEPS)
    seed: int = Field(strict=True, ge=0)
    quantization: str = Field(min_length=1, max_length=64)
    compute_dtype: str = Field(min_length=1, max_length=64)
    checkpoint_policy: str = Field(min_length=1, max_length=128)
    artifact_policy: str = Field(min_length=1, max_length=128)
    execution_timeout_seconds: int = Field(default=86400, strict=True, ge=60, le=1209600)
    queue_ttl_seconds: int = Field(default=86400, strict=True, ge=1, le=604800)
    resource_requirements: ResourceRequirements = Field(default_factory=ResourceRequirements)

    @model_validator(mode="before")
    @classmethod
    def normalize_batch_aliases(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        resolved = normalize_batch_parameters(value, required=False)
        names = {name for aliases in BATCH_ALIASES.values() for name in aliases}
        return {key: item for key, item in value.items() if key not in names} | resolved

    @model_validator(mode="after")
    def match_supplied_model_identity(self) -> "RealTrainingJobCreate":
        if self.execution_schema_version == "wmtewi-training-execution-v2":
            if self.training_mode != "real" or self.max_steps is not None or self.num_train_epochs is None or self.max_steps_cap is None:
                raise ValueError("v2 real training requires explicit epochs and cap, without max_steps")
        elif self.max_steps is None or self.num_train_epochs is not None or self.max_steps_cap is not None:
            raise ValueError("v1 training requires max_steps and does not accept v2 parameters")
        if self.model_metadata is not None and (
            self.model_metadata.model_id != self.base_model_id
            or (self.base_model_revision is not None and self.model_metadata.revision != self.base_model_revision)
        ):
            raise ValueError("MODEL_IDENTITY_MISMATCH: supplied model ID/revision contradicts manifest")
        return self


class CanaryAuthorizeRequest(BaseModel):
    """Admin grant of a single-execution CANARY authorization.

    The authorization is bound to the job (by its id) and target worker; the
    optional window bounds when the CANARY may be claimed. ``max_steps`` is not
    accepted here — the CANARY step budget is enforced server-side from
    ``training_canary_max_steps`` so a client can never widen its own budget.
    """

    window_start: datetime | None = Field(default=None)
    window_end: datetime | None = Field(default=None)
