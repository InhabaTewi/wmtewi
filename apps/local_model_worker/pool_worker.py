"""Pull bound chat and speech jobs from Core into the local GPU pool."""

import asyncio
import base64
import logging
import subprocess
import time
from datetime import UTC, datetime

import httpx

from apps.local_model_worker.client import WorkerCloudClient
from apps.local_model_worker.gpu_local_providers import QwenProvider
from apps.local_model_worker.gpu_pool import MultiModelManager
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobResult,
)
from packages.schemas.worker import (
    GPU_POOL_VERSION,
    WorkerCapability,
    WorkerHeartbeatRequest,
    WorkerStatus,
)

CAPABILITIES = {"qwen-test": WorkerCapability.LLM_INFERENCE, "tts-test": WorkerCapability.TTS}
logger = logging.getLogger(__name__)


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
                loaded.append(name)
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
        await self.cloud.heartbeat(self.worker_id, self.metadata())

    def execute(self, claim: InferenceJobClaim) -> InferenceJobResult:
        name = claim.model_alias
        payload = claim.payload
        if (claim.worker_id != self.worker_id or payload.job_type != "local_inference"
                or name not in CAPABILITIES or claim.model_version_requirement is not None):
            raise ValueError("UNSUPPORTED_POOL_JOB")
        expected = "AgentResponse" if name == "qwen-test" else "SpeechAudio"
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
            if name == "qwen-test":
                if not isinstance(provider, QwenProvider):
                    raise ValueError("WRONG_CHAT_PROVIDER")
                output = {"speech": provider.chat(messages)}
            else:
                audio = provider.infer(messages[0]["content"])
                if not isinstance(audio, bytes):
                    raise ValueError("INVALID_AUDIO")
                output = {"wav": base64.b64encode(audio).decode("ascii")}
        spec = self.pool.slots[name].spec
        return InferenceJobResult(structured_output=output, model=spec.model_id, engine=spec.provider,
                                  inference_ms=round((time.monotonic() - started) * 1000))

    async def process(self, claim: InferenceJobClaim) -> None:
        self.current_job = str(claim.id)
        try:
            await self.heartbeat()
            try:
                result = await asyncio.to_thread(self.execute, claim)
            except (KeyError, ValueError, OSError, RuntimeError, httpx.HTTPError, subprocess.SubprocessError) as exc:
                logger.warning("GPU job %s failed: %s", claim.id, type(exc).__name__)
                await self.cloud.fail_inference_job(str(claim.id), InferenceJobFailRequest(
                    worker_id=self.worker_id, claim_token=claim.claim_token,
                    error_code=InferenceErrorCode.INFERENCE_ERROR, error_message="GPU pool inference failed"))
            else:
                await self.cloud.complete_inference_job(str(claim.id), InferenceJobCompleteRequest(
                    worker_id=self.worker_id, claim_token=claim.claim_token, result=result))
        finally:
            self.current_job = None
            await self.heartbeat()

    async def serve(self, *, idle_seconds: int, max_jobs: int = 0) -> None:
        async def report():
            while True:
                await asyncio.sleep(1.5 if self.current_job else 5)
                await asyncio.to_thread(self.pool.refresh)
                await self.heartbeat()

        completed = 0
        await self.heartbeat()
        reporter = asyncio.create_task(report())
        try:
            while not max_jobs or completed < max_jobs:
                if reporter.done():
                    await reporter
                claim = await self.cloud.claim_inference_job(self.worker_id)
                if claim is not None:
                    await self.process(claim)
                    completed += 1
                    continue
                for model in self.pool.status()["models"]:
                    if (model["state"] == "READY" and not model["active_requests"]
                            and model["retention"] == "evictable" and model["last_used"] is not None
                            and time.time() - model["last_used"] >= idle_seconds):
                        await asyncio.to_thread(self.pool.release, model["model_instance_id"])
                await asyncio.sleep(0.5)
        finally:
            reporter.cancel()
            await asyncio.gather(reporter, return_exceptions=True)
            for model in self.pool.status()["models"]:
                if model["state"] == "READY":
                    await asyncio.to_thread(self.pool.release, model["model_instance_id"])
            offline = self.metadata().model_copy(update={"status": WorkerStatus.OFFLINE})
            await self.cloud.heartbeat(self.worker_id, offline)
