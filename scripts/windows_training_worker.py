"""Windows training worker entrypoint (T09-25D-2).

This is the production-facing CLI. It is **safe by default**: without explicit
flags it performs only offline contract verification and exits without claiming
or training anything.

Modes:
    (default)                offline contract + schema self-check, no network
    --probe-contract         live endpoint existence probe (auth-gated, read-only)
    --claim-job <uuid>       explicitly claim ONE specific job and drive the
                             lifecycle. HARD-GATED: requires --training-enabled
                             (training_enabled=True); otherwise it refuses
                             BEFORE any register/claim/start network call.

Every real action is additionally gated by ``INABA_TRAINING_ENABLED`` /
``training_enabled=False`` default. With training disabled the CLI never calls
``register_training_worker()`` (so it never declares ``model.training.qlora``)
and never claims a production TrainingJob.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from apps.local_model_worker.client import CloudAuthenticationError, CloudUnavailableError  # noqa: E402
from apps.local_model_worker.config import load_config, read_token, token_source  # noqa: E402
from apps.local_model_worker.training_client import (  # noqa: E402
    TrainingWorkerCloudClient,
    preview_training_api_urls,
)
from apps.local_model_worker.training_config import load_training_config  # noqa: E402
from apps.local_model_worker.training_worker import TrainingWorker  # noqa: E402
from apps.local_model_worker.worker_capabilities import CapabilityStateError  # noqa: E402
from apps.gpu_worker.worker_token import WorkerTokenStore  # noqa: E402
from packages.schemas.training import TrainingJobClaim  # noqa: E402


def _contract_self_check() -> dict:
    """Offline round-trip of every worker-facing schema (no network)."""
    results = {}
    from packages.schemas.training import (  # local import keeps this cheap
        AdapterRegisterRequest,
        TrainingCompleteRequest,
        TrainingFailRequest,
        TrainingJobRead,
        TrainingProgressRequest,
        TrainingStartRequest,
    )

    checks = {
        "TrainingStartRequest": TrainingStartRequest(
            worker_id="windows-rtx5090-01",
            claim_token="t" * 64,
            base_model_id="Qwen/Qwen3.5-9B",
            load_verification_ok=True,
        ),
        "TrainingProgressRequest": TrainingProgressRequest(
            worker_id="windows-rtx5090-01",
            claim_token="t" * 64,
            current_step=0,
        ),
        "TrainingCompleteRequest": TrainingCompleteRequest(
            worker_id="windows-rtx5090-01",
            claim_token="t" * 64,
            current_step=10,
            adapter_sha256="a" * 64,
            adapter_size_bytes=1024,
        ),
        "TrainingFailRequest": TrainingFailRequest(
            worker_id="windows-rtx5090-01",
            claim_token="t" * 64,
            error_category="TEST",
            error_message="offline self-check",
        ),
        "AdapterRegisterRequest": AdapterRegisterRequest(
            worker_id="windows-rtx5090-01",
            claim_token="t" * 64,
            adapter_sha256="a" * 64,
            adapter_size_bytes=1024,
            storage_location="/tmp/adapter",
            base_model_id="Qwen/Qwen3.5-9B",
        ),
    }
    for name, obj in checks.items():
        try:
            obj.model_dump(mode="json")
            results[name] = "OK"
        except Exception as exc:  # noqa: BLE001
            results[name] = f"FAIL:{type(exc).__name__}:{exc}"

    # Claim round-trip.
    try:
        TrainingJobClaim.model_validate(
            {
                "job_id": "00000000-0000-0000-0000-000000000001",
                "worker_id": "windows-rtx5090-01",
                "claim_token": "t" * 64,
                "lease_expires_at": "2026-01-01T00:00:00+00:00",
                "dataset_id": "dataset-x",
                "base_model_id": "Qwen/Qwen3.5-9B",
                "training_method": "qlora",
                "output_model_name": "adapter-x",
                "config": {"max_steps": 10},
                "heartbeat_interval_seconds": 30,
            }
        )
        results["TrainingJobClaim"] = "OK"
    except Exception as exc:  # noqa: BLE001
        results["TrainingJobClaim"] = f"FAIL:{type(exc).__name__}:{exc}"
    return results


async def _probe_contract(client: TrainingWorkerCloudClient, worker_id: str) -> dict:
    """Read-only live probe of the two list/claim routes (auth-gated)."""
    out: dict = {"jobs": "not_probed", "claim": "not_probed"}
    try:
        jobs = await client.list_training_jobs(worker_id)
        out["jobs"] = {"status": "OK", "count": len(jobs)}
    except CloudAuthenticationError:
        out["jobs"] = {"status": "AUTH_REQUIRED"}
    except CloudUnavailableError as exc:
        out["jobs"] = {"status": "UNAVAILABLE", "detail": str(exc)}
    except Exception as exc:  # noqa: BLE001
        out["jobs"] = {"status": "ERROR", "detail": type(exc).__name__}

    # Never claim during a probe.
    out["claim"] = {"status": "SKIPPED", "detail": "claim is never attempted by --probe-contract"}
    return out


async def _run(args: argparse.Namespace) -> int:
    worker_config_path = Path(args.worker_config) if args.worker_config else None
    training_config_path = Path(args.training_config) if args.training_config else None

    # Seed training config with the base worker config (worker_id, cloud_base_url).
    base: dict = {}
    worker_config = None
    if worker_config_path is not None and worker_config_path.exists():
        worker_config = load_config(worker_config_path)
        base = {
            "worker_id": worker_config.worker_id,
            "cloud_base_url": worker_config.cloud_base_url,
        }
    config = load_training_config(training_config_path, base=base)

    token = None
    token_origin = "none"
    if worker_config is not None:
        token_origin = token_source(worker_config.worker_token_file)
        try:
            token = read_token(worker_config.worker_token_file)
        except ValueError:
            token = None

    print(
        json.dumps(
            {
                "mode": args.mode,
                "worker_id": config.worker_id,
                "cloud_base_url": config.cloud_base_url,
                "training_enabled": config.training_enabled,
                "token_source": token_origin,
                "training_root": str(config.training_root),
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    # Contract preview + self-check are always run (offline, side-effect free).
    print(json.dumps({"api_preview": preview_training_api_urls(config.cloud_base_url, config.worker_id)}, ensure_ascii=False))
    print(json.dumps({"contract_self_check": _contract_self_check()}, ensure_ascii=False, indent=2))

    if args.mode == "verify-contract":
        return 0

    # claim-job is a state-mutating flow (register capability -> claim -> start
    # -> train -> adapter -> complete). It is HARD-GATED on the explicit training
    # opt-in: when training_enabled is False we must NOT register the worker,
    # declare model.training.qlora, claim, start, or upload anything.
    if args.mode == "claim-job" and not config.training_enabled:
        print(
            json.dumps(
                {
                    "status": "TRAINING_GATE_CLOSED",
                    "detail": (
                        "training_enabled=False; refusing register_training_worker(), "
                        "claim, start, and upload"
                    ),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1

    if not token:
        print(json.dumps({"status": "NO_TOKEN", "detail": "worker token unavailable for live mode"}))
        return 1

    client = TrainingWorkerCloudClient.from_values(
        worker_id=config.worker_id,
        cloud_base_url=config.cloud_base_url,
        token=token,
    )
    try:
        if args.mode == "probe-contract":
            print(json.dumps(await _probe_contract(client, config.worker_id), ensure_ascii=False, indent=2))
            return 0

        if args.mode == "claim-job":
            if not args.job_id:
                print(json.dumps({"status": "MISSING_JOB_ID"}))
                return 1
            # R7 lifecycle: prefer the per-worker token persisted by the
            # heartbeat (sole registrant). Claim/start/progress/complete/fail/
            # adapter all use the per-worker token, never the service token.
            # Fall back to self-registration only when no persisted token
            # exists (legacy R5 path, still gated on the training capability).
            worker_token = WorkerTokenStore().read()
            if worker_token is None:
                try:
                    registration = await client.register_training_worker(worker_id=config.worker_id)
                except CapabilityStateError as exc:
                    print(
                        json.dumps(
                            {
                                "status": "TRAINING_CAPABILITY_NOT_ENABLED",
                                "detail": str(exc),
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
                    return 1
                if not registration.worker_token:
                    print(json.dumps({"status": "NO_WORKER_CREDENTIAL"}))
                    return 1
                worker_token = registration.worker_token
            await client.aclose()
            client = TrainingWorkerCloudClient.from_values(
                worker_id=config.worker_id,
                cloud_base_url=config.cloud_base_url,
                token=worker_token,
            )
            claim = await client.claim_training_job(config.worker_id, args.job_id)
            if claim is None:
                print(json.dumps({"status": "NO_JOB_AVAILABLE"}))
                return 0
            if str(claim.job_id) != args.job_id:
                print(
                    json.dumps(
                        {
                            "status": "CLAIM_MISMATCH",
                            "expected_job_id": args.job_id,
                            "claimed_job_id": str(claim.job_id),
                        }
                    )
                )
                return 1
            worker = TrainingWorker(config, client)
            dataset_dir = config.dataset_dir
            outcome = await worker.run_job(claim, dataset_dir=dataset_dir)
            print(json.dumps({"outcome": outcome.__dict__}, ensure_ascii=False, indent=2))
            return 0 if outcome.status == "succeeded" else 2
    finally:
        await client.aclose()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Windows QLoRA training worker (T09-25D)")
    parser.add_argument("--mode", choices=["verify-contract", "probe-contract", "claim-job"], default="verify-contract")
    parser.add_argument("--worker-config", help="path to local_worker.config.json")
    parser.add_argument("--training-config", help="path to training config JSON")
    parser.add_argument("--job-id", help="exact job UUID allowed to be claimed")
    parser.add_argument("--training-enabled", action="store_true", help="override: allow real training execution")
    args = parser.parse_args()

    # Training-enabled override must also be reflected in config loading.
    if args.training_enabled:
        import os

        os.environ["INABA_TRAINING_ENABLED"] = "true"

    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
