"""Controlled scoped-claim evaluation executor for the Windows RTX 5090 node.

Runs the full authorized evaluation flow exactly once against the deployed
Cloud contract:

  1. discover the authorized batch (read-only)
  2. validate batch identity and execution parameters
  3. activate the batch (idempotent)
  4. claim exactly one job with a server-side batch-scoped claim
  5. validate the claimed job identity
  6. run real GGUF inference via the loopback service
  7. submit complete
  8. report

This script does NOT acquire the heartbeat single-instance lock. It registers
the worker once (status ONLINE) solely to obtain the per-worker credential that
the scoped claim/complete/fail endpoints require, and never issues an unscoped
claim.
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from pathlib import Path

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudWorkerError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import load_config, read_token
from apps.local_model_worker.runtime import (
    LocalInferenceClient,
    LocalInferenceInvalidResult,
    LocalInferenceUnavailable,
)
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobResult,
)
from packages.schemas.worker import (
    WorkerCapability,
    WorkerRegisterRequest,
    WorkerStatus,
)

DEFAULT_CONFIG = Path("D:/inaba-local-model/worker/local_worker.config.json")
DEFAULT_BATCH_ID = "batch-98506e484ad3"
DEFAULT_CASE_ID = "c09"
KNOWN_EVAL_RUN_ID = "263f4a26-4f09-4c91-8826-26306fede432"
KNOWN_MODEL_ID = "Qwen/Qwen3.5-9B"
KNOWN_CARD_ID = "card-7a2aa71e024b"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--batch-id", default=DEFAULT_BATCH_ID)
    parser.add_argument("--case-id", default=DEFAULT_CASE_ID)
    parser.add_argument("--mode", choices=["raw_model", "full_dialogue"], default="raw_model", help="Evaluation mode to validate (raw_model or full_dialogue).")
    return parser


def _emit(stage: str, payload: dict) -> None:
    print(json.dumps({"stage": stage, **payload}, ensure_ascii=True), flush=True)


class ScopedEvalAbort(RuntimeError):
    """Raised when a critical identity/parameter mismatch requires a safe stop."""


class FullDialogueContextMissing(ScopedEvalAbort):
    """Raised when a full_dialogue job lacks the character context it requires."""


async def _fail_claim(cloud: WorkerCloudClient, config, claim: InferenceJobClaim, code: InferenceErrorCode, message: str) -> None:
    request = InferenceJobFailRequest(
        worker_id=config.worker_id,
        claim_token=claim.claim_token,
        error_code=code,
        error_message=message,
    )
    await cloud.fail_inference_job(str(claim.id), request)


async def run(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as exc:
        _emit("config", {"status": "CONFIG_ERROR", "detail": str(exc)})
        return 2

    env_file = args.config if args.config.suffix.lower() != ".json" else Path(".env.worker")
    try:
        token = read_token(config.worker_token_file, env_file=env_file)
    except ValueError as exc:
        _emit("token", {"status": str(exc)})
        return 2
    if not config.cloud_base_url:
        _emit("config", {"status": "CLOUD_BASE_URL_REQUIRED"})
        return 2

    cloud = WorkerCloudClient(config, token)
    inference = LocalInferenceClient(config)
    cloud_worker: WorkerCloudClient | None = None
    try:
        # 0. Obtain the per-worker credential required for scoped lease ops.
        #    Discovery/activation use the shared service token; claim/complete/fail
        #    require the per-worker credential issued at registration.
        registration = await cloud.register(
            WorkerRegisterRequest(
                worker_id=config.worker_id,
                status=WorkerStatus.ONLINE,
                capabilities=[WorkerCapability.LLM_INFERENCE],
                gpu_name="NVIDIA GeForce RTX 5090",
                gpu_count=1,
                vram_total_mb=32607,
                vram_free_mb=13532,
                loaded_model=config.local_model_source,
                model_version=config.local_model_revision,
                model_alias=config.local_model_alias,
            )
        )
        worker_token = registration.worker_token
        if not worker_token:
            _emit("register", {"status": "NO_WORKER_CREDENTIAL"})
            return 1
        cloud_worker = WorkerCloudClient(config, worker_token)
        _emit("register", {"status": "WORKER_CREDENTIAL_OBTAINED"})

        # 1. Discover the authorized batch. An already-activated batch drops out
        #    of the listing (status becomes "running"), so treat absence as
        #    "already activated" rather than fatal: validation below falls back
        #    to the verified constants and the scoped claim is the source of truth.
        batches = await cloud.list_eval_batches(config.worker_id)
        batch = next((b for b in batches if b.batch_id == args.batch_id), None)
        if batch is None:
            _emit("discovery", {
                "status": "NOT_LISTED_ASSUME_ALREADY_ACTIVATED",
                "batch_id": args.batch_id,
                "available": [b.batch_id for b in batches],
            })
        else:
            _emit("discovery", {
                "status": "FOUND",
                "batch_id": batch.batch_id,
                "eval_run_id": batch.eval_run_id,
                "target_worker_id": batch.target_worker_id,
                "model_id": batch.model_id,
                "case_ids": batch.case_ids,
                "eval_type": batch.eval_type.value,
                "eval_mode": batch.eval_mode.value,
                "authorization_status": batch.authorization_status,
                "status": batch.status,
                "execution_parameters": batch.execution_parameters,
            })

        # 2. Validate batch identity + parameters (only when still listed).
        if batch is not None:
            problems = []
            if batch.target_worker_id != config.worker_id:
                problems.append("target_worker_id mismatch")
            if batch.authorization_status != "authorized":
                problems.append("batch not authorized")
            if args.case_id not in batch.case_ids:
                problems.append("case_id not in batch")
            if batch.eval_mode.value != args.mode:
                problems.append(f"eval_mode not {args.mode}")
            if batch.model_id != KNOWN_MODEL_ID:
                problems.append("model_id mismatch")
            params = batch.execution_parameters or {}
            if int(params.get("max_tokens", 0) or 0) > 512:
                problems.append("max_tokens > 512")
            if int(params.get("max_retries", 0) or 0) != 0:
                problems.append("max_retries != 0")
            if int(params.get("queue_ttl_seconds", 0) or 0) < 900:
                problems.append("queue_ttl_seconds < 900")
            if int(params.get("execution_timeout_seconds", 0) or 0) > 150:
                problems.append("execution_timeout_seconds > 150")
            if problems:
                _emit("validate", {"status": "BATCH_VALIDATION_FAILED", "problems": problems})
                return 1
            _emit("validate", {"status": "BATCH_OK"})

        # 3. Activate the batch (idempotent). Tolerate an "already activated"
        #    response and fall through: the scoped claim below is the single
        #    source of truth for whether a job is actually available.
        activation = None
        try:
            activation = await cloud.activate_eval_batch(args.batch_id, config.worker_id)
            _emit("activate", {
                "status": activation.status,
                "batch_id": activation.batch_id,
                "eval_run_id": activation.eval_run_id,
                "jobs": [
                    {"job_id": str(j.job_id), "case_id": j.case_id, "status": j.status, "expires_at": j.expires_at.isoformat()}
                    for j in activation.jobs
                ],
            })
        except CloudWorkerError as exc:
            _emit("activate", {"status": "ACTIVATE_ERROR_OR_ALREADY_ACTIVATED", "error_type": type(exc).__name__})

        # 3a. Short-circuit when every job is already terminal (EXPIRED/FAILED/
        #     SUCCEEDED): no claim will ever land, so skip the 300s retry loop
        #     and surface the terminal states for a cloud-side re-advance.
        if activation is not None and activation.jobs and all(
            j.status in {"SUCCEEDED", "FAILED", "EXPIRED"} for j in activation.jobs
        ):
            _emit("claim", {
                "status": "NO_JOB_AVAILABLE_JOBS_TERMINAL",
                "batch_id": args.batch_id,
                "job_states": [{"job_id": str(j.job_id), "case_id": j.case_id, "status": j.status} for j in activation.jobs],
            })
            return 1

        # 4. Server-side scoped claim (per-worker credential). Retry across a
        #    prior lease's short expiry window so a re-run after a partial
        #    attempt still lands the single queued job.
        claim = None
        deadline = time.monotonic() + 300
        while claim is None and time.monotonic() < deadline:
            claim = await cloud_worker.claim_inference_job(config.worker_id, wait_seconds=15, batch_id=args.batch_id)
            if claim is None:
                _emit("claim", {"status": "RETRYING", "batch_id": args.batch_id})
                await asyncio.sleep(5)
        if claim is None:
            _emit("claim", {"status": "NO_JOB_AVAILABLE", "batch_id": args.batch_id})
            return 1
        system_messages = [m for m in claim.payload.messages if m.get("role") == "system" and (m.get("content") or "").strip()]
        user_messages = [m for m in claim.payload.messages if m.get("role") == "user"]
        _emit("claim", {
            "status": "CLAIMED",
            "job_id": str(claim.id),
            "batch_id": claim.batch_id,
            "worker_id": claim.worker_id,
            "lease_expires_at": claim.lease_expires_at.isoformat(),
            "model_alias": claim.model_alias,
            "model_version_requirement": claim.model_version_requirement,
            "job_type": claim.payload.job_type,
            "eval_run_id": claim.payload.eval_run_id,
            "eval_case_id": claim.payload.eval_case_id,
            "evaluation_mode": claim.payload.evaluation_mode,
            "requested_model": claim.payload.requested_model,
            "max_tokens": claim.payload.max_tokens,
            "execution_timeout_seconds": claim.payload.execution_timeout_seconds,
            "queue_ttl_seconds": claim.payload.queue_ttl_seconds,
            "character_card_id": claim.payload.character_card_id,
            "message_count": len(claim.payload.messages),
            "system_context_present": bool(system_messages),
            "system_context_chars": sum(len(m.get("content") or "") for m in system_messages),
            "system_context_sha256": hashlib.sha256("\n".join(m.get("content") or "" for m in system_messages).encode("utf-8")).hexdigest()[:16] if system_messages else None,
            "user_message": user_messages[-1].get("content") if user_messages else None,
        })

        # 5. Validate claimed job identity before any inference.
        expected_eval_run_id = batch.eval_run_id if batch is not None else KNOWN_EVAL_RUN_ID
        expected_model_id = batch.model_id if batch is not None else KNOWN_MODEL_ID
        expected_character_card_id = None
        if args.mode == "full_dialogue":
            expected_character_card_id = (batch.execution_parameters or {}).get("character_card_id") if batch is not None else KNOWN_CARD_ID
        try:
            _validate_claim(
                claim, config, args.batch_id, expected_eval_run_id, expected_model_id, args.case_id,
                args.mode, expected_character_card_id,
            )
        except FullDialogueContextMissing as exc:
            await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.INVALID_RESULT, str(exc))
            _emit("claim_validate", {"status": "FULL_DIALOGUE_CONTEXT_MISSING", "detail": str(exc)})
            _emit("final", {"result": "BLOCKED_FULL_DIALOGUE_CONTEXT_MISSING", "job_id": str(claim.id), "batch_id": args.batch_id})
            return 3
        except ScopedEvalAbort as exc:
            await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.MODEL_MISMATCH, str(exc))
            _emit("claim_validate", {"status": "MISMATCH", "detail": str(exc)})
            return 1
        _emit("claim_validate", {"status": "CLAIM_OK"})

        # 6. Real GGUF inference.
        try:
            result_data = await inference.generate(
                claim.payload.messages,
                config.local_model_alias,
                claim.payload.response_schema,
            )
        except LocalInferenceUnavailable as exc:
            await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.MODEL_UNAVAILABLE, "Local inference service is unavailable")
            _emit("inference", {"status": "MODEL_UNAVAILABLE"})
            return 1
        except LocalInferenceInvalidResult as exc:
            await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.INVALID_RESULT, "Local inference output did not match the structured response contract")
            _emit("inference", {"status": "INVALID_RESULT"})
            return 1

        _emit("inference", {
            "status": "SUCCESS",
            "model_id": result_data.get("model_id"),
            "latency_ms": result_data.get("latency_ms"),
            "finish_reason": result_data.get("finish_reason"),
            "prompt_tokens": result_data.get("prompt_tokens"),
            "completion_tokens": result_data.get("completion_tokens"),
            "total_tokens": result_data.get("total_tokens"),
            "structured_output": result_data.get("structured_output"),
        })

        # 7. Submit complete.
        result = InferenceJobResult(
            structured_output=result_data.get("structured_output", {}),
            finish_reason=result_data.get("finish_reason"),
            prompt_tokens=result_data.get("prompt_tokens"),
            completion_tokens=result_data.get("completion_tokens"),
            total_tokens=result_data.get("total_tokens"),
            inference_ms=result_data.get("latency_ms"),
            model=config.local_model_source,
            model_version=config.local_model_revision,
            engine="llama_cpp",
            fallback_used=False,
        )
        complete_request = InferenceJobCompleteRequest(
            worker_id=config.worker_id,
            claim_token=claim.claim_token,
            result=result,
        )
        info = await cloud_worker.complete_inference_job(str(claim.id), complete_request)
        _emit("complete", {
            "status": "SUBMITTED",
            "job_id": str(info.id),
            "cloud_status": info.status.value,
            "error_code": info.error_code.value if info.error_code else None,
        })
        _emit("final", {"result": "SUCCEEDED", "job_id": str(claim.id), "batch_id": args.batch_id})
        return 0
    except CloudAuthenticationError:
        _emit("final", {"result": "WORKER_AUTHENTICATION_FAILED"})
        return 2
    except CloudWorkerError as exc:
        _emit("final", {"result": "CLOUD_WORKER_API_UNAVAILABLE", "error_type": type(exc).__name__})
        return 1
    finally:
        await inference.aclose()
        if cloud_worker is not None:
            await cloud_worker.aclose()
        await cloud.aclose()


def _validate_claim(
    claim: InferenceJobClaim,
    config,
    batch_id: str,
    eval_run_id: str,
    model_id: str,
    case_id: str,
    mode: str = "raw_model",
    expected_character_card_id: str | None = None,
) -> None:
    if claim.worker_id != config.worker_id:
        raise ScopedEvalAbort("claim worker_id mismatch")
    if claim.batch_id and claim.batch_id != batch_id:
        raise ScopedEvalAbort("claim batch_id mismatch")
    if claim.payload.job_type != "local_inference":
        raise ScopedEvalAbort("claim job_type mismatch")
    if claim.payload.eval_run_id != eval_run_id:
        raise ScopedEvalAbort("claim eval_run_id mismatch")
    if claim.payload.eval_case_id != case_id:
        raise ScopedEvalAbort("claim eval_case_id mismatch")
    if claim.payload.evaluation_mode != mode:
        raise ScopedEvalAbort(f"claim evaluation_mode mismatch (expected {mode}, got {claim.payload.evaluation_mode})")
    if mode == "full_dialogue":
        if not claim.payload.character_card_id:
            raise FullDialogueContextMissing("full_dialogue claim missing character_card_id")
        if expected_character_card_id and claim.payload.character_card_id != expected_character_card_id:
            raise ScopedEvalAbort(
                f"claim character_card_id mismatch (expected {expected_character_card_id}, got {claim.payload.character_card_id})"
            )
        if not any(m.get("role") == "system" and (m.get("content") or "").strip() for m in claim.payload.messages):
            raise FullDialogueContextMissing("full_dialogue claim missing system character context")
    if claim.payload.requested_model and claim.payload.requested_model != model_id:
        raise ScopedEvalAbort("claim requested_model mismatch")
    if claim.model_alias and claim.model_alias != config.local_model_alias:
        raise ScopedEvalAbort("claim model_alias mismatch")
    if claim.payload.max_tokens is not None and claim.payload.max_tokens > 512:
        raise ScopedEvalAbort("claim max_tokens exceeds 512")
    if claim.payload.execution_timeout_seconds is not None and claim.payload.execution_timeout_seconds > 150:
        raise ScopedEvalAbort("claim execution_timeout_seconds exceeds 150")


def main() -> int:
    args = _parser().parse_args()
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
