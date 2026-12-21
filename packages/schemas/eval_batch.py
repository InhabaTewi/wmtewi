from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from packages.schemas.worker import WorkerIdentifier


class EvalType(str, Enum):
    ROLE_CONSISTENCY = "role_consistency"
    DAILY_DIALOGUE = "daily_dialogue"
    GROUP_CHAT = "group_chat"
    MULTI_TURN_CONTEXT = "multi_turn_context"
    INSTRUCTION_FOLLOWING = "instruction_following"
    UNCERTAINTY_HANDLING = "uncertainty_handling"
    QQ_PRIVATE_CHAT = "qq_private_chat"
    QQ_GROUP_CHAT = "qq_group_chat"
    FIXED_QA = "fixed_qa"
    MEMORY_RECALL = "memory_recall"
    SAFETY_BOUNDARY = "safety_boundary"
    STRUCTURED_OUTPUT = "structured_output"


class EvalMode(str, Enum):
    RAW_MODEL = "raw_model"
    FULL_DIALOGUE = "full_dialogue"


class EvalBatchRead(BaseModel):
    batch_id: str
    eval_run_id: str
    eval_name: str
    target_worker_id: str
    model_id: str
    model_version_id: str
    dataset_id: str
    case_ids: list[str]
    eval_type: EvalType
    eval_mode: EvalMode
    execution_parameters: dict[str, Any]
    authorization_status: str
    status: str
    max_jobs: int
    created_at: datetime
    updated_at: datetime


class EvalBatchJobRead(BaseModel):
    job_id: UUID
    case_id: str
    status: str
    expires_at: datetime
    queue_ttl_seconds: int | None = None
    execution_timeout_seconds: int | None = None


class EvalBatchActivateRequest(BaseModel):
    worker_id: WorkerIdentifier


class EvalBatchActivationRead(BaseModel):
    batch_id: str
    eval_run_id: str
    status: str
    jobs: list[EvalBatchJobRead]
