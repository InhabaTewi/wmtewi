"""Pull bound chat and speech jobs from Core into the local GPU pool."""

import asyncio
import base64
import logging
import random
import subprocess
import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from apps.local_model_worker.client import CloudProtocolError, CloudUnavailableError, WorkerCloudClient
from apps.local_model_worker.gpu_local_providers import QwenProvider
from apps.local_model_worker.gpu_pool import MultiModelManager
from apps.local_model_worker.r12c_model_service import ModelServiceError
from packages.memory.extraction import SemanticExtraction
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobResult,
    InferenceJobStatus,
    PERSONAL_EXTRACTION_JOB,
)
from packages.schemas.worker import (
    GPU_POOL_VERSION,
    WorkerCapability,
    WorkerHeartbeatRequest,
    WorkerStatus,
)

CAPABILITIES = {"qwen-test": WorkerCapability.LLM_INFERENCE, "tts-test": WorkerCapability.TTS}
logger = logging.getLogger(__name__)
MODEL_RECOVERY_RESERVE_SECONDS = 8

HEARTBEAT_ATTEMPTS = 6
HEARTBEAT_BASE_DELAY = 0.5
HEARTBEAT_MAX_DELAY = 30.0


class GenerationCancelledError(Exception):
    """A job was cancelled while it was executing in the local GPU pool."""


async def _retry_transient(operation, *, base_delay=HEARTBEAT_BASE_DELAY,
                           max_delay=HEARTBEAT_MAX_DELAY, max_attempts=HEARTBEAT_ATTEMPTS):
    """Retry a transient Cloud failure with exponential backoff + jitter.

    Only ``CloudUnavailableError`` is retried. Authentication (401/403) and
    protocol failures propagate immediately so a misconfigured credential can
    never cause an infinite retry loop.
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            return await operation()
        except CloudUnavailableError as exc:
            if attempt >= max_attempts:
                raise
            delay = min(max_delay, base_delay * (2 ** (attempt - 1)))
            delay *= 0.5 + random.random()
            logger.warning(
                "transient cloud failure (attempt %d/%d), retrying in %.2fs: %s",
                attempt, max_attempts, delay, exc,
            )
            await asyncio.sleep(delay)


class PoolWorker:
    def __init__(self, worker_id: str, cloud: WorkerCloudClient, pool: MultiModelManager):
        self.worker_id = worker_id
        self.cloud = cloud
        self.pool = pool
        self.current_job: str | None = None

    def metadata(self) -> WorkerHeartbeatRequest:
        snapshot = self.pool.status()
        statuses = {}
        loaded = []
        for model in snapshot["models"]:
            name = model["model_instance_id"]
            if name not in CAPABILITIES:
                continue
            if model["loaded"]:
                # Report the real model identity, not the internal instance key.
                # ``display_name`` / ``model_id`` are the public model names; the
                # internal ``model_instance_id`` ("qwen-test"/"tts-test") stays the
                # routing key and is never surfaced to end users as the model name.
                loaded.append(model.get("display_name") or model.get("model_id") or name)
            state = {"LOADING": "loading", "DRAINING": "draining", "RELEASING": "draining",
                     "READY": "running", "FAILED": "faulted"}.get(model["state"], "available")
            statuses[CAPABILITIES[name]] = "inferencing" if model["active_requests"] else state
        gpu = snapshot["gpu"]
        return WorkerHeartbeatRequest(
            status="BUSY" if self.current_job else "ONLINE", service_version=GPU_POOL_VERSION,
            capabilities=list(statuses), capability_statuses=statuses,
            loaded_model=",".join(loaded) or None, current_task_id=self.current_job,
            gpu_name=gpu.get("name"), gpu_count=1, vram_used_mb=gpu.get("used_mib"),
            vram_total_mb=gpu.get("total_mib"), vram_free_mb=gpu.get("free_mib"),
        )

    async def heartbeat(self) -> None:
        async def send():
            return await self.cloud.heartbeat(self.worker_id, self.metadata())
        await _retry_transient(send)

    def execute(self, claim: InferenceJobClaim) -> InferenceJobResult:
        name = claim.model_alias
        payload = claim.payload
        semantic = payload.job_type == PERSONAL_EXTRACTION_JOB and name == "qwen-test"
        if (claim.worker_id != self.worker_id or (not semantic and payload.job_type != "local_inference")
                or name not in CAPABILITIES or claim.model_version_requirement is not None):
            raise ValueError("UNSUPPORTED_POOL_JOB")
        expected = "SemanticExtraction" if semantic else "AgentResponse" if name == "qwen-test" else "SpeechAudio"
        if payload.response_schema.get("name") != expected:
            raise ValueError("UNSUPPORTED_POOL_RESPONSE")
        messages = payload.messages
        if name == "tts-test" and (len(messages) != 1 or messages[0].get("role") != "assistant"):
            raise ValueError("INVALID_SPEECH_JOB")
        started = time.monotonic()
        deadline = claim.lease_expires_at
        if deadline.tzinfo is None:
            raise ValueError("MISSING_LEASE_TIMEZONE")
        remaining = (deadline - datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            raise TimeoutError("LEASE_EXPIRED")
        with self.pool.lease(name, timeout=min(60, remaining)) as provider:
            if datetime.now(UTC) >= deadline:
                raise TimeoutError("LEASE_EXPIRED")
            finish_reason = None
            prompt_tokens = None
            completion_tokens = None
            total_tokens = None
            if name == "qwen-test":
                if not isinstance(provider, QwenProvider):
                    raise ValueError("WRONG_CHAT_PROVIDER")
                remaining = (deadline - datetime.now(UTC)).total_seconds()
                if payload.execution_timeout_seconds is not None:
                    remaining = min(remaining, payload.execution_timeout_seconds - (time.monotonic() - started))
                generation_timeout = remaining - MODEL_RECOVERY_RESERVE_SECONDS
                if generation_timeout <= 0:
                    raise TimeoutError("LEASE_BUDGET_EXHAUSTED")
                try:
                    chat_result = provider.chat_detailed(
                        messages, max_tokens=256 if semantic else payload.max_tokens,
                        json_schema=SemanticExtraction.model_json_schema() if semantic else None,
                        timeout_seconds=generation_timeout,
                    )
                except ModelServiceError as exc:
                    if str(exc) == "MODEL_GENERATION_CANCELLED":
                        raise GenerationCancelledError() from exc
                    raise
                output = (SemanticExtraction.model_validate_json(chat_result.content).model_dump()
                          if semantic else {"speech": chat_result.content})
                finish_reason = chat_result.finish_reason
                prompt_tokens = chat_result.prompt_tokens
                completion_tokens = chat_result.completion_tokens
                total_tokens = chat_result.total_tokens
            else:
                audio = provider.infer(messages[0]["content"])
                if not isinstance(audio, bytes):
                    raise ValueError("INVALID_AUDIO")
                output = {"wav": base64.b64encode(audio).decode("ascii")}
        spec = self.pool.slots[name].spec
        return InferenceJobResult(
            structured_output=output, model=spec.model_id, engine=spec.provider,
            inference_ms=round((time.monotonic() - started) * 1000),
            finish_reason=finish_reason, prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens, total_tokens=total_tokens,
        )

    async def process(self, claim: InferenceJobClaim) -> None:
        self.current_job = str(claim.id)
        logger.info("GPU claim worker=%s job=%s trace=%s model=%s lease_until=%s", self.worker_id, claim.id,
                    claim.trace_id, claim.model_alias, claim.lease_expires_at.isoformat())
        try:
            await self.heartbeat()
            try:
                result = await self._execute_with_cancel(claim)
            except GenerationCancelledError:
                logger.info("GPU job %s cancelled mid-generation", claim.id)
            except (KeyError, ValueError, OSError, RuntimeError, httpx.HTTPError, subprocess.SubprocessError) as exc:
                code = InferenceErrorCode.INFERENCE_ERROR
                upstream = None
                if isinstance(exc, httpx.HTTPStatusError):
                    upstream = exc.response.status_code
                    if upstream == 503:
                        code = InferenceErrorCode.MODEL_UNAVAILABLE
                if isinstance(exc, TimeoutError) or (isinstance(exc, ModelServiceError)
                                                     and str(exc) == "MODEL_GENERATION_TIMEOUT"):
                    code = InferenceErrorCode.INFERENCE_TIMEOUT
                snapshot = self.pool.status()
                slot = next((row for row in snapshot["models"] if row["model_instance_id"] == claim.model_alias), {})
                logger.warning(
                    "GPU failure worker=%s job=%s trace=%s model=%s code=%s cause=%s upstream_http=%s "
                    "slot=%s model_pid=%s generation=%s free_mib=%s lease_until=%s",
                    self.worker_id, claim.id, claim.trace_id, claim.model_alias, code.value, type(exc).__name__,
                    upstream, slot.get("state"), slot.get("pid"), slot.get("generation"),
                    snapshot["gpu"].get("free_mib"), claim.lease_expires_at.isoformat(),
                )
                await self._report_failure(claim, code)
            else:
                await self._report_success(claim, result)
        finally:
            self.current_job = None
            try:
                await self.heartbeat()
            except CloudUnavailableError as exc:
                logger.warning("post-job heartbeat failed: %s", exc)

    async def _execute_with_cancel(self, claim: InferenceJobClaim) -> InferenceJobResult:
        task = asyncio.create_task(asyncio.to_thread(self.execute, claim))
        while True:
            done, _ = await asyncio.wait({task}, timeout=0.5)
            if task in done:
                return task.result()
            if await self._job_cancelled(claim):
                self.pool.cancel(claim.model_alias)
                break
        return await task

    async def _job_cancelled(self, claim: InferenceJobClaim) -> bool:
        try:
            job = await self.cloud.get_inference_job(self.worker_id, claim.id)
        except CloudUnavailableError:
            return False
        return job.status == InferenceJobStatus.CANCELLED

    async def _report_failure(self, claim: InferenceJobClaim, code: InferenceErrorCode) -> None:
        async def send():
            return await self.cloud.fail_inference_job(str(claim.id), InferenceJobFailRequest(
                worker_id=self.worker_id, claim_token=claim.claim_token,
                error_code=code, error_message="GPU pool inference failed"))
        try:
            await _retry_transient(send, max_attempts=3)
        except (CloudUnavailableError, CloudProtocolError) as exc:
            logger.warning("fail_inference_job rejected or lost, lease will expire and requeue: %s", exc)

    async def _report_success(self, claim: InferenceJobClaim, result: InferenceJobResult) -> None:
        async def send():
            return await self.cloud.complete_inference_job(str(claim.id), InferenceJobCompleteRequest(
                worker_id=self.worker_id, claim_token=claim.claim_token, result=result))
        try:
            await _retry_transient(send, max_attempts=3)
        except (CloudUnavailableError, CloudProtocolError) as exc:
            logger.warning("complete_inference_job rejected or lost, lease will expire and requeue: %s", exc)

    async def serve(
        self, *, idle_seconds: int, max_jobs: int = 0,
        stop_requested: Callable[[], bool] | None = None,
    ) -> None:
        async def report():
            while True:
                await asyncio.sleep(1.5 if self.current_job else 5)
                await asyncio.to_thread(self.pool.refresh)
                try:
                    await self.heartbeat()
                except CloudUnavailableError as exc:
                    logger.warning("heartbeat failed, will retry on next cycle: %s", exc)

        completed = 0
        await self.heartbeat()
        reporter = asyncio.create_task(report())
        try:
            while not max_jobs or completed < max_jobs:
                if stop_requested is not None and stop_requested():
                    break
                if reporter.done():
                    await reporter
                try:
                    claim = await self.cloud.claim_inference_job(self.worker_id)
                except CloudUnavailableError as exc:
                    logger.warning("claim failed, will retry: %s", exc)
                    await asyncio.sleep(1.0)
                    continue
                if claim is not None:
                    await self.process(claim)
                    completed += 1
                    continue
                for model in self.pool.status()["models"]:
                    threshold = model.get("idle_unload_seconds")
                    if threshold is None:
                        threshold = idle_seconds
                    if (model["state"] == "READY" and not model["active_requests"]
                            and model["retention"] == "evictable" and model["last_used"] is not None
                            and time.time() - model["last_used"] >= threshold):
                        await asyncio.to_thread(self.pool.release, model["model_instance_id"])
                await asyncio.sleep(0.5)
        finally:
            reporter.cancel()
            await asyncio.gather(reporter, return_exceptions=True)
            for model in self.pool.status()["models"]:
                if model["state"] == "READY":
                    await asyncio.to_thread(self.pool.release, model["model_instance_id"])
            offline = self.metadata().model_copy(update={"status": WorkerStatus.OFFLINE})
            try:
                await self.cloud.heartbeat(self.worker_id, offline)
            except CloudUnavailableError as exc:
                logger.warning("offline heartbeat failed during shutdown: %s", exc)
