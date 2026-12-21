"""T09-25D real QLoRA training orchestration service.

This service owns the *cloud-side* lifecycle of a real QLoRA training job. The
cloud never runs GPU training: it validates, approves, queues, dispatches (via an
authenticated atomic claim), collects progress/metrics, and registers adapter
artifacts. The Windows worker performs the actual GPU work and reports back over
outbound HTTPS only.

Hard guarantees encoded here:

* ``training_mode`` is always ``"real"`` for these jobs, so simulated progress
  (the existing mock flow) can never be mistaken for real training.
* ``llm.inference`` capability does NOT imply training capability. A worker must
  declare ``model.training.qlora`` before it can claim a training job.
* Claims are atomic and identity-bound (``with_for_update(skip_locked=True)`` on
  Postgres), using a separate, long lease from inference jobs.
* A worker's ``worker_id``/``claim_token`` are validated against the persisted
  claim; the client is never trusted to self-assert success.
* Adapter artifacts are registered by SHA-256 + size with ``verification_status``
  forced to ``pending`` — never auto-verified, never auto-promoted to production.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.local_model.training_state import (
    APPROVED,
    CANCELLED,
    CLAIMED,
    DRAFT,
    EXPIRED,
    FAILED,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    TrainingStateError,
    TrainingStateMachine,
)
from packages.persistence.config import settings
from packages.persistence.models import (
    AdapterArtifact,
    AdminOperationAuditEvent,
    TrainingJob,
    TrainingMetric,
    WorkerNode,
    DatasetSnapshot,
    ModelVersion,
)
from packages.local_model.dataset_contract import (
    DatasetContractError, claim_dataset_metadata, match_metadata, metadata_from_manifest, parse_dataset_metadata, require_dataset_id,
)
from packages.schemas.training_dataset import TrainingDatasetMetadata
from packages.schemas.training_metrics import TRAINING_STAGE_ORDER, TrainingExecutionEvidence, validate_final_metrics
from packages.schemas.training_parameters import TrainingParameterError, require_lora_dropout
from packages.schemas.training_batch import normalize_batch_parameters
from packages.local_model.model_contract import ModelContractError, claim_model_metadata
from packages.schemas.training_model import TrainingModelMetadata
from packages.schemas.training_adapter import AdapterManifest, claim_attempt_ref
from packages.schemas.training_execution import (
    ExecutionReceipt, ResourceLimits, ResourceRequirements, config_digest, execution_document, validate_execution_parameters,
)
from packages.schemas.training_v2 import (
    CONFIG_VERSION_V2, execution_document_v2, requested_steps_v2, validate_v2_execution_parameters,
)
from pydantic import ValidationError

from packages.schemas.local_model import TrainingJobRead
from packages.schemas.training_steps import (
    FIXED_TRAINER_MAX_STEPS,
    MAX_TRAINING_STEPS,
    TrainingStepError,
    effective_step_limit,
    requested_steps,
)
from packages.schemas.training import (
    AdapterArtifactRead,
    AdapterRegisterRequest,
    CanaryAuthorizeRequest,
    RealTrainingJobCreate,
    TrainingCompleteRequest,
    TrainingFailRequest,
    TrainingJobClaim,
    TrainingMetricRead,
    TrainingProgressRequest,
    TrainingStartRequest,
)

logger = logging.getLogger(__name__)


class TrainingNotFoundError(LookupError):
    pass


class TrainingValidationError(ValueError):
    pass


class TrainingLeaseError(ValueError):
    pass


_QLORA_CONFIG_KEYS = (
    "lora_rank",
    "lora_alpha",
    "lora_dropout",
    "target_modules",
    "learning_rate",
    "max_seq_length",
    "micro_batch_size",
    "gradient_accumulation",
    "effective_batch_size",
    "max_steps",
    "seed",
    "quantization",
    "compute_dtype",
    "checkpoint_policy",
    "artifact_policy",
)
_V2_CONFIG_KEYS = ("num_train_epochs", "max_steps_cap")


def _is_v2(payload: dict[str, Any]) -> bool:
    return payload.get("execution_schema_version") == CONFIG_VERSION_V2


def _execution_document(job: TrainingJob) -> dict:
    build = execution_document_v2 if _is_v2(job.payload) else execution_document
    return build(job.id, job.payload, job.training_mode, job.target_worker_id)


def _training_config(payload: dict[str, Any], *, include_inputs: bool = False) -> dict[str, Any]:
    try:
        batch = normalize_batch_parameters(payload)
    except (TrainingParameterError, ValidationError) as error:
        raise TrainingValidationError(f"TRAINING_PARAMETER_CONTRACT_INVALID: {error}") from error
    inputs = {key: payload[key] for key in (
        "base_model_id", "base_model_revision", "model_metadata",
        "dataset_id", "dataset_version", "dataset_sha256", "dataset_metadata", "dataset_snapshot_id",
        "execution_config", "config_sha256", "resource_limits",
    ) if key in payload} if include_inputs else {}
    keys = (*_QLORA_CONFIG_KEYS, *_V2_CONFIG_KEYS) if _is_v2(payload) else _QLORA_CONFIG_KEYS
    return {key: payload[key] for key in keys if key in payload and not (
        key == "effective_batch_size" and payload[key] is None
    )} | batch | inputs


def _ensure_aware(value: datetime) -> datetime:
    """Normalize a datetime to aware-UTC (SQLite returns naive datetimes)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def serialize_training_job(item: TrainingJob) -> TrainingJobRead:
    payload = item.payload or {}
    return TrainingJobRead(
        job_id=item.id,
        job_name=payload.get("job_name", ""),
        base_model=payload.get("base_model", payload.get("base_model_id", "")),
        dataset_id=payload.get("dataset_id", ""),
        method=payload.get("method", payload.get("training_method", "qlora")),
        output_model_name=payload.get("output_model_name", ""),
        hyperparams=payload.get("hyperparams", {}),
        status=item.status,
        worker_id=payload.get("worker_id") or item.target_worker_id,
        progress=payload.get("progress", 0),
        current_step=payload.get("current_step", 0),
        total_steps=payload.get("total_steps", 0),
        logs_summary=payload.get("logs_summary", ""),
        artifact_path=payload.get("artifact_path"),
        checkpoint_path=payload.get("checkpoint_path"),
        base_model_revision=payload.get("base_model_revision"),
        model_metadata=payload.get("model_metadata"),
        dataset_version=payload.get("dataset_version"),
        dataset_sha256=payload.get("dataset_sha256"),
        lora_rank=payload.get("lora_rank"),
        lora_alpha=payload.get("lora_alpha"),
        lora_dropout=payload.get("lora_dropout"),
        learning_rate=payload.get("learning_rate"),
        max_seq_length=payload.get("max_seq_length"),
        batch_size=payload.get("micro_batch_size", payload.get("per_device_train_batch_size", payload.get("batch_size"))),
        micro_batch_size=payload.get("micro_batch_size", payload.get("per_device_train_batch_size", payload.get("batch_size"))),
        gradient_accumulation=payload.get("gradient_accumulation", payload.get("gradient_accumulation_steps")),
        effective_batch_size=payload.get("effective_batch_size"),
        max_steps=payload.get("max_steps"),
        epochs=payload.get("epochs"),
        checkpoint_policy=payload.get("checkpoint_policy"),
        artifact_policy=payload.get("artifact_policy"),
        target_modules=payload.get("target_modules"),
        seed=payload.get("seed"),
        quantization=payload.get("quantization"),
        compute_dtype=payload.get("compute_dtype"),
        training_mode=item.training_mode or "mock",
        target_worker_id=item.target_worker_id,
        claimed_by_worker_id=item.claimed_by_worker_id,
        error_category=item.error_category,
        queued_at=item.queued_at,
        claimed_at=item.claimed_at,
        started_at=item.started_at,
        completed_at=item.completed_at,
        failed_at=item.failed_at,
        lease_expires_at=item.lease_expires_at,
        cancel_requested=item.cancel_requested_at is not None,
        canary_authorized=item.canary_execution_authorized_at is not None,
        canary_revoked=item.canary_execution_revoked_at is not None,
        canary_consumed=item.canary_execution_consumed_at is not None,
        canary_window_start=item.canary_window_start,
        canary_window_end=item.canary_window_end,
        created_at=item.created_at,
        updated_at=item.updated_at,
        training_stage=payload.get("training_stage"),
        execution_result=payload.get("execution_result"),
        config_sha256=payload.get("config_sha256"), execution_config=payload.get("execution_config"),
    )


class TrainingOrchestrationService:
    def __init__(
        self,
        session: Session,
        *,
        lease_seconds: int | None = None,
        ttl_seconds: int | None = None,
        execution_timeout_seconds: int | None = None,
        max_artifact_bytes: int | None = None,
        artifact_dir: Path | None = None,
        required_capability: str | None = None,
        canary_enabled: bool | None = None,
        canary_max_steps: int | None = None,
        heartbeat_timeout_seconds: int | None = None,
    ) -> None:
        self.session = session
        self.state = TrainingStateMachine()
        self.lease_seconds = settings.training_job_lease_seconds if lease_seconds is None else lease_seconds
        self.ttl_seconds = settings.training_job_ttl_seconds if ttl_seconds is None else ttl_seconds
        self.execution_timeout_seconds = (
            settings.training_execution_timeout_seconds if execution_timeout_seconds is None else execution_timeout_seconds
        )
        self.max_artifact_bytes = settings.training_max_artifact_bytes if max_artifact_bytes is None else max_artifact_bytes
        ResourceLimits(runtime_seconds=self.execution_timeout_seconds, adapter_max_size_bytes=self.max_artifact_bytes)
        if type(self.lease_seconds) is not int or self.lease_seconds < 1 or type(self.ttl_seconds) is not int or self.ttl_seconds < 1:
            raise TrainingValidationError("RESOURCE_LIMIT_INVALID: lease/queue TTL must be positive integers")
        self.artifact_dir = artifact_dir or settings.training_artifact_dir
        self.required_capability = required_capability or settings.training_required_capability
        self.canary_enabled = (
            settings.training_canary_execution_enabled if canary_enabled is None else canary_enabled
        )
        self.canary_max_steps = (
            settings.training_canary_max_steps if canary_max_steps is None else canary_max_steps
        )
        self.heartbeat_timeout_seconds = (
            heartbeat_timeout_seconds or settings.worker_heartbeat_timeout_seconds
        )

    # ------------------------------------------------------------------ admin
    def create_real_training_job(self, request: RealTrainingJobCreate, actor: Any) -> TrainingJobRead:
        payload = {
            "job_name": request.job_name,
            "base_model": request.base_model_id,
            "base_model_id": request.base_model_id,
            "base_model_revision": request.base_model_revision,
            **({"model_metadata": request.model_metadata.model_dump()} if request.model_metadata is not None else {}),
            "dataset_id": request.dataset_id,
            "dataset_version": request.dataset_version,
            "dataset_sha256": request.dataset_sha256,
            "method": request.training_method,
            "training_method": request.training_method,
            "output_model_name": request.output_model_name,
            "hyperparams": {},
            "target_worker_id": request.target_worker_id,
            "progress": 0,
            "current_step": 0,
            "total_steps": request.max_steps or 0,
            "logs_summary": "草稿已创建，等待管理员审批",
            "artifact_path": None,
            "checkpoint_path": None,
            "job_type": "training",
            **{
                key: getattr(request, key) for key in _QLORA_CONFIG_KEYS
                if key != "max_steps" or request.max_steps is not None
                if key not in {"lora_dropout", "effective_batch_size"} or key in request.model_fields_set
            },
            "execution_timeout_seconds": request.execution_timeout_seconds,
            "queue_ttl_seconds": request.queue_ttl_seconds,
            "resource_requirements": request.resource_requirements.model_dump(exclude_none=True),
        }
        if request.execution_schema_version == CONFIG_VERSION_V2:
            payload.update(
                execution_schema_version=CONFIG_VERSION_V2,
                num_train_epochs=request.num_train_epochs,
                max_steps_cap=request.max_steps_cap,
                effective_batch_size=request.micro_batch_size * request.gradient_accumulation,
            )
        job = TrainingJob(
            status=DRAFT,
            payload=payload,
            training_mode=request.training_mode,
            target_worker_id=request.target_worker_id,
        )
        self.session.add(job)
        self._audit(actor, "training.real.create", str(job.id))
        self.session.flush()
        return serialize_training_job(job)

    def authorize_canary_execution(self, job_id: UUID, request: CanaryAuthorizeRequest, actor: Any) -> TrainingJobRead:
        """Grant a single-execution CANARY authorization bound to this job.

        Default-forbidden: the global CANARY switch must be enabled, the job must
        be a CANARY still in DRAFT, and the step budget must fit the server
        ceiling. The authorization is revocable (``revoke_canary_execution``) and
        consumed exactly once (set at claim time).
        """
        job = self._get_job(job_id)
        if job.training_mode != "canary":
            raise TrainingValidationError("仅 CANARY 任务可授权执行")
        if not self.canary_enabled:
            raise TrainingValidationError("CANARY 执行开关未启用")
        if job.status != DRAFT:
            raise TrainingValidationError("仅 DRAFT 状态的 CANARY 任务可授权执行")
        if self._canary_max_steps(job) > self.canary_max_steps:
            raise TrainingValidationError("CANARY 训练参数超出授权上限")
        if job.canary_execution_authorized_at is not None and job.canary_execution_revoked_at is None:
            raise TrainingValidationError("CANARY 任务已授权，请先撤销后重新授权")
        if request.window_start is not None and request.window_end is not None:
            if _ensure_aware(request.window_end) <= _ensure_aware(request.window_start):
                raise TrainingValidationError("CANARY 执行窗口结束时间必须晚于开始时间")
        now = datetime.now(UTC)
        job.canary_execution_authorized_at = now
        _authorized_by = getattr(actor, "id", None)
        job.canary_execution_authorized_by = str(_authorized_by) if _authorized_by is not None else None
        job.canary_execution_revoked_at = None
        job.canary_execution_consumed_at = None
        job.canary_window_start = request.window_start
        job.canary_window_end = request.window_end
        job.payload = {**job.payload, "logs_summary": "CANARY 执行授权已签发"}
        self._audit(actor, "training.canary.authorize", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def revoke_canary_execution(self, job_id: UUID, actor: Any) -> TrainingJobRead:
        """Revoke a previously granted CANARY execution authorization (idempotent)."""
        job = self._get_job(job_id)
        if job.training_mode != "canary":
            raise TrainingValidationError("仅 CANARY 任务可撤销执行授权")
        if job.canary_execution_authorized_at is None:
            raise TrainingValidationError("CANARY 任务未获得执行授权")
        if job.canary_execution_revoked_at is not None:
            return serialize_training_job(job)
        job.canary_execution_revoked_at = datetime.now(UTC)
        job.payload = {**job.payload, "logs_summary": "CANARY 执行授权已撤销"}
        self._audit(actor, "training.canary.revoke", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def approve_training_job(self, job_id: UUID, actor: Any) -> TrainingJobRead:
        job = self._get_job(job_id)
        if job.training_mode == "canary":
            self._require_canary_authorization(job)
        self._require_training_parameters(job)
        self._admit_dataset(job)
        if _is_v2(job.payload):
            job.payload = {**job.payload, "total_steps": self._job_steps(job, MAX_TRAINING_STEPS)}
        document = _execution_document(job)
        job.payload = {**job.payload, "execution_config": document, "config_sha256": config_digest(document)}
        self._transition(job, APPROVED)
        job.payload = {**job.payload, "logs_summary": "已审批，等待进入队列"}
        self._audit(actor, "training.real.approve", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def queue_training_job(self, job_id: UUID, actor: Any) -> TrainingJobRead:
        job = self._get_job(job_id)
        now = datetime.now(UTC)
        if job.training_mode == "canary":
            self._require_canary_authorization(job)
        self._step_budget(job)
        self._require_training_parameters(job)
        self._admit_dataset(job)
        self._verify_fixed_config(job)
        if job.target_worker_id is None:
            raise TrainingValidationError("入队前必须指定 target_worker_id")
        worker = self.session.scalar(select(WorkerNode).where(WorkerNode.worker_id == job.target_worker_id))
        if worker is None:
            raise TrainingValidationError(f"目标 worker 不存在: {job.target_worker_id}")
        if self.required_capability not in set(worker.capabilities or []):
            raise TrainingValidationError(
                f"目标 worker 未声明训练能力 {self.required_capability}"
            )
        self._require_worker_online(worker, now)
        self._transition(job, QUEUED)
        job.queued_at = now
        job.claimed_by_worker_id = None
        job.claim_token = None
        job.lease_expires_at = None
        job.payload = {**job.payload, "logs_summary": "已入队，等待目标 worker 拉取"}
        self._audit(actor, "training.real.queue", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def cancel_training_job(self, job_id: UUID, actor: Any) -> TrainingJobRead:
        job = self._get_job(job_id)
        if job.status == CANCELLED:
            # Idempotent: re-cancelling an already-cancelled job is a no-op.
            return serialize_training_job(job)
        if self.state.is_terminal(job.status):
            # SUCCEEDED / FAILED must never be re-cancelled.
            raise TrainingValidationError("终态任务无法取消")
        self._transition(job, CANCELLED)
        job.cancel_requested_at = datetime.now(UTC)
        job.lease_expires_at = None
        job.payload = {**job.payload, "logs_summary": "管理员取消了任务"}
        self._audit(actor, "training.real.cancel", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def recover_training_job(self, job_id: UUID, actor: Any) -> TrainingJobRead:
        job = self._get_job(job_id)
        if job.status != EXPIRED:
            raise TrainingValidationError("仅过期任务可恢复")
        if job.training_mode == "canary":
            self._require_canary_authorization(job)
        self._step_budget(job)
        self._require_training_parameters(job)
        self._admit_dataset(job)
        self._verify_fixed_config(job)
        self._transition(job, QUEUED)
        now = datetime.now(UTC)
        job.queued_at = now
        job.claimed_by_worker_id = None
        job.claim_token = None
        job.claimed_at = None
        job.started_at = None
        job.lease_expires_at = None
        job.heartbeat_at = None
        job.error_category = None
        job.payload = {**job.payload, "logs_summary": "任务已恢复并重新入队"}
        self._audit(actor, "training.real.recover", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    def expire_training_job(self, job_id: UUID, actor: Any, now: datetime | None = None) -> TrainingJobRead:
        """Admin-only forced expiry of a queued job whose queue TTL has lapsed.

        Completes the missing QUEUED→EXPIRED transition. ``expire_stale_jobs``
        marks a TTL-lapsed job EXPIRED lazily but has no API caller, so a stale
        job stays ``queued`` until an admin expires it here. Only the
        server-clock queue TTL is honoured: a not-yet-expired job can never be
        expired early. Once EXPIRED, ``recover_training_job`` restores it to
        QUEUED (and its ``queued_at`` clock restarts).

        The row is locked ``FOR UPDATE`` so a concurrent worker claim cannot be
        overwritten: if a claim commits first the job is no longer QUEUED and
        this raises instead of silently corrupting the claimed state.
        """
        ts = now or datetime.now(UTC)
        job = self.session.scalar(
            select(TrainingJob).where(TrainingJob.id == job_id).with_for_update()
        )
        if job is None:
            raise TrainingNotFoundError(str(job_id))
        if job.training_mode not in {"real", "canary"}:
            raise TrainingValidationError("该任务不是真实训练任务")
        if job.status != QUEUED:
            raise TrainingValidationError("仅 QUEUED 任务可过期")
        if job.queued_at is None:
            raise TrainingValidationError("任务缺少入队时间，无法判定过期")
        ttl_seconds = min(self.ttl_seconds, job.payload.get("queue_ttl_seconds", self.ttl_seconds))
        if (ts - _ensure_aware(job.queued_at)) <= timedelta(seconds=ttl_seconds):
            raise TrainingValidationError("任务尚未超过队列 TTL，不能提前过期")
        self._transition(job, EXPIRED)
        job.error_category = "queue_ttl_expired"
        job.lease_expires_at = None
        job.payload = {**job.payload, "logs_summary": "任务过期：queue_ttl_expired"}
        self._audit(actor, "training.real.expire", str(job_id))
        self.session.flush()
        return serialize_training_job(job)

    # ---------------------------------------------------------------- worker
    def list_authorized_jobs(self, worker_id: str) -> list[TrainingJobRead]:
        """Jobs this worker may claim/observe (its own, or queue for its id)."""
        rows = self.session.scalars(
            select(TrainingJob)
            .where(
                TrainingJob.training_mode.in_(["real", "canary"]),
                (TrainingJob.target_worker_id == worker_id)
                | (TrainingJob.claimed_by_worker_id == worker_id),
            )
            .order_by(TrainingJob.created_at.desc())
        )
        return [serialize_training_job(item) for item in rows]

    def claim(
        self, worker_id: str, training_job_id: UUID, now: datetime | None = None,
        *, max_steps_limit: int | None = None, enforce_worker_budget: bool = False,
    ) -> TrainingJobClaim:
        """Atomically claim a *specific* training job the worker is authorized for.

        Scoped (directed) claim only: the caller must name the exact
        ``training_job_id`` it is authorized to run (``target_worker_id`` equals
        the caller's identity). Blind claim (oldest-in-queue) is intentionally
        NOT offered — it let a worker grab an arbitrary production job and filter
        client-side, which is exactly the failure mode this protocol prevents.
        """
        ts = now or datetime.now(UTC)
        worker = self.session.scalar(select(WorkerNode).where(WorkerNode.worker_id == worker_id))
        if worker is None:
            raise TrainingNotFoundError(f"worker {worker_id}")
        self.session.refresh(worker, with_for_update=True)
        if self.required_capability not in set(worker.capabilities or []):
            raise TrainingValidationError(
                f"worker {worker_id} 未声明训练能力 {self.required_capability}"
            )
        self._require_worker_online(worker, ts)
        active = self.session.scalar(select(TrainingJob).where(
            TrainingJob.claimed_by_worker_id == worker_id, TrainingJob.status.in_([CLAIMED, RUNNING]),
        ))
        if active is not None:
            raise TrainingValidationError("WORKER_TRAINING_BUSY: one active training claim per Worker")
        job = self.session.scalar(
            select(TrainingJob)
            .where(
                TrainingJob.training_mode.in_(["real", "canary"]),
                TrainingJob.id == training_job_id,
                TrainingJob.status == QUEUED,
                TrainingJob.target_worker_id == worker_id,
            )
            .with_for_update(skip_locked=True)
        )
        if job is None:
            raise TrainingValidationError(
                f"任务 {training_job_id} 不存在、未入队或未授权给 worker {worker_id}"
            )
        if job.training_mode == "canary":
            # Default-forbidden: a CANARY is only claimable when authorized, the
            # switch is on, and the window is open. Consumed atomically here.
            self._require_canary_authorization(job, ts)
        if enforce_worker_budget:
            max_steps_limit = FIXED_TRAINER_MAX_STEPS if max_steps_limit is None else max_steps_limit
            if not _is_v2(job.payload):
                max_steps_limit = min(FIXED_TRAINER_MAX_STEPS, max_steps_limit)
        limit = self._step_budget(job, max_steps_limit=max_steps_limit)
        self._require_training_parameters(job)
        self._admit_dataset(job)
        self._verify_fixed_config(job)
        if job.queued_at is not None and (ts - _ensure_aware(job.queued_at)) > timedelta(
            seconds=min(self.ttl_seconds, job.payload["queue_ttl_seconds"])
        ):
            job.status = EXPIRED
            job.error_category = "queue_ttl_expired"
            self.session.flush()
            raise TrainingValidationError(f"任务 {training_job_id} 已超过队列 TTL")
        token = secrets.token_urlsafe(32)
        self._transition(job, CLAIMED)
        job.claimed_by_worker_id = worker_id
        job.claim_token = token
        job.claimed_at = ts
        job.lease_expires_at = ts + timedelta(seconds=self.lease_seconds)
        job.heartbeat_at = ts
        if job.training_mode == "canary":
            job.canary_execution_consumed_at = ts
        job.payload = {
            **job.payload, "max_steps_limit": limit, "logs_summary": "worker 已认领任务",
            "resource_limits": ResourceLimits(
                runtime_seconds=min(self.execution_timeout_seconds, job.payload["execution_timeout_seconds"]),
                adapter_max_size_bytes=self.max_artifact_bytes,
            ).model_dump(),
        }
        self.session.flush()
        return self._claim_read(job, token)

    def start(self, job_id: UUID, request: TrainingStartRequest, worker_id: str) -> TrainingJobRead:
        job = self._get_job(job_id)
        self._ensure_not_cancelled(job)
        self._valid_claim(job, request.claim_token, worker_id)
        limit = self._step_budget(job, max_steps_limit=job.payload.get("max_steps_limit"))
        dropout = self._require_training_parameters(job)
        try:
            loaded_batch = normalize_batch_parameters(request.loaded_config, required=False)
            expected_batch = normalize_batch_parameters(job.payload)
        except TrainingParameterError as error:
            raise TrainingValidationError(f"TRAINING_PARAMETER_CONTRACT_INVALID: {error}") from error
        expected_batch.setdefault("effective_batch_size", expected_batch["micro_batch_size"] * expected_batch["gradient_accumulation"])
        for name, value in loaded_batch.items():
            if value != expected_batch[name]:
                raise TrainingValidationError(f"loaded_config {name} does not match the task")
        if "lora_dropout" in request.loaded_config:
            try:
                loaded_dropout = require_lora_dropout(request.loaded_config)
            except TrainingParameterError as error:
                raise TrainingValidationError(f"TRAINING_PARAMETER_CONTRACT_INVALID: {error}") from error
            if loaded_dropout != dropout:
                raise TrainingValidationError("loaded_config lora_dropout does not match the task")
        if "max_steps" in request.loaded_config or "num_train_steps" in request.loaded_config:
            try:
                loaded_steps = requested_steps(request.loaded_config, limit=limit)
            except TrainingStepError as error:
                raise TrainingValidationError(str(error)) from error
            if loaded_steps != self._job_steps(job, limit):
                raise TrainingValidationError("loaded_config max_steps does not match the task")
        if not request.load_verification_ok:
            raise TrainingValidationError("模型加载校验未通过，请调用 fail 上报")
        if request.dataset_verification is None:
            raise TrainingValidationError("DATASET_VERIFICATION_REQUIRED: Worker must verify local splits")
        self._verify_model_report(job, request.model_verification)
        if request.base_model_id != job.payload["base_model_id"] or (
            request.base_model_revision is not None and request.base_model_revision != job.payload["base_model_revision"]
        ):
            raise TrainingValidationError("MODEL_IDENTITY_MISMATCH: loaded model does not match task")
        self._verify_dataset_report(job, request.dataset_verification)
        self._verify_fixed_config(job)
        self._check_reported_config(job, request.config_sha256)
        expected_config = _training_config(job.payload)
        try:
            self._validate_parameters({**job.payload, **request.loaded_config})
        except TrainingParameterError as error:
            raise TrainingValidationError(f"EXECUTION_CONFIG_MISMATCH: {error}") from error
        if any(key not in expected_config or expected_config[key] != value for key, value in request.loaded_config.items()):
            raise TrainingValidationError("EXECUTION_CONFIG_MISMATCH: loaded_config differs from approved parameters")
        core_limits = ResourceLimits.model_validate(job.payload["resource_limits"])
        if request.effective_limits is not None and (
            request.effective_limits.runtime_seconds > core_limits.runtime_seconds
            or request.effective_limits.adapter_max_size_bytes > core_limits.adapter_max_size_bytes
        ):
            raise TrainingValidationError("RESOURCE_LIMIT_INVALID: Worker cannot widen task/Core limits")
        negotiated = (request.effective_limits or core_limits).model_dump()
        if job.status == RUNNING and job.payload.get("effective_limits") != negotiated:
            raise TrainingValidationError("RESOURCE_LIMIT_MISMATCH: an active attempt cannot renegotiate Start limits")
        now = datetime.now(UTC)
        self._transition(job, RUNNING)
        job.started_at = job.started_at or now
        job.lease_expires_at = now + timedelta(seconds=self.lease_seconds)
        job.heartbeat_at = now
        job.payload = {
            **job.payload,
            "logs_summary": "worker 已开始训练",
            "loaded_base_model_id": request.base_model_id,
            "loaded_base_model_revision": request.base_model_revision,
            "load_verification_ok": True,
            "loaded_config": request.loaded_config,
            "effective_limits": negotiated,
            "resource_observation": request.resource_observation,
        }
        self.session.flush()
        return serialize_training_job(job)

    def report_progress(self, job_id: UUID, request: TrainingProgressRequest, worker_id: str) -> TrainingJobRead:
        job = self._get_job(job_id)
        self._ensure_not_cancelled(job)
        self._valid_claim(job, request.claim_token, worker_id)
        self._validate_reported_steps(job, request.current_step, request.total_steps)
        self._check_reported_config(job, request.config_sha256)
        if request.current_status not in (None, CLAIMED, RUNNING):
            raise TrainingValidationError("progress cannot assert a terminal execution state")
        now = datetime.now(UTC)
        if job.status == CLAIMED and request.current_step is not None:
            self._require_training_parameters(job)
            if request.dataset_verification is None:
                raise TrainingValidationError("DATASET_VERIFICATION_REQUIRED: Worker must verify local splits")
            self._verify_model_report(job, request.model_verification)
            self._verify_dataset_report(job, request.dataset_verification)
            self._transition(job, RUNNING)
            job.started_at = job.started_at or now
        elif job.status not in {CLAIMED, RUNNING}:
            raise TrainingValidationError("仅运行中的任务可上报进度")
        if job.status == RUNNING:
            self._ensure_verified_dataset(job)
        job.lease_expires_at = now + timedelta(seconds=self.lease_seconds)
        job.heartbeat_at = now
        previous_step = job.payload.get("current_step", 0)
        if request.current_step is not None and request.current_step < previous_step:
            logger.info("Ignored delayed progress for training job %s: %s < %s", job.id, request.current_step, previous_step)
            self.session.flush()
            return serialize_training_job(job)
        event = request.model_dump(mode="json", exclude={"worker_id", "claim_token", "dataset_verification"}, exclude_none=True)
        if event == job.payload.get("last_progress_event"):
            self.session.flush()
            return serialize_training_job(job)
        total = request.total_steps or job.payload.get("total_steps", 0)
        current_step = request.current_step if request.current_step is not None else previous_step
        progress = int(100 * current_step / total) if total else 0
        stage = request.training_stage or job.payload.get("training_stage")
        old_stage = job.payload.get("training_stage")
        if old_stage in TRAINING_STAGE_ORDER and stage in TRAINING_STAGE_ORDER:
            if TRAINING_STAGE_ORDER[stage] < TRAINING_STAGE_ORDER[old_stage]:
                stage = old_stage
        job.payload = {
            **job.payload,
            "progress": min(progress, 100),
            "current_step": current_step,
            "total_steps": total,
            "logs_summary": f"训练中：第 {current_step}/{total} 步",
            "training_stage": stage,
            "last_progress_event": event,
        }
        if request.current_step is not None:
            self._record_metric(job, worker_id, request, now)
        self.session.flush()
        return serialize_training_job(job)

    def complete(self, job_id: UUID, request: TrainingCompleteRequest, worker_id: str) -> TrainingJobRead:
        job = self._get_job(job_id)
        self._ensure_not_cancelled(job)
        self._valid_claim(job, request.claim_token, worker_id, require_lease=False)
        self._validate_reported_steps(job, request.current_step, request.total_steps)
        if job.status not in {RUNNING, SUCCEEDED}:
            raise TrainingValidationError("仅运行中的任务可标记完成")
        self._ensure_verified_dataset(job)
        evidence = self._completion_evidence(job, request)
        if job.status == SUCCEEDED:
            if (
                evidence.model_dump(mode="json") == job.payload.get("execution_result")
                and request.final_metrics == job.payload.get("final_metrics")
            ):
                return serialize_training_job(job)
            raise TrainingValidationError("completed job received conflicting final evidence")
        if job.status != RUNNING:
            raise TrainingValidationError("仅运行中的任务可标记完成")
        now = datetime.now(UTC)
        self._transition(job, SUCCEEDED)
        job.completed_at = now
        job.lease_expires_at = None
        job.heartbeat_at = now
        job.payload = {
            **job.payload,
            "progress": 100,
            "current_step": request.current_step,
            "total_steps": request.total_steps or job.payload.get("total_steps", 0),
            "logs_summary": "真实训练完成，产物已登记（等待独立校验）",
            "final_metrics": request.final_metrics,
            "adapter_sha256": request.adapter_sha256,
            "adapter_size_bytes": request.adapter_size_bytes,
            "adapter_type": request.adapter_type,
            "report_path": request.report_path,
            "execution_result": evidence.model_dump(mode="json"),
            "training_stage": "finished",
        }
        self._set_attempt_model_status(job, "registered")
        metric = TrainingMetric(
            training_job_id=job.id,
            source_worker_id=worker_id,
            current_step=request.current_step,
            total_steps=request.total_steps,
            training_loss=evidence.final_loss,
            validation_loss=request.validation_loss,
            current_status=SUCCEEDED,
        )
        self.session.add(metric)
        self.session.flush()
        return serialize_training_job(job)

    def fail(self, job_id: UUID, request: TrainingFailRequest, worker_id: str) -> TrainingJobRead:
        job = self._get_job(job_id)
        self._ensure_not_cancelled(job)
        self._valid_claim(job, request.claim_token, worker_id, require_lease=False)
        self._validate_reported_steps(job, request.completed_steps, None)
        self._check_reported_config(job, request.config_sha256)
        if job.status == FAILED:
            if job.error_category == request.error_category and job.payload.get("error_message") == request.error_message:
                return serialize_training_job(job)
            raise TrainingValidationError("failed job received conflicting failure evidence")
        if job.status not in {CLAIMED, RUNNING}:
            raise TrainingValidationError("仅认领中/运行中的任务可标记失败")
        now = datetime.now(UTC)
        self._transition(job, FAILED)
        job.failed_at = now
        job.lease_expires_at = None
        job.error_category = request.error_category
        job.payload = {
            **job.payload,
            "logs_summary": f"训练失败：{request.error_category}",
            "error_message": request.error_message,
            "execution_failure": request.model_dump(mode="json", exclude={"worker_id", "claim_token"}),
            "current_step": max(job.payload.get("current_step", 0), request.completed_steps) if request.completed_steps is not None else job.payload.get("current_step", 0),
        }
        self._set_attempt_model_status(job, "training_failed")
        self.session.add(
            TrainingMetric(
                training_job_id=job.id,
                source_worker_id=worker_id,
                current_step=job.payload.get("current_step", 0),
                current_status=FAILED,
                error_category=request.error_category,
            )
        )
        self.session.flush()
        return serialize_training_job(job)

    # ------------------------------------------------------ adapter artifacts
    def register_adapter(self, job_id: UUID, request: AdapterRegisterRequest, worker_id: str) -> AdapterArtifactRead:
        job = self._get_job(job_id)
        self.session.refresh(job, with_for_update=True)
        self._valid_claim(job, request.claim_token, worker_id, require_lease=False)
        if job.status not in {RUNNING, SUCCEEDED}:
            raise TrainingValidationError("仅运行中/已完成的任务可登记产物")
        self._ensure_verified_dataset(job)
        manifest = self._validate_output_manifest(job, request.adapter_manifest)
        evidence = request.execution_result
        if (
            evidence is None or evidence.exit_code != 0
            or evidence.completed_steps != job.payload["max_steps"]
            or evidence.model_verification != manifest.model_metadata
            or evidence.dataset_verification != manifest.dataset_metadata
            or evidence.adapter_manifest != manifest
        ):
            raise TrainingValidationError("ADAPTER_EXECUTION_EVIDENCE_REQUIRED: successful current inputs/result required")
        receipt = self._verify_execution_receipt(job, evidence)
        if manifest.size_bytes > job.payload.get("effective_limits", {}).get("adapter_max_size_bytes", self.max_artifact_bytes):
            raise TrainingValidationError("ADAPTER_TOO_LARGE: output exceeds negotiated Worker/Core limit")
        if (
            request.adapter_sha256 != manifest.directory_sha256 or request.adapter_size_bytes != manifest.size_bytes
            or request.base_model_id != manifest.model_metadata.model_id
            or request.base_model_revision != manifest.model_metadata.revision
            or request.dataset_version != manifest.dataset_metadata.dataset_version
            or request.adapter_type != "lora" or not request.storage_location.strip()
        ):
            raise TrainingValidationError("ADAPTER_REGISTRATION_MISMATCH: manifest/identity/digest/size differs")
        if request.adapter_size_bytes > self.max_artifact_bytes:
            raise TrainingValidationError("产物超过大小上限")
        registration = {
            "manifest": manifest.model_dump(mode="json"),
            "storage_location": request.storage_location,
            "execution_result": evidence.model_dump(mode="json", exclude={"adapter_artifact_id"}),
        }
        identity = f"wmtewi:adapter:{job.id}:{manifest.attempt_ref}"
        artifact_id = f"adapter-{uuid5(NAMESPACE_URL, identity).hex}"
        existing = self.session.scalar(select(AdapterArtifact).where(AdapterArtifact.artifact_id == artifact_id))
        if existing is not None:
            if existing.training_metrics.get("registration") != registration:
                raise TrainingValidationError("ADAPTER_REGISTRATION_CONFLICT: same job/claim attempt has different content")
            return self._artifact_read(existing)
        if job.status != RUNNING:
            raise TrainingValidationError("ADAPTER_REGISTRATION_CONFLICT: completed job cannot introduce another artifact")
        version_id = uuid5(NAMESPACE_URL, identity + ":model-version")
        version_label = f"training-{job.id}-{manifest.attempt_ref}"
        if self.session.scalar(select(ModelVersion).where(
            ModelVersion.model_id == job.payload["output_model_name"], ModelVersion.version == version_label,
        )) is not None:
            raise TrainingValidationError("ADAPTER_MODEL_VERSION_CONFLICT: output version identity already exists")
        model = ModelVersion(
            id=version_id, model_id=job.payload["output_model_name"], version=version_label,
            alias=None, metadata_={
                "name": job.payload["output_model_name"], "base_model": request.base_model_id,
                "version": version_label, "status": "pending_training_completion",
                "candidate": False, "artifact_path": request.storage_location, "adapter_path": request.storage_location,
                "source_training_job": str(job.id), "adapter_artifact_id": artifact_id,
                "adapter_manifest": manifest.model_dump(mode="json"), "verification_status": "pending",
                "execution_receipt": receipt.model_dump(mode="json"),
                "content_verification": "NOT_VERIFIED", "notes": "Worker-measured manifest; Core contract validation only",
            },
        )
        self.session.add(model)
        self.session.flush()
        artifact = AdapterArtifact(
            artifact_id=artifact_id,
            training_job_id=job.id,
            model_version_id=version_id,
            base_model_id=request.base_model_id,
            base_model_revision=request.base_model_revision,
            adapter_type=request.adapter_type,
            size_bytes=request.adapter_size_bytes,
            sha256=manifest.directory_sha256,
            dataset_version=request.dataset_version,
            training_config={**_training_config(job.payload, include_inputs=True), "adapter_manifest": manifest.model_dump(mode="json")},
            training_metrics={
                "current_step": evidence.completed_steps, "total_steps": job.payload["max_steps"],
                "registration": registration,
            },
            storage_location=request.storage_location,
            verification_status="pending",
        )
        self.session.add(artifact)
        self.session.flush()
        return self._artifact_read(artifact)

    def _validate_output_manifest(self, job: TrainingJob, value: AdapterManifest | None) -> AdapterManifest:
        if value is None:
            raise TrainingValidationError("ADAPTER_MANIFEST_REQUIRED: complete output manifest is mandatory")
        try:
            manifest = AdapterManifest.model_validate(value.model_dump())
        except ValidationError as error:
            raise TrainingValidationError("ADAPTER_MANIFEST_INVALID") from error
        if (
            manifest.job_id != job.id or manifest.attempt_ref != claim_attempt_ref(job.claim_token)
            or manifest.model_metadata != self._model_metadata(job)
            or manifest.dataset_metadata.model_dump() != job.payload.get("dataset_verified_metadata")
            or str(manifest.dataset_snapshot_id) != job.payload.get("dataset_snapshot_id")
        ):
            raise TrainingValidationError("ADAPTER_IDENTITY_MISMATCH: output job/claim attempt/model/dataset differs")
        return manifest

    def _set_attempt_model_status(self, job: TrainingJob, status: str) -> None:
        for artifact in self.session.scalars(select(AdapterArtifact).where(AdapterArtifact.training_job_id == job.id)):
            manifest = artifact.training_config.get("adapter_manifest")
            if manifest and manifest.get("attempt_ref") == claim_attempt_ref(job.claim_token) and artifact.model_version_id:
                model = self.session.get(ModelVersion, artifact.model_version_id)
                if model is not None:
                    model.metadata_ = {**model.metadata_, "status": status, "candidate": False}

    def store_adapter_bytes(
        self,
        job_id: UUID,
        claim_token: str,
        worker_id: str,
        sha256: str,
        size_bytes: int,
        adapter_type: str,
        data: bytes,
    ) -> AdapterArtifactRead:
        """Atomically store adapter bytes and register the artifact.

        No real Windows adapter is uploaded in this phase; this method exists so
        the storage contract (size limit, SHA-256 verification, path-traversal
        protection, atomic write, idempotency) is fully exercised by isolated
        tests. ``artifact_id`` is server-generated, so no client path influences
        the on-disk location.
        """
        job = self._get_job(job_id)
        self._valid_claim(job, claim_token, worker_id, require_lease=False)
        if job.status not in {RUNNING, SUCCEEDED}:
            raise TrainingValidationError("仅运行中/已完成的任务可上传产物")
        self._ensure_verified_dataset(job)
        if len(data) != size_bytes:
            raise TrainingValidationError("数据长度与 size_bytes 不一致")
        if size_bytes > self.max_artifact_bytes:
            raise TrainingValidationError("产物超过大小上限")
        digest = hashlib.sha256(data).hexdigest()
        if not secrets.compare_digest(digest, sha256.lower()):
            raise TrainingValidationError("SHA-256 校验失败")
        existing = self.session.scalar(select(AdapterArtifact).where(AdapterArtifact.sha256 == sha256.lower()))
        if existing is not None:
            return self._artifact_read(existing)
        artifact_id = f"adapter-{uuid4().hex}"
        target_dir = self.artifact_dir.resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        final_path = (target_dir / artifact_id).resolve()
        if final_path.parent != target_dir:
            raise TrainingValidationError("产物路径越界")
        temp_path = target_dir / f".{artifact_id}.part"
        try:
            temp_path.write_bytes(data)
            temp_path.rename(final_path)
        finally:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
        artifact = AdapterArtifact(
            artifact_id=artifact_id,
            training_job_id=job.id,
            base_model_id=job.payload.get("base_model_id", job.payload.get("base_model", "")),
            base_model_revision=job.payload.get("base_model_revision"),
            adapter_type=adapter_type,
            size_bytes=size_bytes,
            sha256=sha256.lower(),
            dataset_version=job.payload.get("dataset_version"),
            training_config=_training_config(job.payload, include_inputs=True),
            training_metrics={"current_step": job.payload.get("current_step", 0), "total_steps": job.payload.get("total_steps", 0)},
            storage_location=str(final_path),
            verification_status="pending",
        )
        self.session.add(artifact)
        self.session.flush()
        return self._artifact_read(artifact)

    # ------------------------------------------------------------------ reads
    def training_metrics(self, job_id: UUID) -> list[TrainingMetricRead]:
        job = self._get_job(job_id)
        rows = self.session.scalars(
            select(TrainingMetric).where(TrainingMetric.training_job_id == job.id).order_by(TrainingMetric.recorded_at.asc())
        )
        return [self._metric_read(item) for item in rows]

    def adapter_artifacts(self) -> list[AdapterArtifactRead]:
        rows = self.session.scalars(select(AdapterArtifact).order_by(AdapterArtifact.created_at.desc()))
        return [self._artifact_read(item) for item in rows]

    def adapter_artifact(self, artifact_id: str) -> AdapterArtifactRead:
        artifact = self.session.scalar(select(AdapterArtifact).where(AdapterArtifact.artifact_id == artifact_id))
        if artifact is None:
            raise TrainingNotFoundError(artifact_id)
        return self._artifact_read(artifact)

    def expire_stale_jobs(self, now: datetime | None = None) -> int:
        """Transition queued/claimed/running jobs whose lease/TTL has lapsed.

        Returns the number of jobs expired. Called by the cleanup/background path.
        """
        ts = now or datetime.now(UTC)
        count = 0
        for job in self.session.scalars(
            select(TrainingJob).where(
                TrainingJob.training_mode.in_(["real", "canary"]),
                TrainingJob.status.in_([QUEUED, CLAIMED, RUNNING]),
            )
        ):
            expired = False
            if job.status == QUEUED and job.queued_at is not None:
                if (ts - _ensure_aware(job.queued_at)) > timedelta(seconds=min(self.ttl_seconds, job.payload["queue_ttl_seconds"])):
                    job.error_category = "queue_ttl_expired"
                    expired = True
            elif job.status == CLAIMED and job.claimed_at is not None:
                if (ts - _ensure_aware(job.claimed_at)) > timedelta(seconds=self.lease_seconds):
                    job.error_category = "claim_lease_expired"
                    expired = True
            elif job.status == RUNNING and job.started_at is not None:
                if (ts - _ensure_aware(job.started_at)) > timedelta(seconds=min(
                    self.execution_timeout_seconds, job.payload["execution_timeout_seconds"],
                    job.payload.get("effective_limits", {}).get("runtime_seconds", self.execution_timeout_seconds),
                )):
                    job.error_category = "execution_timeout"
                    expired = True
            if expired:
                job.status = EXPIRED
                job.lease_expires_at = None
                job.payload = {**job.payload, "logs_summary": f"任务过期：{job.error_category}"}
                count += 1
        if count:
            self.session.flush()
        return count

    # ---------------------------------------------------------------- helpers
    def _require_training_parameters(self, job: TrainingJob) -> float:
        try:
            dropout = require_lora_dropout(job.payload)
            self._model_metadata(job)
            self._validate_parameters(job.payload)
            ResourceRequirements.model_validate(job.payload.get("resource_requirements", {}))
            return dropout
        except (TrainingParameterError, ValidationError) as error:
            raise TrainingValidationError(f"TRAINING_PARAMETER_CONTRACT_INVALID: {error}") from error

    @staticmethod
    def _validate_parameters(payload: dict[str, Any]) -> None:
        if _is_v2(payload):
            validate_v2_execution_parameters(payload)
        else:
            validate_execution_parameters(payload)

    def _get_job(self, job_id: UUID) -> TrainingJob:
        job = self.session.get(TrainingJob, job_id)
        if job is None:
            raise TrainingNotFoundError(str(job_id))
        if job.training_mode not in {"real", "canary"}:
            raise TrainingValidationError("该任务不是真实训练任务")
        return job

    def _model_metadata(self, job: TrainingJob) -> TrainingModelMetadata:
        try:
            return claim_model_metadata(
                job.payload.get("base_model_id"), job.payload.get("base_model_revision"),
                job.payload.get("model_metadata"),
            )
        except ModelContractError as error:
            raise TrainingValidationError(str(error)) from error

    def _verify_model_report(self, job: TrainingJob, report: TrainingModelMetadata | None) -> None:
        expected = self._model_metadata(job)
        if report is None or report != expected:
            raise TrainingValidationError("MODEL_VERIFICATION_REQUIRED: measured local manifest must match task")
        job.payload = {**job.payload, "model_verified_metadata": report.model_dump()}

    def _canary_max_steps(self, job: TrainingJob) -> int:
        try:
            return requested_steps(job.payload, limit=MAX_TRAINING_STEPS)
        except TrainingStepError as error:
            raise TrainingValidationError(str(error)) from error

    def _admit_dataset(self, job: TrainingJob) -> TrainingDatasetMetadata:
        try:
            dataset_id = require_dataset_id(job.payload.get("dataset_id"))
        except DatasetContractError as error:
            raise TrainingValidationError(str(error)) from error
        row = self.session.scalar(select(DatasetSnapshot).where(
            DatasetSnapshot.dataset_id == dataset_id,
        ))
        if row is None:
            raise TrainingValidationError("DATASET_NOT_FOUND: register the referenced dataset before approval")
        try:
            metadata = metadata_from_manifest(row.dataset_id, row.dvc_rev, row.manifest)
            if metadata.multi_turn and not _is_v2(job.payload):
                raise DatasetContractError("DATASET_FORMAT_UNSUPPORTED: multi-turn training requires execution v2")
            claim_dataset_metadata(
                job.payload.get("dataset_id"), job.payload.get("dataset_version"),
                job.payload.get("dataset_sha256"), metadata,
            )
            target = row.manifest.get("target_worker")
            if target is not None:
                if not isinstance(target, str) or not target.strip():
                    raise DatasetContractError("DATASET_METADATA_INVALID: target_worker")
                if job.target_worker_id is not None and target != job.target_worker_id:
                    raise DatasetContractError("DATASET_WORKER_MISMATCH: registered target worker")
            if job.payload.get("dataset_snapshot_id") not in (None, str(row.id)):
                raise DatasetContractError("DATASET_SNAPSHOT_MISMATCH: registered row was replaced")
            if job.payload.get("dataset_metadata") is not None:
                previous = parse_dataset_metadata(job.payload["dataset_metadata"])
                match_metadata(previous, metadata)
        except DatasetContractError as error:
            raise TrainingValidationError(str(error)) from error
        serialized = metadata.model_dump()
        if _is_v2(job.payload):
            serialized["multi_turn"] = metadata.multi_turn
        job.payload = {**job.payload, "dataset_snapshot_id": str(row.id), "dataset_metadata": serialized}
        return metadata

    def _verify_dataset_report(self, job: TrainingJob, report: TrainingDatasetMetadata | None) -> None:
        metadata = self._admit_dataset(job)
        if report is None:
            raise TrainingValidationError("DATASET_VERIFICATION_REQUIRED: Worker must verify local splits before running")
        try:
            match_metadata(metadata, report)
        except DatasetContractError as error:
            raise TrainingValidationError(str(error)) from error
        job.payload = {**job.payload, "dataset_verified_metadata": report.model_dump()}

    def _ensure_verified_dataset(self, job: TrainingJob) -> None:
        if job.status == RUNNING and job.started_at is not None:
            seconds = min(
                self.execution_timeout_seconds, job.payload["execution_timeout_seconds"],
                job.payload.get("effective_limits", {}).get("runtime_seconds", self.execution_timeout_seconds),
            )
            if datetime.now(UTC) > _ensure_aware(job.started_at) + timedelta(seconds=seconds):
                raise TrainingValidationError("TRAINING_TIMEOUT: execution evidence arrived after the effective deadline")
        try:
            self._validate_parameters(job.payload)
        except TrainingParameterError as error:
            raise TrainingValidationError(f"TRAINING_PARAMETER_CONTRACT_INVALID: {error}") from error
        if job.payload.get("dataset_verified_metadata") is None:
            raise TrainingValidationError("DATASET_VERIFICATION_REQUIRED: local verification was not recorded")
        try:
            metadata = parse_dataset_metadata(job.payload.get("dataset_metadata"))
            claim_dataset_metadata(
                job.payload.get("dataset_id"), job.payload.get("dataset_version"),
                job.payload.get("dataset_sha256"), metadata,
            )
            match_metadata(metadata, parse_dataset_metadata(job.payload["dataset_verified_metadata"]))
        except DatasetContractError as error:
            raise TrainingValidationError(str(error)) from error
        expected_model = self._model_metadata(job)
        if job.payload.get("model_verified_metadata") != expected_model.model_dump():
            raise TrainingValidationError("MODEL_VERIFICATION_REQUIRED: local model verification not recorded")
        self._verify_fixed_config(job)

    def _completion_evidence(self, job: TrainingJob, request: TrainingCompleteRequest) -> TrainingExecutionEvidence:
        evidence = request.execution_result
        if evidence is None:
            raise TrainingValidationError("TRAINER_RESULT_EVIDENCE_REQUIRED: exit, metrics and Adapter evidence required")
        self._verify_execution_receipt(job, evidence)
        if (
            evidence.model_verification != self._model_metadata(job)
            or evidence.dataset_verification is None
            or evidence.dataset_verification.model_dump() != job.payload.get("dataset_verified_metadata")
        ):
            raise TrainingValidationError("INPUT_RESULT_MISMATCH: final input evidence differs from verified task")
        steps = self._job_steps(job, self._step_budget(job, max_steps_limit=job.payload.get("max_steps_limit")))
        if evidence.exit_code != 0 or evidence.completed_steps != steps or request.current_step != steps:
            raise TrainingValidationError("TRAINER_RESULT_INVALID: successful completion must cover the exact task steps with exit 0")
        if request.training_loss is not None and request.training_loss != evidence.final_loss:
            raise TrainingValidationError("TRAINER_RESULT_INVALID: final loss fields disagree")
        try:
            validate_final_metrics(request.final_metrics, evidence)
        except ValueError as error:
            raise TrainingValidationError(f"TRAINER_RESULT_INVALID: {error}") from error
        artifact = self.session.scalar(select(AdapterArtifact).where(
            AdapterArtifact.artifact_id == evidence.adapter_artifact_id,
            AdapterArtifact.training_job_id == job.id,
        ))
        if (
            artifact is None or request.adapter_sha256 != artifact.sha256
            or request.adapter_size_bytes != artifact.size_bytes
        ):
            raise TrainingValidationError("TRAINER_RESULT_INVALID: matching registered Adapter is required")
        manifest = self._validate_output_manifest(job, evidence.adapter_manifest)
        if (
            artifact.training_config.get("adapter_manifest") != manifest.model_dump(mode="json")
            or artifact.model_version_id is None
            or artifact.sha256 != manifest.directory_sha256 or artifact.size_bytes != manifest.size_bytes
        ):
            raise TrainingValidationError("ADAPTER_COMPLETION_MISMATCH: registered output manifest/version required")
        if evidence.model_dump(mode="json", exclude={"adapter_artifact_id"}) != artifact.training_metrics.get("registration", {}).get("execution_result"):
            raise TrainingValidationError("ADAPTER_RESULT_CONFLICT: completion differs from registered execution evidence")
        version = self.session.get(ModelVersion, artifact.model_version_id)
        if (
            version is None or version.metadata_.get("source_training_job") != str(job.id)
            or version.metadata_.get("adapter_manifest") != manifest.model_dump(mode="json")
        ):
            raise TrainingValidationError("ADAPTER_MODEL_VERSION_MISMATCH")
        return evidence

    def _step_budget(self, job: TrainingJob, *, max_steps_limit: int | None = None) -> int:
        limits = [MAX_TRAINING_STEPS]
        if job.training_mode == "canary":
            limits.append(self.canary_max_steps)
        if max_steps_limit is not None:
            limits.append(max_steps_limit)
        try:
            limit = effective_step_limit(*limits)
        except TrainingStepError as error:
            raise TrainingValidationError(f"TRAINING_STEP_CONTRACT_INVALID: {error}") from error
        self._job_steps(job, limit)
        return limit

    @staticmethod
    def _job_steps(job: TrainingJob, limit: int) -> int:
        try:
            if _is_v2(job.payload):
                metadata = parse_dataset_metadata(job.payload.get("dataset_metadata"))
                return requested_steps_v2(job.payload, n_train_samples=metadata.sample_count, guard=limit)
            return requested_steps(job.payload, limit=limit)
        except (DatasetContractError, TrainingParameterError, TrainingStepError) as error:
            raise TrainingValidationError(f"TRAINING_STEP_CONTRACT_INVALID: {error}") from error

    def _verify_fixed_config(self, job: TrainingJob) -> None:
        expected = job.payload.get("execution_config")
        current = _execution_document(job)
        if not isinstance(expected, dict) or expected != current or job.payload.get("config_sha256") != config_digest(current):
            raise TrainingValidationError("EXECUTION_CONFIG_MISMATCH: approved immutable task configuration differs or is missing")

    @staticmethod
    def _check_reported_config(job: TrainingJob, digest: str | None) -> None:
        if digest is not None and digest != job.payload.get("config_sha256"):
            raise TrainingValidationError("EXECUTION_CONFIG_MISMATCH: report configuration digest differs")

    def _verify_execution_receipt(self, job: TrainingJob, evidence: TrainingExecutionEvidence) -> ExecutionReceipt:
        receipt = evidence.execution_receipt
        if (
            receipt is None or receipt.config_sha256 != job.payload.get("config_sha256")
            or receipt.execution_config != job.payload.get("execution_config")
            or receipt.schema_version != receipt.execution_config.get("schema_version")
            or receipt.effective_limits.model_dump() != job.payload.get("effective_limits")
        ):
            raise TrainingValidationError("EXECUTION_CONFIG_RECEIPT_REQUIRED: final actual configuration/limits must match")
        if evidence.adapter_manifest is not None:
            config_file = next(entry for entry in evidence.adapter_manifest.files if entry.path == "training_config.json")
            if config_file.sha256 != receipt.raw_training_config_sha256:
                raise TrainingValidationError("EXECUTION_CONFIG_RECEIPT_MISMATCH: raw sidecar digest differs")
        return receipt

    def _validate_reported_steps(self, job: TrainingJob, current_step: int | None, total_steps: int | None) -> None:
        limit = self._step_budget(job, max_steps_limit=job.payload.get("max_steps_limit"))
        steps = self._job_steps(job, limit)
        if (current_step is not None and current_step > steps) or (total_steps is not None and total_steps != steps):
            raise TrainingValidationError(
                f"TRAINING_STEP_CONTRACT_INVALID: report must retain total_steps={steps}, current_step <= {steps}"
            )

    def _require_canary_authorization(self, job: TrainingJob, now: datetime | None = None) -> None:
        """Enforce the full CANARY authorization gate (default-forbidden).

        A CANARY job may only proceed when every condition holds: the global
        switch is on, an authorization exists, it is not revoked, it has not been
        consumed, the execution window is open, and the step budget is within the
        server ceiling.
        """
        ts = now or datetime.now(UTC)
        if not self.canary_enabled:
            raise TrainingValidationError("CANARY 执行开关未启用")
        if job.canary_execution_authorized_at is None:
            raise TrainingValidationError("CANARY 任务未获得执行授权")
        if job.canary_execution_revoked_at is not None:
            raise TrainingValidationError("CANARY 执行授权已撤销")
        if job.canary_execution_consumed_at is not None:
            raise TrainingValidationError("CANARY 执行授权已使用")
        if job.canary_window_start is not None and ts < _ensure_aware(job.canary_window_start):
            raise TrainingValidationError("CANARY 执行窗口尚未开始")
        if job.canary_window_end is not None and ts > _ensure_aware(job.canary_window_end):
            raise TrainingValidationError("CANARY 执行窗口已结束")
        if self._canary_max_steps(job) > self.canary_max_steps:
            raise TrainingValidationError("CANARY 训练参数超出授权上限")

    def _require_worker_online(self, worker: WorkerNode, now: datetime) -> None:
        """A worker must be effectively ONLINE with a fresh heartbeat to proceed."""
        if (worker.status or "").upper() != "ONLINE":
            raise TrainingValidationError(f"worker {worker.worker_id} 状态不是 ONLINE")
        heartbeat_at = worker.last_heartbeat_at
        if heartbeat_at is None:
            raise TrainingValidationError(f"worker {worker.worker_id} 无心跳记录（视为 OFFLINE）")
        if heartbeat_at.tzinfo is None:
            heartbeat_at = heartbeat_at.replace(tzinfo=UTC)
        if (now - heartbeat_at) > timedelta(seconds=self.heartbeat_timeout_seconds):
            raise TrainingValidationError(f"worker {worker.worker_id} 心跳已过期（视为 OFFLINE）")

    def _ensure_not_cancelled(self, job: TrainingJob) -> None:
        if job.status == CANCELLED or job.cancel_requested_at is not None:
            raise TrainingValidationError("训练任务已取消")

    def _transition(self, job: TrainingJob, target: str) -> None:
        try:
            job.status = self.state.transition(job.status, target)
        except TrainingStateError as error:
            raise TrainingValidationError(str(error)) from error

    def _valid_claim(self, job: TrainingJob, claim_token: str, worker_id: str, require_lease: bool = True) -> None:
        if job.claimed_by_worker_id != worker_id:
            raise TrainingLeaseError("worker 身份与认领记录不符")
        if not job.claim_token or not secrets.compare_digest(claim_token, job.claim_token):
            raise TrainingLeaseError("claim_token 无效")
        if require_lease and (
            job.lease_expires_at is None or datetime.now(UTC) > _ensure_aware(job.lease_expires_at)
        ):
            raise TrainingLeaseError("训练 lease 已过期，请重新认领")

    def _claim_read(self, job: TrainingJob, token: str) -> TrainingJobClaim:
        payload = job.payload or {}
        return TrainingJobClaim(
            job_id=job.id,
            worker_id=job.claimed_by_worker_id or "",
            claim_token=token,
            lease_expires_at=job.lease_expires_at or datetime.now(UTC),
            dataset_id=payload.get("dataset_id", ""),
            dataset_version=payload.get("dataset_version"),
            dataset_sha256=payload.get("dataset_sha256"),
            base_model_id=payload.get("base_model_id", payload.get("base_model", "")),
            base_model_revision=payload.get("base_model_revision"),
            model_metadata=self._model_metadata(job),
            training_method=payload.get("training_method", payload.get("method", "qlora")),
            output_model_name=payload.get("output_model_name", ""),
            config=_training_config(payload),
            heartbeat_interval_seconds=max(1, self.lease_seconds // 3),
            training_mode=job.training_mode,
            max_steps_limit=self._step_budget(job, max_steps_limit=payload.get("max_steps_limit")),
            dataset_metadata=TrainingDatasetMetadata.model_validate(payload["dataset_metadata"]),
            dataset_snapshot_id=UUID(payload["dataset_snapshot_id"]),
            execution_config=payload.get("execution_config"), config_sha256=payload.get("config_sha256"),
            resource_limits=payload.get("resource_limits"),
        )

    def _record_metric(self, job: TrainingJob, worker_id: str, request: TrainingProgressRequest, now: datetime) -> None:
        self.session.add(
            TrainingMetric(
                training_job_id=job.id,
                source_worker_id=worker_id,
                current_step=request.current_step,
                total_steps=request.total_steps,
                training_loss=request.training_loss,
                validation_loss=request.validation_loss,
                learning_rate=request.learning_rate,
                gradient_norm=request.gradient_norm,
                elapsed_seconds=request.elapsed_seconds,
                estimated_remaining_seconds=request.estimated_remaining_seconds,
                gpu_peak_memory_mb=request.gpu_peak_memory_mb,
                checkpoint_count=request.checkpoint_count,
                current_status=request.current_status,
                error_category=request.error_category,
                recorded_at=now,
            )
        )

    @staticmethod
    def _metric_read(item: TrainingMetric) -> TrainingMetricRead:
        return TrainingMetricRead(
            metric_id=item.id,
            training_job_id=item.training_job_id,
            source_worker_id=item.source_worker_id,
            current_step=item.current_step,
            total_steps=item.total_steps,
            training_loss=item.training_loss,
            validation_loss=item.validation_loss,
            learning_rate=item.learning_rate,
            gradient_norm=item.gradient_norm,
            elapsed_seconds=item.elapsed_seconds,
            estimated_remaining_seconds=item.estimated_remaining_seconds,
            gpu_peak_memory_mb=item.gpu_peak_memory_mb,
            checkpoint_count=item.checkpoint_count,
            current_status=item.current_status,
            error_category=item.error_category,
            recorded_at=item.recorded_at,
        )

    @staticmethod
    def _artifact_read(item: AdapterArtifact) -> AdapterArtifactRead:
        return AdapterArtifactRead(
            artifact_id=item.artifact_id,
            training_job_id=item.training_job_id,
            model_version_id=item.model_version_id,
            base_model_id=item.base_model_id,
            base_model_revision=item.base_model_revision,
            adapter_type=item.adapter_type,
            size_bytes=item.size_bytes,
            sha256=item.sha256,
            dataset_version=item.dataset_version,
            training_config=item.training_config or {},
            training_metrics=item.training_metrics or {},
            storage_location=item.storage_location,
            verification_status=item.verification_status,
            adapter_manifest=(item.training_config or {}).get("adapter_manifest"),
            created_at=item.created_at,
            updated_at=item.updated_at,
        )

    def _audit(self, actor: Any, action: str, target: str) -> None:
        self.session.add(
            AdminOperationAuditEvent(
                actor_user_id=actor.id,
                action=action,
                target=target[:96],
                result="success",
                request_id=None,
                confirmation_matched=True,
                redacted_summary="real QLoRA training orchestration action",
                error_code=None,
                duration_ms=None,
                metadata_={"at": datetime.now(UTC).isoformat()},
            )
        )
