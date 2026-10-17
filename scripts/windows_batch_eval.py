"""Batch baseline evaluation executor for the Windows RTX 5090 node (T09-24D-4B).

Extends the single-job `windows_scoped_eval.py` building blocks into a bounded,
resumable, multi-batch wave executor:

  * loads a trusted execution manifest (batch whitelist + order)
  * cross-verifies the manifest against live Worker API discovery (read-only)
  * activates exactly one batch at a time (just-in-time)
  * scoped-claims each job of the batch with the per-worker credential
  * runs real GGUF inference on the RTX 5090 loopback service
  * submits complete/fail per job
  * persists progress and resumes from the first unfinished batch
  * enforces max_batches / max_jobs / max_runtime bounds
  * supports a read-only --dry-run (no register/activate/claim/complete)

It never acquires the heartbeat single-instance lock and never issues an
unscoped claim, so it coordinates safely with the persistent heartbeat-only
worker (which stays claim=NONE).
"""

import argparse
import asyncio
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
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
from packages.schemas.eval_batch import EvalBatchRead
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobResult,
)
from packages.schemas.worker import (
    WorkerCapability,
    WorkerRegisterRequest,
    WorkerStatus,
)
from scripts.windows_scoped_eval import (
    FullDialogueContextMissing,
    ScopedEvalAbort,
    _emit,
    _fail_claim,
    _validate_claim,
)

DEFAULT_CONFIG = Path("D:/inaba-local-model/worker/local_worker.config.json")
DEFAULT_MANIFEST = Path("D:/AIGC/wmtewi/T09-24D-4_BASELINE_EXECUTION_MANIFEST.json")
DEFAULT_PROGRESS = Path("D:/inaba-local-model/worker/batch_eval_progress.json")
KNOWN_MODEL_ID = "Qwen/Qwen3.5-9B"
KNOWN_CARD_ID = "card-7a2aa71e024b"
EXPECTED_DATASET_ID = "dataset-6cb4f5d6b7bf"

TERMINAL_JOB_STATUSES = {"SUCCEEDED", "FAILED", "EXPIRED"}
ACTIONABLE_JOB_STATUSES = {"QUEUED", "CLAIMED", "RUNNING"}


class BatchEvalAbort(RuntimeError):
    """Raised when a wave must stop for a safe/administrative reason."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Trusted execution manifest JSON (batch whitelist + order).")
    parser.add_argument("--batch-whitelist", default="", help="Optional comma-separated batch_id subset (must be within the manifest).")
    parser.add_argument("--max-batches", type=int, default=2)
    parser.add_argument("--max-jobs", type=int, default=4)
    parser.add_argument("--max-runtime-seconds", type=int, default=0, help="Overall wave budget in seconds; 0 means unbounded.")
    parser.add_argument("--progress", type=Path, default=DEFAULT_PROGRESS)
    parser.add_argument("--dry-run", action="store_true", help="Read-only verification and plan; no register/activate/claim/complete.")
    parser.add_argument("--no-resume", action="store_true", help="Ignore any prior progress file and start from the first batch.")
    return parser


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def load_manifest(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BatchEvalAbort(f"manifest unreadable: {exc}") from exc
    if data.get("manifest_format") != "baseline-execution-v1":
        raise BatchEvalAbort("manifest format mismatch")
    batches = data.get("batches")
    if not isinstance(batches, list) or not batches:
        raise BatchEvalAbort("manifest has no batches")
    return data


def manifest_whitelist(manifest: dict, explicit: str) -> list[dict]:
    entries = manifest["batches"]
    if explicit:
        wanted = {item.strip() for item in explicit.split(",") if item.strip()}
        unknown = wanted - {e["batch_id"] for e in entries}
        if unknown:
            raise BatchEvalAbort(f"whitelist batch_ids not in manifest: {sorted(unknown)}")
        entries = [e for e in entries if e["batch_id"] in wanted]
    return entries


def load_progress(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_progress(path: Path, progress: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(progress, ensure_ascii=True, indent=2), encoding="utf-8")


def _expected_character_card(batch: EvalBatchRead) -> str | None:
    return (batch.execution_parameters or {}).get("character_card_id")


async def register_online(cloud: WorkerCloudClient, config) -> WorkerCloudClient:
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
        raise BatchEvalAbort("register returned no worker credential")
    return WorkerCloudClient(config, worker_token)


async def discover_batches(cloud: WorkerCloudClient, config) -> dict[str, EvalBatchRead]:
    batches = await cloud.list_eval_batches(config.worker_id)
    return {b.batch_id: b for b in batches}


def verify_manifest_vs_discovery(manifest: dict, discovered: dict[str, EvalBatchRead], config) -> list[str]:
    problems = []
    for entry in manifest["batches"]:
        batch = discovered.get(entry["batch_id"])
        if batch is None:
            # A manifest batch absent from live discovery has already been
            # consumed (executed + scored) and dropped out of the PREPARED
            # listing. This is expected across waves, not a verification failure.
            continue
        if batch.target_worker_id != config.worker_id:
            problems.append(f"{entry['batch_id']}: target_worker_id mismatch")
        if batch.model_id != KNOWN_MODEL_ID:
            problems.append(f"{entry['batch_id']}: model_id mismatch")
        if batch.dataset_id != EXPECTED_DATASET_ID:
            problems.append(f"{entry['batch_id']}: dataset_id mismatch")
        if batch.eval_mode.value != entry["eval_mode"]:
            problems.append(f"{entry['batch_id']}: eval_mode mismatch")
        if sorted(batch.case_ids) != sorted(entry["case_ids"]):
            problems.append(f"{entry['batch_id']}: case_ids mismatch")
        if batch.authorization_status != "authorized":
            problems.append(f"{entry['batch_id']}: not authorized")
        if batch.status not in {"prepared", "running", "completed"}:
            problems.append(f"{entry['batch_id']}: unexpected status {batch.status}")
    # Any discovered authorized batch NOT in the manifest is a whitelist breach.
    manifest_ids = {e["batch_id"] for e in manifest["batches"]}
    for batch_id, batch in discovered.items():
        if batch.authorization_status == "authorized" and batch_id not in manifest_ids:
            problems.append(f"{batch_id}: authorized but absent from manifest")
    return problems


def _claim_emit(claim: InferenceJobClaim) -> dict:
    system_messages = [m for m in claim.payload.messages if m.get("role") == "system" and (m.get("content") or "").strip()]
    user_messages = [m for m in claim.payload.messages if m.get("role") == "user"]
    return {
        "job_id": str(claim.id),
        "eval_case_id": claim.payload.eval_case_id,
        "evaluation_mode": claim.payload.evaluation_mode,
        "character_card_id": claim.payload.character_card_id,
        "message_count": len(claim.payload.messages),
        "system_context_present": bool(system_messages),
        "system_context_chars": sum(len(m.get("content") or "") for m in system_messages),
        "system_context_sha256": hashlib.sha256("\n".join(m.get("content") or "" for m in system_messages).encode("utf-8")).hexdigest()[:16] if system_messages else None,
        "user_message": user_messages[-1].get("content") if user_messages else None,
    }


async def run_one_job(cloud_worker: WorkerCloudClient, config, inference: LocalInferenceClient, batch: EvalBatchRead) -> dict:
    """Claim one scoped job in the batch, infer, and complete/fail it."""
    expected_card = _expected_character_card(batch)

    # Scoped claim (bounded retries; the batch was just activated so a queued
    # job should be served quickly).
    claim: InferenceJobClaim | None = None
    for attempt in range(4):
        claim = await cloud_worker.claim_inference_job(config.worker_id, wait_seconds=15, batch_id=batch.batch_id)
        if claim is not None:
            break
        _emit("claim_retry", {"batch_id": batch.batch_id, "attempt": attempt + 1})
    if claim is None:
        return {"status": "NO_JOB_AVAILABLE", "batch_id": batch.batch_id}

    _emit("claim", {"status": "CLAIMED", "batch_id": batch.batch_id, **_claim_emit(claim)})

    # Identity + context validation before any inference.
    try:
        if claim.payload.eval_case_id not in batch.case_ids:
            raise ScopedEvalAbort(f"claim eval_case_id {claim.payload.eval_case_id} not in batch cases {batch.case_ids}")
        _validate_claim(
            claim, config, batch.batch_id, batch.eval_run_id, batch.model_id,
            claim.payload.eval_case_id, batch.eval_mode.value, expected_card,
        )
    except FullDialogueContextMissing as exc:
        await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.INVALID_RESULT, str(exc))
        _emit("claim_validate", {"status": "FULL_DIALOGUE_CONTEXT_MISSING", "detail": str(exc), "batch_id": batch.batch_id})
        return {"status": "BLOCKED_FULL_DIALOGUE_CONTEXT_MISSING", "job_id": str(claim.id), "batch_id": batch.batch_id}
    except ScopedEvalAbort as exc:
        await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.MODEL_MISMATCH, str(exc))
        _emit("claim_validate", {"status": "MISMATCH", "detail": str(exc), "batch_id": batch.batch_id})
        return {"status": "CLAIM_MISMATCH", "job_id": str(claim.id), "batch_id": batch.batch_id}
    _emit("claim_validate", {"status": "CLAIM_OK", "batch_id": batch.batch_id})

    # Real GGUF inference.
    try:
        result_data = await inference.generate(
            claim.payload.messages,
            config.local_model_alias,
            claim.payload.response_schema,
        )
    except LocalInferenceUnavailable:
        await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.MODEL_UNAVAILABLE, "Local inference service is unavailable")
        _emit("inference", {"status": "MODEL_UNAVAILABLE", "batch_id": batch.batch_id})
        return {"status": "MODEL_UNAVAILABLE", "job_id": str(claim.id), "batch_id": batch.batch_id}
    except LocalInferenceInvalidResult:
        await _fail_claim(cloud_worker, config, claim, InferenceErrorCode.INVALID_RESULT, "Local inference output did not match the structured response contract")
        _emit("inference", {"status": "INVALID_RESULT", "batch_id": batch.batch_id})
        return {"status": "INVALID_RESULT", "job_id": str(claim.id), "batch_id": batch.batch_id}

    _emit("inference", {
        "status": "SUCCESS",
        "batch_id": batch.batch_id,
        "model_id": result_data.get("model_id"),
        "latency_ms": result_data.get("latency_ms"),
        "finish_reason": result_data.get("finish_reason"),
        "prompt_tokens": result_data.get("prompt_tokens"),
        "completion_tokens": result_data.get("completion_tokens"),
        "total_tokens": result_data.get("total_tokens"),
        "structured_output": result_data.get("structured_output"),
    })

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
    info = await cloud_worker.complete_inference_job(
        str(claim.id),
        InferenceJobCompleteRequest(worker_id=config.worker_id, claim_token=claim.claim_token, result=result),
    )
    _emit("complete", {
        "status": "SUBMITTED",
        "batch_id": batch.batch_id,
        "job_id": str(info.id),
        "cloud_status": info.status.value,
        "error_code": info.error_code.value if info.error_code else None,
    })
    return {
        "status": "SUCCEEDED",
        "job_id": str(claim.id),
        "case_id": claim.payload.eval_case_id,
        "batch_id": batch.batch_id,
        "latency_ms": result_data.get("latency_ms"),
        "structured_output": result_data.get("structured_output"),
        "prompt_tokens": result_data.get("prompt_tokens"),
        "completion_tokens": result_data.get("completion_tokens"),
    }


async def run_batch(cloud: WorkerCloudClient, cloud_worker: WorkerCloudClient, config, inference: LocalInferenceClient, batch: EvalBatchRead, remaining_jobs: int) -> dict:
    """Activate one batch and run all of its actionable jobs (bounded)."""
    _emit("batch", {"status": "START", "batch_id": batch.batch_id, "eval_type": batch.eval_type.value, "eval_mode": batch.eval_mode.value, "case_ids": batch.case_ids, "max_jobs": batch.max_jobs})

    # GGUF availability gate.
    healthy, model_ids = await inference.health(config.local_model_alias)
    if not healthy:
        raise BatchEvalAbort(f"local GGUF service unavailable (models={model_ids})")

    activation = await cloud.activate_eval_batch(batch.batch_id, config.worker_id)
    jobs = activation.jobs
    _emit("activate", {
        "status": activation.status,
        "batch_id": batch.batch_id,
        "eval_run_id": activation.eval_run_id,
        "jobs": [{"job_id": str(j.job_id), "case_id": j.case_id, "status": j.status} for j in jobs],
    })

    terminal = [j for j in jobs if j.status.upper() in TERMINAL_JOB_STATUSES]
    actionable = [j for j in jobs if j.status.upper() in ACTIONABLE_JOB_STATUSES]
    for j in terminal:
        _emit("job_terminal", {"batch_id": batch.batch_id, "job_id": str(j.job_id), "case_id": j.case_id, "status": j.status})

    to_run = min(len(actionable), remaining_jobs)
    results = []
    for _ in range(to_run):
        job_result = await run_one_job(cloud_worker, config, inference, batch)
        results.append(job_result)
        if job_result.get("status") != "SUCCEEDED":
            # Stop on any non-success (mismatch, blocked, model unavailable).
            break

    # Confirm no pending jobs remain: re-activate (idempotent) and inspect.
    recheck = await cloud.activate_eval_batch(batch.batch_id, config.worker_id)
    remaining = [j for j in recheck.jobs if j.status.upper() in ACTIONABLE_JOB_STATUSES]
    _emit("batch", {
        "status": "DONE",
        "batch_id": batch.batch_id,
        "jobs_attempted": len(results),
        "jobs_remaining_queued": [{"job_id": str(j.job_id), "case_id": j.case_id, "status": j.status} for j in remaining],
    })
    return {"batch_id": batch.batch_id, "results": results, "remaining": remaining}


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

    try:
        manifest = load_manifest(args.manifest)
        entries = manifest_whitelist(manifest, args.batch_whitelist)
    except BatchEvalAbort as exc:
        _emit("manifest", {"status": "BLOCKED_MANIFEST_UNAVAILABLE", "detail": str(exc)})
        return 3

    cloud = WorkerCloudClient(config, token)
    inference = LocalInferenceClient(config)
    cloud_worker: WorkerCloudClient | None = None
    try:
        # Read-only discovery + manifest cross-verification.
        discovered = await discover_batches(cloud, config)
        problems = verify_manifest_vs_discovery(manifest, discovered, config)
        _emit("manifest", {
            "status": "VERIFIED" if not problems else "MISMATCH",
            "baseline_id": manifest.get("baseline_id"),
            "dataset_id": manifest.get("dataset_id"),
            "manifest_batches": len(manifest["batches"]),
            "discovered_authorized": sum(1 for b in discovered.values() if b.authorization_status == "authorized"),
            "selected_batches": [e["batch_id"] for e in entries],
            "problems": problems,
        })
        if problems:
            _emit("final", {"result": "BLOCKED_MANIFEST_VERIFICATION_FAILED"})
            return 3

        # Resume from prior progress.
        progress = {} if args.no_resume else load_progress(args.progress)
        completed_batches = {b["batch_id"] for b in progress.get("completed_batches", [])}

        if args.dry_run:
            plan = []
            for e in entries:
                batch = discovered.get(e["batch_id"])
                if batch is None:
                    plan.append({
                        "batch_id": e["batch_id"],
                        "case_ids": e["case_ids"],
                        "eval_type": e["eval_type"],
                        "eval_mode": e["eval_mode"],
                        "max_jobs": e["max_jobs"],
                        "already_completed": True,
                    })
                    continue
                plan.append({
                    "batch_id": batch.batch_id,
                    "case_ids": batch.case_ids,
                    "eval_type": batch.eval_type.value,
                    "eval_mode": batch.eval_mode.value,
                    "max_jobs": batch.max_jobs,
                    "already_completed": batch.batch_id in completed_batches,
                })
            _emit("dry_run", {"status": "PLAN", "plan": plan, "max_batches": args.max_batches, "max_jobs": args.max_jobs})
            _emit("final", {"result": "DRY_RUN_OK"})
            return 0

        # Obtain per-worker credential for scoped lease operations.
        cloud_worker = await register_online(cloud, config)
        _emit("register", {"status": "WORKER_CREDENTIAL_OBTAINED"})

        wave_started = time.monotonic()
        remaining_batches = args.max_batches
        remaining_jobs = args.max_jobs
        attempted_batches = []
        succeeded_jobs = 0
        failed_jobs = 0
        expired_jobs = 0

        for e in entries:
            if args.max_runtime_seconds and (time.monotonic() - wave_started) >= args.max_runtime_seconds:
                _emit("wave", {"status": "MAX_RUNTIME_REACHED"})
                break
            if remaining_batches <= 0 or remaining_jobs <= 0:
                _emit("wave", {"status": "LIMITS_REACHED"})
                break
            batch = discovered.get(e["batch_id"])
            if batch is None or batch.batch_id in completed_batches:
                _emit("batch", {"status": "SKIP_ALREADY_COMPLETED", "batch_id": e["batch_id"]})
                continue
            if batch.status == "running" or batch.status == "completed":
                _emit("batch", {"status": "SKIP_STATUS", "batch_id": batch.batch_id, "cloud_status": batch.status})
                continue
            if batch.max_jobs > remaining_jobs:
                _emit("batch", {"status": "DEFER_WHOLE_BATCH", "batch_id": batch.batch_id, "max_jobs": batch.max_jobs, "remaining_jobs": remaining_jobs})
                break

            batch_result = await run_batch(cloud, cloud_worker, config, inference, batch, remaining_jobs)
            attempted_batches.append(batch.batch_id)
            for r in batch_result["results"]:
                st = r.get("status")
                if st == "SUCCEEDED":
                    succeeded_jobs += 1
                elif st == "EXPIRED":
                    expired_jobs += 1
                else:
                    failed_jobs += 1
            consumed = len(batch_result["results"])
            remaining_batches -= 1
            remaining_jobs -= consumed

            # Persist progress immediately after each batch.
            progress.setdefault("baseline_id", manifest.get("baseline_id"))
            progress.setdefault("started_at", _now_iso())
            progress.setdefault("completed_batches", [])
            progress["completed_batches"].append({
                "batch_id": batch.batch_id,
                "status": "completed" if not batch_result["remaining"] else "partial",
                "jobs": batch_result["results"],
                "remaining_queued": batch_result["remaining"],
            })
            save_progress(args.progress, progress)

            if batch_result["remaining"]:
                _emit("wave", {"status": "BATCH_PARTIAL_STOP", "batch_id": batch.batch_id, "remaining": batch_result["remaining"]})
                break

        _emit("wave", {
            "status": "COMPLETE",
            "attempted_batches": attempted_batches,
            "succeeded_jobs": succeeded_jobs,
            "failed_jobs": failed_jobs,
            "expired_jobs": expired_jobs,
        })
        _emit("final", {"result": "WAVE_COMPLETE"})
        return 0
    except BatchEvalAbort as exc:
        _emit("final", {"result": "BATCH_EVAL_ABORT", "detail": str(exc)})
        return 1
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


def main() -> int:
    args = _parser().parse_args()
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
