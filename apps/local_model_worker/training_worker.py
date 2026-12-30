"""Training worker orchestration (T09-25D).

The :class:`TrainingWorker` implements the full cloud training lifecycle for a
single claimed job, driven by injected dependencies (client, GPU gate, dataset
verifier, trainer runner) so the whole state machine is unit-testable against a
mock HTTP transport.

Lifecycle (matches the deployed contract):

    claim (bounded, done by the caller) → validate → gpu gate → dataset verify
    → start (load_verification_ok) → train (async) ∥ heartbeat/progress/lease
    → cancel detection → adapter sha256/size → register adapter → complete
    → (any failure path) → fail with error_category

The worker **never** claims on its own and **never** runs the trainer unless
``training_enabled`` is True — both are enforced by the caller/CLI and again by
the injected trainer runner (which returns ``TRAINING_DISABLED`` when gated off).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable
from uuid import UUID

from apps.local_model_worker.training_client import TrainingWorkerCloudClient
from apps.local_model_worker.training_config import TrainingConfig
from apps.local_model_worker.training_gates import (
    DatasetVerificationResult,
    GpuGateResult,
    check_gpu_gate,
    verify_dataset,
)
from apps.local_model_worker.wsl2_trainer import Wsl2TrainerResult, run_wsl2_trainer
from packages.schemas.training import (
    AdapterRegisterRequest,
    TrainingCompleteRequest,
    TrainingFailRequest,
    TrainingJobClaim,
    TrainingJobRead,
    TrainingProgressRequest,
    TrainingStartRequest,
)

TrainerRunner = Callable[[dict, dict], Awaitable[Wsl2TrainerResult]]


@dataclass
class JobOutcome:
    status: str
    job_id: str | None = None
    error_category: str | None = None
    error_message: str | None = None
    adapter_sha256: str | None = None
    adapter_size_bytes: int | None = None
    final_step: int = 0
    last_progress_status: str | None = None
    cancel_observed: bool = False
    events: list[str] = field(default_factory=list)


class TrainingWorker:
    def __init__(
        self,
        config: TrainingConfig,
        client: TrainingWorkerCloudClient,
        *,
        trainer: TrainerRunner | None = None,
    ) -> None:
        self.config = config
        self.client = client
        self._trainer = trainer

    async def _run_trainer(self, job_config: dict, claim: dict) -> Wsl2TrainerResult:
        if self._trainer is not None:
            return await self._trainer(job_config, claim)
        return await run_wsl2_trainer(self.config, job_config=job_config, claim=claim)

    # ------------------------------------------------------------------ claim

    def validate_claim(self, claim: TrainingJobClaim) -> list[str]:
        """Bounded claim validation. Returns a list of human-readable problems
        (empty means the claim is accepted)."""
        problems: list[str] = []
        if claim.worker_id != self.config.worker_id:
            problems.append(f"worker_id mismatch: claim={claim.worker_id} != {self.config.worker_id}")
        if claim.training_method not in self.config.allowed_training_methods:
            problems.append(f"training_method not allowed: {claim.training_method}")
        if self.config.base_model_id and claim.base_model_id != self.config.base_model_id:
            problems.append(f"base_model_id mismatch: {claim.base_model_id} != {self.config.base_model_id}")
        if not claim.claim_token or len(claim.claim_token) < 8:
            problems.append("claim_token missing or too short")
        if claim.lease_expires_at.tzinfo is None:
            problems.append("lease_expires_at missing timezone")
        cfg = claim.config or {}
        max_steps = int(cfg.get("max_steps") or 0)
        if max_steps and max_steps > self.config.max_steps_guard:
            problems.append(f"max_steps {max_steps} exceeds guard {self.config.max_steps_guard}")
        return problems

    # ------------------------------------------------------------- lifecycle

    async def run_job(self, claim: TrainingJobClaim, *, dataset_dir: Path) -> JobOutcome:
        job_id = str(claim.job_id)
        outcome = JobOutcome(status="failed", job_id=job_id)
        self._emit(outcome, "claim_received", {"job_id": job_id})

        problems = self.validate_claim(claim)
        if problems:
            self._emit(outcome, "claim_validation_failed", {"problems": problems})
            outcome.status = "claim_invalid"
            outcome.error_category = "CLAIM_VALIDATION_FAILED"
            outcome.error_message = "; ".join(problems)
            return outcome

        # HARD-GATE: with training disabled, make NO state-mutating cloud call
        # (no start/progress/complete/fail/adapter). This is defense-in-depth on
        # top of the CLI gate, so even a claim that somehow reached the worker
        # cannot start a job or upload anything when the switch is off.
        if not self.config.training_enabled:
            self._emit(outcome, "training_disabled", {"job_id": job_id})
            outcome.status = "training_disabled"
            outcome.error_category = "TRAINING_DISABLED"
            outcome.error_message = "training_enabled=False; no start/complete/adapter/upload"
            return outcome

        # Resource gate + dataset verification happen before start().
        gate = check_gpu_gate(
            self.config.gpu_min_free_vram_mb,
            self.config.gpu_max_util_percent,
            required=self.config.gpu_required,
        )
        self._emit(outcome, "gpu_gate", {"passed": gate.passed, "reason": gate.reason})
        if not gate.passed:
            outcome.error_category = "GPU_GATE_FAILED"
            outcome.error_message = gate.reason
            await self._fail(job_id, claim.claim_token, "GPU_GATE_FAILED", gate.reason, outcome)
            return outcome

        dataset = verify_dataset(
            dataset_dir,
            expected_sha256=claim.dataset_sha256,
        )
        self._emit(outcome, "dataset_verify", {"passed": dataset.passed, "reason": dataset.reason})
        if not dataset.passed:
            outcome.error_category = "DATASET_VERIFY_FAILED"
            outcome.error_message = dataset.reason
            await self._fail(job_id, claim.claim_token, "DATASET_VERIFY_FAILED", dataset.reason, outcome)
            return outcome

        start_req = TrainingStartRequest(
            worker_id=self.config.worker_id,
            claim_token=claim.claim_token,
            base_model_id=claim.base_model_id,
            base_model_revision=claim.base_model_revision,
            load_verification_ok=True,
            loaded_config=claim.config,
        )
        try:
            started = await self.client.start_training_job(job_id, start_req)
            self._emit(outcome, "started", {"status": started.status})
        except Exception as exc:  # noqa: BLE001 - surface any cloud error as a fail
            outcome.error_category = "START_FAILED"
            outcome.error_message = f"{type(exc).__name__}"
            return outcome

        # Run the trainer and the heartbeat/progress loop concurrently.
        claim_dict = claim.model_dump(mode="json")
        trainer_task = asyncio.create_task(self._run_trainer(claim.config, claim_dict))
        heartbeat_task = asyncio.create_task(
            self._heartbeat_loop(job_id, claim, trainer_task, outcome)
        )

        trainer_result = await trainer_task
        await heartbeat_task

        if not self.config.training_enabled:
            # The injected trainer returned TRAINING_DISABLED; do NOT complete or
            # register any adapter. Report and stop (protocol exercised only).
            outcome.status = "trainer_gated"
            outcome.error_category = trainer_result.error_category or "TRAINING_DISABLED"
            outcome.error_message = trainer_result.stderr.strip()[:512]
            self._emit(outcome, "trainer_gated", {"error_category": outcome.error_category})
            return outcome

        if outcome.cancel_observed:
            await self._fail(job_id, claim.claim_token, "JOB_CANCELLED", "cloud requested cancellation", outcome)
            outcome.status = "cancelled"  # override: cancellation is not a worker failure
            return outcome

        if not trainer_result.ok:
            outcome.error_category = trainer_result.error_category or "TRAINER_FAILED"
            outcome.error_message = (trainer_result.stderr or trainer_result.stdout or "")[:2048]
            await self._fail(
                job_id, claim.claim_token, outcome.error_category, outcome.error_message or "trainer failed", outcome
            )
            return outcome

        # Compute adapter metadata from the output directory.
        sha256, size = await self._adapter_metadata(trainer_result.adapter_dir)
        if sha256 is None:
            outcome.error_category = "ADAPTER_NOT_FOUND"
            await self._fail(job_id, claim.claim_token, "ADAPTER_NOT_FOUND", "adapter output missing", outcome)
            return outcome

        try:
            register_req = AdapterRegisterRequest(
                worker_id=self.config.worker_id,
                claim_token=claim.claim_token,
                adapter_sha256=sha256,
                adapter_size_bytes=size,
                adapter_type="lora",
                storage_location=self._adapter_storage_location(trainer_result.adapter_dir),
                base_model_id=claim.base_model_id,
                base_model_revision=claim.base_model_revision,
                dataset_version=claim.dataset_version,
                verification_status="pending",
            )
            artifact = await self.client.register_training_adapter(job_id, register_req)
            self._emit(outcome, "adapter_registered", {"artifact_id": artifact.artifact_id})
        except Exception as exc:  # noqa: BLE001
            outcome.error_category = "ADAPTER_REGISTER_FAILED"
            outcome.error_message = f"{type(exc).__name__}"
            await self._fail(job_id, claim.claim_token, outcome.error_category, outcome.error_message, outcome)
            return outcome

        complete_req = TrainingCompleteRequest(
            worker_id=self.config.worker_id,
            claim_token=claim.claim_token,
            current_step=trainer_result.metrics.get("step", outcome.final_step),
            total_steps=int(claim.config.get("max_steps") or 0) or None,
            training_loss=trainer_result.metrics.get("loss"),
            final_metrics=trainer_result.metrics,
            adapter_sha256=sha256,
            adapter_size_bytes=size,
            adapter_type="lora",
        )
        try:
            completed = await self.client.complete_training_job(job_id, complete_req)
            self._emit(outcome, "completed", {"status": completed.status})
        except Exception as exc:  # noqa: BLE001
            outcome.error_category = "COMPLETE_FAILED"
            outcome.error_message = f"{type(exc).__name__}"
            return outcome

        outcome.status = "succeeded"
        outcome.adapter_sha256 = sha256
        outcome.adapter_size_bytes = size
        outcome.final_step = trainer_result.metrics.get("step", outcome.final_step)
        return outcome

    # ------------------------------------------------------------- heartbeat

    async def _heartbeat_loop(
        self,
        job_id: str,
        claim: TrainingJobClaim,
        trainer_task: asyncio.Task,
        outcome: JobOutcome,
    ) -> None:
        interval = claim.heartbeat_interval_seconds or self.config.heartbeat_interval_seconds
        while True:
            # Wait for EITHER the trainer to finish OR one reporting interval to
            # elapse — whichever comes first — so short runs don't over-report and
            # cancellation is detected promptly.
            done, _ = await asyncio.wait([trainer_task], timeout=interval)
            if trainer_task in done:
                return
            progress_req = TrainingProgressRequest(
                worker_id=self.config.worker_id,
                claim_token=claim.claim_token,
                current_step=outcome.final_step,
                current_status=outcome.last_progress_status,
            )
            try:
                resp = await self.client.report_training_progress(job_id, progress_req)
                outcome.last_progress_status = resp.status.value
                self._emit(outcome, "progress", {"status": resp.status.value})
                if resp.cancel_requested or resp.status.value == "cancelled":
                    outcome.cancel_observed = True
                    trainer_task.cancel()
                    return
            except Exception as exc:  # noqa: BLE001
                self._emit(outcome, "progress_error", {"error": type(exc).__name__})

    # ------------------------------------------------------------------ misc

    async def _adapter_metadata(self, adapter_dir: Path | None) -> tuple[str | None, int | None]:
        if adapter_dir is None or not adapter_dir.is_dir():
            return None, None
        files = sorted(p for p in adapter_dir.rglob("*") if p.is_file())
        if not files:
            return None, None
        digest = hashlib.sha256()
        total = 0
        for path in files:
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(chunk)
                    total += len(chunk)
        return digest.hexdigest(), total

    def _adapter_storage_location(self, adapter_dir: Path | None) -> str:
        if adapter_dir is None:
            return ""
        return adapter_dir.resolve().as_posix()

    async def _fail(
        self,
        job_id: str,
        claim_token: str,
        category: str,
        message: str,
        outcome: JobOutcome,
    ) -> None:
        outcome.status = "failed"
        outcome.error_category = category
        outcome.error_message = message
        self._emit(outcome, "fail", {"error_category": category})
        try:
            req = TrainingFailRequest(
                worker_id=self.config.worker_id,
                claim_token=claim_token,
                error_category=category[:64],
                error_message=message[:2048],
            )
            await self.client.fail_training_job(job_id, req)
        except Exception as exc:  # noqa: BLE001
            self._emit(outcome, "fail_error", {"error": type(exc).__name__})

    @staticmethod
    def _emit(outcome: JobOutcome, event: str, payload: dict) -> None:
        outcome.events.append(event)
        record = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **payload}
        print(json.dumps(record, ensure_ascii=False, default=str))
