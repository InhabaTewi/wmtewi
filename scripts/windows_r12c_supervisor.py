"""Supervise one local model and explicitly listed R12-C test jobs."""

import argparse
import asyncio
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
from pydantic import BaseModel

from apps.local_model_worker.client import CloudUnavailableError, WorkerCloudClient
from apps.local_model_worker.config import (
    WorkerConfig,
    _require_private_directory,
    _require_private_file,
    read_r12c_credentials,
)
from apps.local_model_worker.r12c_job_journal import ExactJobJournal
from apps.local_model_worker.r12c_model_service import ModelServiceConfig, ModelServiceManager
from apps.local_model_worker.r12c_schemas import R12CWorkerHeartbeatRequest
from apps.local_model_worker.r12c_tunnel import TunnelConfig, TunnelError, TunnelManager
from apps.local_model_worker.runtime import LocalInferenceClient, LocalWorkerRuntime, close_runtime
from packages.schemas.worker import WorkerStatus
from scripts.windows_worker_heartbeat import SingleInstanceLock


class SupervisorConfig(BaseModel):
    worker: WorkerConfig
    model: ModelServiceConfig
    worker_record_id: UUID
    tunnel: TunnelConfig | None = None
    cloud_test_discovery: bool = False

    def validate_binding(self) -> None:
        worker, model = self.worker, self.model
        if worker.auth_mode != "r12c" or not worker.r12c_exact_only or worker.r12c_bootstrap_token_file is not None:
            raise ValueError("An existing exact-only R12C worker identity is required")
        if worker.r12c_worker_token_file is None or worker.r12c_worker_token_file.parent != model.identity_directory:
            raise ValueError("Worker and model must use the same protected identity directory")
        if worker.local_inference_base_url != f"http://127.0.0.1:{model.port}/v1":
            raise ValueError("Worker model URL does not match the managed loopback endpoint")
        if worker.local_model_alias != model.alias or worker.local_inference_api_key_file != model.api_key_file:
            raise ValueError("Worker model alias or credential file does not match the managed model")
        if self.tunnel is not None and worker.cloud_base_url != f"http://127.0.0.1:{self.tunnel.local_port}":
            raise ValueError("Worker cloud URL must match the managed loopback tunnel")


class RecordingWorkerCloud(WorkerCloudClient):
    last_completion = None

    def enable_observations(self) -> None:
        self._client.event_hooks["request"].append(self._record_request)
        self._client.event_hooks["response"].append(self._record_response)

    @staticmethod
    async def _record_request(request: httpx.Request) -> None:
        request.extensions["r12c_observation_id"] = str(uuid4())
        emit("http_request", observation_id=request.extensions["r12c_observation_id"],
             method=request.method, path=request.url.path)

    @staticmethod
    async def _record_response(response: httpx.Response) -> None:
        emit("http_response", observation_id=response.request.extensions["r12c_observation_id"],
             method=response.request.method, path=response.request.url.path, status=response.status_code)

    async def _request(
        self, method: str, path: str, payload: BaseModel | None = None, *,
        allow_empty: bool = False, exclude_none: bool = False, params: dict | None = None,
    ) -> httpx.Response:
        try:
            return await super()._request(
                method, path, payload, allow_empty=allow_empty, exclude_none=exclude_none, params=params,
            )
        except CloudUnavailableError as exc:
            emit("http_request_failed", method=method, path=path, error_type=type(exc).__name__)
            raise

    async def complete_inference_job(self, job_id, request):
        result = await super().complete_inference_job(job_id, request)
        self.last_completion = (job_id, request, result)
        return result


def emit(event: str, **fields) -> None:
    print(json.dumps({
        "event": event, "time_utc": datetime.now(UTC).isoformat(),
        "monotonic_ns": time.monotonic_ns(), **fields,
    }, ensure_ascii=True), flush=True)


async def start_tunnel(tunnel: TunnelManager, stop_file: Path | None, duration_seconds: int) -> bool:
    deadline = asyncio.get_running_loop().time() + duration_seconds if duration_seconds else None
    while deadline is None or asyncio.get_running_loop().time() < deadline:
        if stop_file is not None and stop_file.exists():
            _require_private_file(stop_file)
            emit("stop_requested")
            return False
        try:
            await asyncio.to_thread(tunnel.start)
        except TunnelError as exc:
            if str(exc) not in {"SSH_EXITED_DURING_STARTUP", "TUNNEL_STARTUP_TIMEOUT"}:
                raise
            emit("tunnel_start_failed", error_type=str(exc))
            await asyncio.sleep(5)
        else:
            emit("tunnel_ready")
            return True
    return False


async def heartbeat_loop(
    runtime: LocalWorkerRuntime, manager: ModelServiceManager, control_lock: asyncio.Lock,
    claim_active: list[bool], cloud_ready: list[bool], stopping: asyncio.Event,
    tunnel: TunnelManager | None = None,
) -> None:
    unhealthy_count = 0
    while not stopping.is_set():
        state = await runtime.status()
        status = WorkerStatus.ONLINE if state["local_inference"]["status"] == "online" else WorkerStatus.DEGRADED
        cloud_ready[0] = False
        try:
            await runtime.cloud.heartbeat(
                runtime.config.worker_id,
                R12CWorkerHeartbeatRequest(**runtime._metadata(state, status)),
            )
        except CloudUnavailableError as exc:
            emit("cloud_unavailable", error_type=type(exc).__name__)
            if tunnel is not None and not claim_active[0]:
                try:
                    recovered = await asyncio.to_thread(tunnel.recover_if_exited)
                except (TunnelError, OSError, subprocess.SubprocessError) as error:
                    emit("tunnel_recovery_failed", error_type=type(error).__name__)
                else:
                    if recovered:
                        emit("tunnel_recovered")
            try:
                await asyncio.wait_for(stopping.wait(), timeout=runtime.heartbeat_interval_seconds)
            except TimeoutError:
                pass
            continue
        cloud_ready[0] = True
        gpu = state.get("gpu") or {}
        emit(
            "heartbeat", status=status.value, current_job=runtime.current_job, tunnel="reachable",
            model_status=state["local_inference"]["status"],
            gpu_verified=state["local_inference"].get("gpu_verified", False),
            gpu_name=gpu.get("name"), vram_total_mb=gpu.get("vram_total_mb"),
            vram_used_mb=gpu.get("vram_used_mb"), vram_free_mb=gpu.get("vram_free_mb"),
            gpu_utilization_percent=gpu.get("utilization_percent"), gpu_temperature_c=gpu.get("temperature_c"),
        )
        unhealthy_count = unhealthy_count + 1 if status == WorkerStatus.DEGRADED else 0
        if unhealthy_count >= 2 and not claim_active[0]:
            async with control_lock:
                if not claim_active[0] and await asyncio.to_thread(manager.recover_if_unhealthy):
                    emit("model_recovered")
                    unhealthy_count = 0
        try:
            await asyncio.wait_for(stopping.wait(), timeout=runtime.heartbeat_interval_seconds)
        except TimeoutError:
            pass


async def run(
    config: SupervisorConfig, job_ids: list[UUID], duration_seconds: int,
    replay_first: bool = False, job_file: Path | None = None, stop_file: Path | None = None,
) -> None:
    config.validate_binding()
    if len(set(job_ids)) != len(job_ids):
        raise ValueError("Duplicate explicit job IDs are forbidden")
    if duration_seconds < 0:
        raise ValueError("Duration must be nonnegative")
    identity = config.model.identity_directory
    _require_private_directory(identity)
    if stop_file is not None:
        if stop_file.parent != identity or stop_file.is_symlink():
            raise ValueError("Stop marker must be in the private identity directory")
        if stop_file.exists():
            raise ValueError("Stop marker already exists; inspect it before starting")
    lock_path = identity / "heartbeat.lock"
    if lock_path.is_symlink():
        raise ValueError("Heartbeat lock must not be a symlink")
    if lock_path.exists():
        _require_private_file(lock_path)
    lock = SingleInstanceLock(lock_path)
    if not lock.acquire():
        raise RuntimeError("Another heartbeat process owns the Worker identity")

    manager = ModelServiceManager(config.model)
    tunnel = TunnelManager(config.tunnel) if config.tunnel is not None else None
    runtime = None
    heartbeat = None
    stopping = asyncio.Event()
    try:
        journal = ExactJobJournal(identity)
        token, kind = read_r12c_credentials(config.worker)
        if kind != "worker":
            raise RuntimeError("Existing Worker credential is required")
        if tunnel is not None:
            if not await start_tunnel(tunnel, stop_file, duration_seconds):
                return
        manager.start()
        await asyncio.to_thread(manager.verify_loaded)
        cloud = RecordingWorkerCloud(config.worker, token, credential_kind="worker")
        cloud.enable_observations()
        runtime = LocalWorkerRuntime(
            config.worker, cloud, LocalInferenceClient(config.worker), model_readiness=manager.is_ready
        )
        runtime.registered = True
        worker = await cloud.get_worker(config.worker.worker_id)
        if worker.worker_id != config.worker.worker_id or worker.id != config.worker_record_id:
            raise RuntimeError("Cloud returned a different Worker identity")
        emit("model_ready", worker_id=worker.worker_id, model_alias=config.model.alias)
        control_lock = asyncio.Lock()
        claim_active = [False]
        cloud_ready = [False]
        heartbeat = asyncio.create_task(
            heartbeat_loop(runtime, manager, control_lock, claim_active, cloud_ready, stopping, tunnel)
        )
        deadline = asyncio.get_running_loop().time() + duration_seconds if duration_seconds else None
        succeeded = 0
        stop_requested = False
        while deadline is None or asyncio.get_running_loop().time() < deadline:
            if stop_file is not None and stop_file.exists():
                _require_private_file(stop_file)
                emit("stop_requested")
                stop_requested = True
                break
            if heartbeat.done():
                await heartbeat
            attempted = journal.attempted()
            candidates = job_ids + (journal.read_spool(job_file) if job_file is not None else [])
            discovered_jobs = []
            if config.cloud_test_discovery and cloud_ready[0] and not any(
                candidate not in attempted for candidate in candidates
            ):
                try:
                    discovered_jobs = await cloud.list_r12c10_test_jobs(config.worker.worker_id)
                    candidates += discovered_jobs
                except CloudUnavailableError as exc:
                    cloud_ready[0] = False
                    emit("cloud_unavailable", error_type=type(exc).__name__)
            job_id = next((candidate for candidate in candidates if candidate not in attempted), None)
            if job_id is None or not cloud_ready[0]:
                delay = 5 if deadline is None else min(5, max(0, deadline - asyncio.get_running_loop().time()))
                done, _ = await asyncio.wait({heartbeat}, timeout=delay)
                if done:
                    await heartbeat
                continue
            claim_active[0] = True
            result = None
            try:
                async with control_lock:
                    if cloud_ready[0] and await asyncio.to_thread(manager.is_ready) and cloud_ready[0]:
                        journal.record_attempt(job_id)
                        result = await runtime.run_specific_once(job_id)
            except CloudUnavailableError as exc:
                cloud_ready[0] = False
                emit("job_outcome_uncertain_no_retry", job_id=str(job_id), error_type=type(exc).__name__)
            finally:
                claim_active[0] = False
            if result is None:
                done, _ = await asyncio.wait({heartbeat}, timeout=5)
                if done:
                    await heartbeat
                continue
            emit("job", job_id=str(job_id), status=result)
            if result in {
                "CLAIM_TOKEN_LOST_LEASE_ACTIVE", "CLAIM_TOKEN_LOST_LEASE_EXPIRED", "CLAIM_OUTCOME_UNCERTAIN",
            }:
                emit("claim_not_retried", job_id=str(job_id), status=result)
                continue
            if result == "NO_JOB_AVAILABLE" and config.cloud_test_discovery:
                continue
            if result == "failed" and job_id in discovered_jobs:
                observed = await cloud.get_exact_only_inference_job(config.worker.worker_id, job_id)
                if (
                    observed.id != job_id or observed.target_worker_id != config.worker.worker_id
                    or observed.claimed_by_worker_id != config.worker.worker_id
                    or observed.status.value != "FAILED" or observed.result is not None
                    or observed.error_code is None
                ):
                    raise RuntimeError("Persisted failed exact job or Worker identity mismatch")
                emit("job_failure_verified", job_id=str(job_id), trace_id=str(observed.trace_id),
                     error_code=observed.error_code.value)
                continue
            if result != "succeeded":
                raise RuntimeError("Explicit job did not complete successfully; no retry attempted")
            observed = await cloud.get_exact_only_inference_job(config.worker.worker_id, job_id)
            if (
                observed.status.value != "SUCCEEDED" or observed.result is None
                or observed.result.model != config.worker.local_model_source
                or observed.result.model_version != config.worker.local_model_revision
            ):
                raise RuntimeError("Persisted exact job or model identity mismatch")
            emit("job_verified", job_id=str(job_id), trace_id=str(observed.trace_id),
                 inference_ms=observed.result.inference_ms)
            succeeded += 1
            if replay_first:
                replay_first = False
                if cloud.last_completion is None or cloud.last_completion[0] != str(job_id):
                    raise RuntimeError("Completion request unavailable for replay")
                _, request, first = cloud.last_completion
                replay = await cloud.complete_inference_job(str(job_id), request)
                if replay.id != first.id or replay.result != first.result:
                    raise RuntimeError("Completion replay mismatch")
                emit("completion_replay_verified", job_id=str(job_id))
        emit("stopped" if stop_requested else "duration_complete", jobs=succeeded)
    finally:
        if heartbeat is not None:
            stopping.set()
            outcomes = await asyncio.gather(heartbeat, return_exceptions=True)
            if outcomes and isinstance(outcomes[0], Exception):
                emit("heartbeat_stopped", error_type=type(outcomes[0]).__name__)
        try:
            await asyncio.to_thread(manager.stop)
            if runtime is not None:
                state = await runtime.status()
                try:
                    await runtime.cloud.heartbeat(
                        runtime.config.worker_id,
                        R12CWorkerHeartbeatRequest(**runtime._metadata(state, WorkerStatus.DEGRADED)),
                    )
                except CloudUnavailableError as exc:
                    emit("shutdown_heartbeat_unavailable", error_type=type(exc).__name__)
                else:
                    emit("model_stopped", status=WorkerStatus.DEGRADED.value)
        finally:
            try:
                if runtime is not None:
                    await close_runtime(runtime)
            finally:
                try:
                    if tunnel is not None:
                        await asyncio.to_thread(tunnel.stop)
                finally:
                    lock.release()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--job", action="append", type=UUID, default=[])
    parser.add_argument("--duration-seconds", type=int, default=1800)
    parser.add_argument("--replay-first", action="store_true")
    parser.add_argument("--job-file", type=Path)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    config = SupervisorConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    asyncio.run(run(config, args.job, args.duration_seconds, args.replay_first, args.job_file, args.stop_file))


if __name__ == "__main__":
    main()
