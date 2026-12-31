from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field
from packages.schemas.training_dataset import DatasetVersion, TrainingDatasetMetadata
from packages.schemas.training_parameters import LoraDropout
from packages.schemas.training_model import TrainingModelMetadata

DatasetType = Literal["chat_sft", "style_chat", "fixed_qa", "memory_recall", "eval_cases", "preference_pair", "raw_archive"]
TrainingMethod = Literal["lora", "qlora", "full_finetune"]
TrainingStatus = Literal["draft", "approved", "queued", "claimed", "dispatched", "running", "succeeded", "failed", "cancelled", "expired"]
EvalType = Literal[
    "role_consistency",
    "daily_dialogue",
    "group_chat",
    "multi_turn_context",
    "instruction_following",
    "uncertainty_handling",
    "qq_private_chat",
    "qq_group_chat",
    "fixed_qa",
    "memory_recall",
    "safety_boundary",
    "structured_output",
]


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    dataset_type: DatasetType
    source: str = Field(default="manual", max_length=128)
    character_key: str = Field(default="inaba_miyume", max_length=128)
    jsonl_content: str = Field(min_length=1, max_length=2_000_000)
    target_worker: str | None = Field(default=None, max_length=256)
    dataset_version: DatasetVersion | None = None
    validation_jsonl_content: str | None = Field(default=None, strict=True, max_length=2_000_000)
    snapshot_files: dict[str, Annotated[str, Field(strict=True)]] = Field(default_factory=dict)


class DatasetValidateRequest(BaseModel):
    dataset_type: DatasetType
    jsonl_content: str = Field(min_length=1, max_length=2_000_000)


class DatasetValidationRead(BaseModel):
    valid: bool
    sample_count: int
    estimated_tokens: int
    warnings: list[str] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    skipped_count: int = 0


class DatasetRead(BaseModel):
    dataset_id: str
    name: str
    dataset_type: DatasetType
    source: str
    character_key: str
    sample_count: int
    checksum: str
    status: str
    validation: DatasetValidationRead
    export_path: str | None = None
    target_worker: str | None = None
    created_at: datetime
    training_metadata: TrainingDatasetMetadata | None = None


class DatasetDetailRead(DatasetRead):
    preview: list[dict[str, Any]] = Field(default_factory=list)


class TrainingJobCreate(BaseModel):
    job_name: str = Field(min_length=1, max_length=256)
    base_model: str = Field(min_length=1, max_length=512)
    dataset_id: str
    method: TrainingMethod = "qlora"
    output_model_name: str = Field(min_length=1, max_length=256)
    hyperparams: dict[str, Any] = Field(default_factory=dict)
    worker_id: str | None = Field(default=None, max_length=256)


class TrainingJobRead(BaseModel):
    job_id: UUID
    job_name: str
    base_model: str
    dataset_id: str
    method: TrainingMethod
    output_model_name: str
    hyperparams: dict[str, Any]
    status: TrainingStatus
    worker_id: str | None = None
    progress: int
    current_step: int
    total_steps: int
    logs_summary: str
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
    # --- T09-25D orchestration (mock vs real, worker binding, lease) --------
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
    # --- T09-25D-R1 CANARY execution authorization -------------------------
    canary_authorized: bool = False
    canary_revoked: bool = False
    canary_consumed: bool = False
    canary_window_start: datetime | None = None
    canary_window_end: datetime | None = None
    created_at: datetime
    updated_at: datetime
    training_stage: str | None = None
    execution_result: dict[str, Any] | None = None
    config_sha256: str | None = None
    execution_config: dict[str, Any] | None = None


class EvalRunCreate(BaseModel):
    eval_name: str = Field(min_length=1, max_length=256)
    model_version_id: str
    dataset_id: str
    eval_type: EvalType


class EvalCaseResultRead(BaseModel):
    input: str
    expected: str | None = None
    rubric: list[str] = Field(default_factory=list)
    actual: str
    passed: bool
    reason: str


class EvalRunRead(BaseModel):
    eval_id: UUID
    eval_name: str
    model_version_id: str
    dataset_id: str
    eval_type: EvalType
    status: TrainingStatus
    score: float | None = None
    pass_count: int = 0
    fail_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    case_results: list[EvalCaseResultRead] = Field(default_factory=list)
    report_path: str | None = None
    created_at: datetime
    updated_at: datetime


class ModelVersionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=256)
    base_model: str = Field(min_length=1, max_length=512)
    version: str = Field(min_length=1, max_length=256)
    adapter_path: str | None = None
    merged_model_path: str | None = None
    gguf_path: str | None = None
    quantization: str | None = None
    source_training_job: str | None = None
    notes: str = ""


class ModelVersionRead(BaseModel):
    model_version_id: UUID
    name: str
    base_model: str
    version: str
    status: str
    candidate: bool
    eval_score: float | None = None
    artifact_path: str | None = None
    quantization: str | None = None
    source_training_job: str | None = None
    notes: str = ""
    created_at: datetime


class WorkerRead(BaseModel):
    worker_id: UUID
    hostname: str
    status: str
    enabled: bool
    last_heartbeat: datetime | None = None
    gpu: str | None = None
    vram_gb: float | None = None
    current_job: str | None = None
    queue_length: int = 0
    version: str | None = None
    branch: str | None = None
    commit: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    loaded_model: str | None = None
    capability_statuses: dict[str, str] = Field(default_factory=dict)
    last_error: str | None = None


class WorkerToggle(BaseModel):
    confirm: bool = True


class PlaygroundChatCreate(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)
    model_a_id: str | None = None
    model_b_id: str | None = None


class PlaygroundReply(BaseModel):
    model_version_id: str
    content: str
    latency_ms: int
    provider: str
    fallback: bool


class PlaygroundChatRead(BaseModel):
    replies: list[PlaygroundReply]


class LocalModelOverviewRead(BaseModel):
    worker_count: int
    online_workers: int
    local_inference_status: str
    fallback_enabled: bool
    candidate_model: ModelVersionRead | None = None
    recent_training_jobs: list[TrainingJobRead] = Field(default_factory=list)
    recent_eval_runs: list[EvalRunRead] = Field(default_factory=list)
    recent_datasets: list[DatasetRead] = Field(default_factory=list)
