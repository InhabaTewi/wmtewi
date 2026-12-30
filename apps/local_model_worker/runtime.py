import asyncio
import csv
import hashlib
import json
import logging
import os
import re
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx

from apps.local_model_worker.client import CloudProtocolError, CloudUnavailableError, CloudWorkerError, WorkerCloudClient
from apps.local_model_worker.config import (
    WorkerConfig,
    _require_private_directory,
    _require_private_file,
    r12c_registration_marker,
)
from apps.local_model_worker.r12c_schemas import R12CWorkerHeartbeatRequest, R12CWorkerRegisterRequest
from apps.local_model_worker.worker_capabilities import (
    DEFAULT_CAPABILITY_STATE_PATH,
    capabilities_to_enums,
    resolve_capabilities,
)
from apps.gpu_worker.worker_token import WorkerTokenStore
from packages.schemas.inference import (
    InferenceErrorCode,
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobInfo,
    InferenceJobResult,
    InferenceJobStatus,
)
from packages.schemas.worker import (
    WorkerCapability,
    WorkerHeartbeatRequest,
    WorkerRegisterRequest,
    WorkerRegisterResponse,
    WorkerStatus,
)


SENSITIVE_KEY = re.compile(r"token|password|cookie|session|authorization|private.?key|provider.?key|api.?key|secret", re.I)
SENSITIVE_VALUE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+|((?:api[_-]?key|token|password)\s*[:=]\s*)[^\s,;]+")


class LocalInferenceUnavailable(RuntimeError):
    pass


class LocalInferenceInvalidResult(RuntimeError):
    pass


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "<redacted>" if SENSITIVE_KEY.search(str(key)) else redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return SENSITIVE_VALUE.sub(lambda match: (match.group(1) or match.group(2) or "") + "<redacted>", value)
    return value


class LocalInferenceClient:
    def __init__(
        self,
        config: WorkerConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = config.local_inference_base_url.rstrip("/")
        self.max_tokens = config.max_tokens
        headers = {}
        if config.local_inference_api_key_file and config.local_inference_api_key_file.is_file():
            api_key = config.local_inference_api_key_file.read_text(encoding="utf-8").strip()
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.job_timeout_seconds, connect=config.connect_timeout_seconds),
            transport=transport,
            headers=headers,
            trust_env=False,
        )
        self._owns_client = client is None

    async def models(self) -> list[dict[str, Any]]:
        try:
            response = await self._client.get(f"{self.base_url}/models")
        except httpx.RequestError as exc:
            raise LocalInferenceUnavailable("local inference service is unreachable") from exc
        if not response.is_success:
            raise LocalInferenceUnavailable(f"local inference returned HTTP {response.status_code}")
        try:
            models = response.json()["data"]
        except (KeyError, TypeError, ValueError) as exc:
            raise LocalInferenceUnavailable("local inference returned an invalid models response") from exc
        if not isinstance(models, list):
            raise LocalInferenceUnavailable("local inference returned an invalid models list")
        return [model for model in models if isinstance(model, dict) and isinstance(model.get("id"), str)]

    async def health(self, model_alias: str) -> tuple[bool, list[str]]:
        try:
            models = await self.models()
        except LocalInferenceUnavailable:
            return False, []
        ids = [model["id"] for model in models]
        return model_alias in ids, ids

    async def generate(
        self,
        messages: list[dict[str, str]],
        model_id: str | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        payload: dict[str, Any] = {
            "model": model_id or "inaba-local-qwen",
            "messages": messages,
            "chat_template_kwargs": {"enable_thinking": False},
            "max_tokens": self.max_tokens,
        }
        if response_schema is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": response_schema}
        try:
            response = await self._client.post(f"{self.base_url}/chat/completions", json=payload)
        except httpx.RequestError as exc:
            raise LocalInferenceUnavailable("local inference request failed") from exc
        if not response.is_success:
            raise LocalInferenceUnavailable(f"local inference returned HTTP {response.status_code}")
        try:
            body = response.json()
            choice = body["choices"][0]
            content = choice["message"]["content"]
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise LocalInferenceInvalidResult("local inference returned an invalid completion") from exc
        if not isinstance(content, str):
            raise LocalInferenceInvalidResult("local inference returned non-text completion content")
        result: dict[str, Any] = {
            "model_id": body.get("model") or model_id or "unknown",
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }
        finish_reason = choice.get("finish_reason")
        if finish_reason is not None:
            result["finish_reason"] = finish_reason
        usage = body.get("usage") or {}
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int):
                result[key] = value
        if response_schema is None:
            result["response"] = content
        else:
            try:
                structured_output = json.loads(content)
            except ValueError as exc:
                raise LocalInferenceInvalidResult("local inference returned invalid JSON output") from exc
            if not isinstance(structured_output, dict):
                raise LocalInferenceInvalidResult("local inference JSON output must be an object")
            result["structured_output"] = structured_output
            result["response"] = content
        return result

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class LocalWorkerRuntime:
    def __init__(
        self,
        config: WorkerConfig,
        cloud: WorkerCloudClient | None,
        inference: LocalInferenceClient,
        *,
        repo_root: Path | None = None,
        capabilities_path: Path | None = None,
        token_store: WorkerTokenStore | None = None,
        model_readiness: Callable[[], bool] | None = None,
    ) -> None:
        self.config = config
        self.cloud = cloud
        self.inference = inference
        self.repo_root = repo_root or Path(__file__).resolve().parents[2]
        self.capabilities_path = capabilities_path or DEFAULT_CAPABILITY_STATE_PATH
        if token_store is not None:
            self.token_store = token_store
        elif config.auth_mode == "r12c":
            if config.r12c_worker_token_file is None:
                raise ValueError("R12C_WORKER_TOKEN_PATH_REQUIRED")
            self.token_store = WorkerTokenStore(config.r12c_worker_token_file)
        else:
            self.token_store = WorkerTokenStore()
        self.current_job: str | None = None
        self.registered = False
        self.heartbeat_interval_seconds = config.heartbeat_interval_seconds
        self.logger = logging.getLogger(__name__)
        self._last_capabilities: list[str] | None = None
        self.model_readiness = model_readiness

    def persist_worker_token(self, token: str | None) -> None:
        """Persist the freshly rotated per-worker token (sole registrant only).

        The heartbeat worker is the sole registrant, so it is the only process
        allowed to write the per-worker token. The training executor reads this
        file and must never register/rotate the token itself.
        """
        if token:
            self.token_store.write(token)

    def activate_registration(self, response: WorkerRegisterResponse) -> None:
        token = getattr(response, "worker_token", None)
        if self.config.auth_mode == "r12c":
            if not token or not token.strip():
                raise CloudProtocolError("R12C registration did not return a worker credential")
            if self.cloud is None:
                raise RuntimeError("Cloud client is not configured")
            if response.worker.worker_id != self.config.worker_id:
                raise CloudProtocolError("R12C registration returned another worker identity")
            self.cloud.validate_new_worker_token(token)
            try:
                self.persist_worker_token(token)
                worker_path = self.config.r12c_worker_token_file
                if worker_path is None:
                    raise ValueError("R12C_WORKER_TOKEN_PATH_REQUIRED")
                _require_private_file(worker_path)
            except (OSError, ValueError) as exc:
                raise CloudProtocolError(
                    "R12C registration succeeded but credential persistence failed; owner recovery required"
                ) from exc
            self.cloud.use_worker_token(token)
        else:
            self.persist_worker_token(token)

    async def register_worker(self, registration: WorkerRegisterRequest) -> WorkerRegisterResponse:
        if self.cloud is None:
            raise RuntimeError("Cloud client is not configured")
        if self.config.auth_mode != "r12c":
            response = await self.cloud.register(registration)
            self.activate_registration(response)
            return response
        worker_path = self.config.r12c_worker_token_file
        if worker_path is None:
            raise CloudProtocolError("R12C worker credential path is required")
        marker = r12c_registration_marker(worker_path)
        try:
            _require_private_directory(worker_path.parent)
            with marker.open("x", encoding="ascii") as handle:
                handle.flush()
                os.fsync(handle.fileno())
        except (OSError, ValueError) as exc:
            raise CloudProtocolError("R12C registration recovery or private storage required") from exc
        try:
            worker_path.lstat()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise CloudProtocolError("R12C worker credential state could not be checked; owner recovery required") from exc
        else:
            try:
                marker.unlink()
            except OSError as exc:
                raise CloudProtocolError("R12C registration marker cleanup failed; owner recovery required") from exc
            raise CloudProtocolError("R12C worker credential already exists; restart with that identity")
        try:
            response = await self.cloud.register(registration)
        except CloudUnavailableError as exc:
            raise CloudProtocolError("R12C registration outcome unknown; owner recovery required") from exc
        self.activate_registration(response)
        try:
            marker.unlink()
        except OSError as exc:
            raise CloudProtocolError("R12C registration marker cleanup failed; owner recovery required") from exc
        return response

    async def status(self) -> dict[str, Any]:
        healthy, model_ids = await self.inference.health(self.config.local_model_alias)
        gpu_verified = bool(
            healthy and self.model_readiness is not None and await asyncio.to_thread(self.model_readiness)
        )
        if self.model_readiness is not None:
            healthy = gpu_verified
        return {
            "worker_id": self.config.worker_id,
            "hostname": socket.gethostname(),
            "branch": self._git_value("branch"),
            "commit": self._git_value("commit"),
            "gpu": self._gpu_status(),
            "local_inference": {
                "status": "online" if healthy else "offline", "models": model_ids, "gpu_verified": gpu_verified
            },
            "capabilities": list(self.config.capabilities),
            "current_job": self.current_job,
            "queue_status": "ready" if self.cloud and healthy else "offline",
        }

    def _resolve_capabilities(self) -> list[str]:
        """Read the shared capability state fresh before each heartbeat.

        Uses the non-strict resolver so a corrupt or invalid state file can
        never take the heartbeat offline or drop the resident inference
        capability. Any capability change (open/close of the training window)
        is logged without echoing credentials.
        """
        if self.config.auth_mode == "r12c":
            capabilities = [WorkerCapability.LLM_INFERENCE.value]
        else:
            capabilities = resolve_capabilities(self.capabilities_path, strict=False)
        if capabilities != self._last_capabilities:
            self.logger.info("Worker capabilities changed: %s -> %s", self._last_capabilities, capabilities)
            self._last_capabilities = capabilities
        return capabilities

    def _metadata(self, state: dict[str, Any], status: WorkerStatus) -> dict[str, Any]:
        gpu = state["gpu"] or {}
        healthy = state["local_inference"]["status"] == "online"
        loaded = self.config.local_model_alias if healthy else None
        capabilities = capabilities_to_enums(self._resolve_capabilities())
        metadata = {
            "status": status,
            "capabilities": capabilities,
            "gpu_name": gpu.get("name"),
            "gpu_count": 1 if gpu else None,
            "vram_total_mb": gpu.get("vram_total_mb"),
            "vram_used_mb": gpu.get("vram_used_mb"),
            "vram_free_mb": max(0, gpu["vram_total_mb"] - gpu["vram_used_mb"]) if gpu else None,
            "loaded_model": self.config.local_model_source if loaded else None,
            "model_version": self.config.local_model_revision if loaded else None,
            "model_alias": loaded,
        }
        if self.config.auth_mode == "r12c":
            verified = state["local_inference"].get("gpu_verified", False)
            inference_status = ("running" if self.current_job else "available") if healthy and verified else (
                "installed" if healthy else (
                "not_configured" if self.config.local_model_source == "UNCONFIGURED" else "faulted"
                )
            )
            capability_statuses = (
                {WorkerCapability.LLM_INFERENCE: inference_status}
                if WorkerCapability.LLM_INFERENCE in capabilities else {}
            )
            if self.config.r12c_capability_inventory:
                capability_statuses.update({
                    WorkerCapability.LLM_TRAINING: "unauthorized",
                    WorkerCapability.MODEL_TRAINING_QLORA: "unauthorized",
                    WorkerCapability.ASR: "not_configured",
                    WorkerCapability.TTS: "not_configured",
                    WorkerCapability.VISION: "not_configured",
                })
            metadata.update(
                capability_statuses=capability_statuses,
                gpu_count=gpu.get("count"),
                vram_free_mb=gpu.get("vram_free_mb"),
                gpu_utilization_percent=gpu.get("utilization_percent"),
                gpu_temperature_c=gpu.get("temperature_c"),
                current_task_id=self.current_job,
                service_version=state["commit"],
                last_error_category=(
                    "gpu_unavailable" if not gpu else
                    "health_check_failed" if self.model_readiness is not None and not healthy else None
                ),
            )
        return metadata

    async def run_once(self) -> str:
        if self.cloud is None:
            raise RuntimeError("Cloud client is not configured")
        state = await self.status()
        if not self.registered:
            registration_type = R12CWorkerRegisterRequest if self.config.auth_mode == "r12c" else WorkerRegisterRequest
            registration = registration_type(
                worker_id=self.config.worker_id,
                **self._metadata(state, WorkerStatus.REGISTERING),
            )
            if self.config.auth_mode == "r12c":
                response = await self.register_worker(registration)
            else:
                response = await self.cloud.register(registration)
            self.heartbeat_interval_seconds = min(60, max(5, response.heartbeat_interval_seconds))
            self.registered = True
        heartbeat_status = WorkerStatus.ONLINE if state["local_inference"]["status"] == "online" else WorkerStatus.DEGRADED
        heartbeat_type = R12CWorkerHeartbeatRequest if self.config.auth_mode == "r12c" else WorkerHeartbeatRequest
        await self.cloud.heartbeat(
            self.config.worker_id,
            heartbeat_type(**self._metadata(state, heartbeat_status)),
        )
        if heartbeat_status != WorkerStatus.ONLINE:
            return "LOCAL_INFERENCE_UNAVAILABLE"
        if self.config.r12c_exact_only:
            return "SPECIFIC_JOB_REQUIRED"
        claim = await self.cloud.claim_inference_job(self.config.worker_id)
        if claim is None:
            return "NO_JOB_AVAILABLE"
        return await self.execute_inference_job(claim)

    async def run_specific_once(self, job_id: UUID) -> str:
        if self.config.auth_mode != "r12c" or not self.config.r12c_exact_only:
            raise ValueError("R12C_EXACT_ONLY_REQUIRED")
        if self.cloud is None or not self.registered:
            raise CloudProtocolError("Existing R12C worker identity is required")
        if self.model_readiness is None:
            raise CloudProtocolError("Verified model readiness is required")
        state = await self.status()
        healthy = state["local_inference"]["status"] == "online"
        status = WorkerStatus.ONLINE if healthy else WorkerStatus.DEGRADED
        await self.cloud.heartbeat(
            self.config.worker_id, R12CWorkerHeartbeatRequest(**self._metadata(state, status))
        )
        if not healthy:
            return "LOCAL_INFERENCE_UNAVAILABLE"
        try:
            claim = await self.cloud.claim_specific_inference_job(self.config.worker_id, job_id)
        except CloudUnavailableError:
            observed = await self.cloud.get_exact_only_inference_job(self.config.worker_id, job_id)
            if observed.id != job_id or observed.target_worker_id != self.config.worker_id:
                raise CloudProtocolError("Uncertain claim resolved to a different job or worker")
            if observed.status == InferenceJobStatus.CLAIMED:
                if observed.claimed_by_worker_id != self.config.worker_id:
                    raise CloudProtocolError("Uncertain claim is held by a different worker")
                if self._valid_observed_lease(observed):
                    return "CLAIM_TOKEN_LOST_LEASE_ACTIVE"
                return "CLAIM_TOKEN_LOST_LEASE_EXPIRED"
            return "CLAIM_OUTCOME_UNCERTAIN"
        if claim is None:
            return "NO_JOB_AVAILABLE"
        if claim.payload.job_type != "r12c_exact_only":
            raise CloudProtocolError("Claimed job is not an R12C exact-only test task")
        return await self.execute_inference_job(claim)

    async def execute_inference_job(self, claim: InferenceJobClaim) -> str:
        job_id = str(claim.id)
        self.current_job = job_id
        try:
            if self.config.auth_mode == "r12c" and self._r12c_lease_remaining(claim) <= 0:
                self._write_log(job_id, "failed", "Claim lease expired or invalid")
                return "LEASE_EXPIRED_OR_INVALID"
            if claim.worker_id != self.config.worker_id:
                return await self._fail_claim(claim, InferenceErrorCode.MODEL_MISMATCH, "Claim is assigned to another worker")
            if claim.model_alias and claim.model_alias != self.config.local_model_alias:
                return await self._fail_claim(claim, InferenceErrorCode.MODEL_MISMATCH, "Local model alias does not satisfy the job requirement")
            if claim.model_version_requirement and claim.model_version_requirement != self.config.local_model_revision:
                return await self._fail_claim(claim, InferenceErrorCode.MODEL_MISMATCH, "Local model version does not satisfy the job requirement")
            try:
                generation = self.inference.generate(
                    claim.payload.messages, self.config.local_model_alias, claim.payload.response_schema
                )
                if self.config.auth_mode == "r12c":
                    result_data = await asyncio.wait_for(generation, self._r12c_lease_remaining(claim))
                else:
                    result_data = await generation
            except TimeoutError:
                if self.config.auth_mode != "r12c":
                    raise
                self._write_log(job_id, "failed", "Claim lease expired during inference")
                return "LEASE_EXPIRED_OR_INVALID"
            except LocalInferenceUnavailable:
                return await self._fail_claim(claim, InferenceErrorCode.MODEL_UNAVAILABLE, "Local inference service is unavailable")
            except LocalInferenceInvalidResult:
                return await self._fail_claim(claim, InferenceErrorCode.INVALID_RESULT, "Local inference output did not match the structured response contract")
            result = InferenceJobResult(
                structured_output=result_data["structured_output"],
                inference_ms=result_data["latency_ms"],
                model=self.config.local_model_source,
                model_version=self.config.local_model_revision,
                engine="llama_cpp",
            )
            request = InferenceJobCompleteRequest(
                worker_id=self.config.worker_id,
                claim_token=claim.claim_token,
                result=result,
            )
            if self.config.auth_mode == "r12c" and self._r12c_lease_remaining(claim) <= 0:
                self._write_log(job_id, "failed", "Claim lease expired before completion")
                return "LEASE_EXPIRED_OR_INVALID"
            if self.config.auth_mode == "r12c" and self.config.r12c_exact_only:
                await self._complete_exact_with_recovery(claim, request)
            else:
                await self.cloud.complete_inference_job(job_id, request)
            self._write_log(job_id, "succeeded", "Local inference completed; response content omitted")
            return "succeeded"
        except CloudWorkerError:
            raise
        except Exception:
            self._write_log(job_id, "failed", "Local inference job failed")
            return await self._fail_claim(claim, InferenceErrorCode.INFERENCE_ERROR, "Local inference job failed")
        finally:
            self.current_job = None

    async def _fail_claim(self, claim: InferenceJobClaim, code: InferenceErrorCode, message: str) -> str:
        if self.cloud is None:
            raise RuntimeError("Cloud client is not configured")
        if self.config.auth_mode == "r12c" and self._r12c_lease_remaining(claim) <= 0:
            self._write_log(str(claim.id), "failed", "Claim lease expired before failure report")
            return "LEASE_EXPIRED_OR_INVALID"
        request = InferenceJobFailRequest(
            worker_id=self.config.worker_id,
            claim_token=claim.claim_token,
            error_code=code,
            error_message=message,
        )
        await self.cloud.fail_inference_job(str(claim.id), request)
        self._write_log(str(claim.id), "failed", message)
        return "failed"

    async def _complete_exact_with_recovery(
        self, claim: InferenceJobClaim, request: InferenceJobCompleteRequest,
    ) -> None:
        if self.cloud is None:
            raise RuntimeError("Cloud client is not configured")
        try:
            observed = await self.cloud.complete_inference_job(str(claim.id), request)
        except CloudUnavailableError:
            observed = await self.cloud.get_exact_only_inference_job(self.config.worker_id, claim.id)
            self._validate_exact_job_binding(observed, claim)
            if (
                observed.status == InferenceJobStatus.CLAIMED and self._valid_observed_lease(observed)
                and self._r12c_lease_remaining(claim) > 0
            ):
                try:
                    observed = await self.cloud.complete_inference_job(str(claim.id), request)
                except CloudUnavailableError:
                    observed = await self.cloud.get_exact_only_inference_job(self.config.worker_id, claim.id)
        self._validate_exact_job_binding(observed, claim)
        if observed.status != InferenceJobStatus.SUCCEEDED or observed.result != request.result:
            raise CloudProtocolError("Completion outcome is unconfirmed or does not match the submitted result")

    def _validate_exact_job_binding(self, observed: InferenceJobInfo, claim: InferenceJobClaim) -> None:
        if (
            observed.id != claim.id or observed.request_id != claim.request_id or observed.trace_id != claim.trace_id
            or observed.target_worker_id != self.config.worker_id
            or observed.claimed_by_worker_id != self.config.worker_id
        ):
            raise CloudProtocolError("Exact job response does not match the original claim")

    @staticmethod
    def _valid_observed_lease(job: InferenceJobInfo) -> bool:
        expiry = job.lease_expires_at
        return expiry is not None and expiry.tzinfo is not None and expiry.utcoffset() is not None and expiry > datetime.now(UTC)

    @staticmethod
    def _r12c_lease_remaining(claim: InferenceJobClaim) -> float:
        expiry = claim.lease_expires_at
        if expiry.tzinfo is None or expiry.utcoffset() is None:
            return 0
        return (expiry - datetime.now(UTC)).total_seconds()

    def mock_train_local(self) -> dict[str, Any]:
        job_id = f"mock-train-{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}"
        body = {
            "task": "mock_train",
            "integration": "LOCAL_ONLY",
            "real_training": False,
            "weights_changed": False,
            "synthetic_steps": 3,
            "synthetic_loss": [1.0, 0.75, 0.5],
        }
        artifact = self._write_artifact(job_id, "mock-training-manifest", body)
        self._write_log(job_id, "succeeded", "Local mock training dry-run completed; no weights were changed")
        return {**body, "artifact": artifact}

    def mock_eval_local(self, cases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        cases = cases or [
            {"case_id": "synthetic-pass", "expected": "pass", "actual": "pass"},
            {"case_id": "synthetic-fail", "expected": "pass", "actual": "fail"},
        ]
        results = []
        for index, case in enumerate(cases):
            passed = case.get("passed")
            if not isinstance(passed, bool):
                passed = case.get("expected") == case.get("actual")
            results.append({"case_id": str(case.get("case_id", f"case-{index + 1}"))[:128], "passed": passed, "latency_ms": 1})
        pass_count = sum(item["passed"] for item in results)
        fail_count = len(results) - pass_count
        return {
            "integration": "LOCAL_ONLY",
            "score": pass_count / len(results) if results else 0,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "cases": results,
        }

    def _write_artifact(self, job_id: str, label: str, body: dict) -> dict:
        safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", job_id)[:80] or "job"
        self.config.artifact_root.mkdir(parents=True, exist_ok=True)
        artifact_path = self.config.artifact_root / f"{safe_id}-{label}.json"
        encoded = json.dumps(body, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")
        artifact_path.write_bytes(encoded)
        return {
            "name": artifact_path.name,
            "kind": label,
            "relative_path": artifact_path.name,
            "media_type": "application/json",
            "size_bytes": len(encoded),
            "sha256": hashlib.sha256(encoded).hexdigest(),
        }

    def _write_log(self, job_id: str, status: str, summary: str) -> None:
        self.config.log_root.mkdir(parents=True, exist_ok=True)
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "worker_id": self.config.worker_id,
            "job_id": re.sub(r"[^A-Za-z0-9._-]", "_", job_id)[:80],
            "status": status,
            "summary": summary,
        }
        with (self.config.log_root / "worker-jobs.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(redact(entry), ensure_ascii=True) + "\n")

    def _gpu_status(self) -> dict | None:
        if self.config.auth_mode == "r12c":
            return self._r12c_gpu_status()
        try:
            probe = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version", "--format=csv,noheader,nounits"],
                capture_output=True,
                check=True,
                text=True,
                timeout=4,
            )
            fields = [item.strip() for item in probe.stdout.splitlines()[0].split(",")]
            if len(fields) != 4:
                return None
            return {
                "name": fields[0],
                "vram_total_mb": int(fields[1]),
                "vram_used_mb": int(fields[2]),
                "driver": fields[3],
            }
        except (OSError, subprocess.SubprocessError, IndexError, ValueError):
            return None

    def _r12c_gpu_status(self) -> dict | None:
        try:
            probe = subprocess.run(
                [
                    "nvidia-smi",
                    "--query-gpu=index,name,memory.total,memory.used,memory.free,driver_version,"
                    "utilization.gpu,temperature.gpu,power.draw",
                    "--format=csv,noheader,nounits",
                ],
                capture_output=True,
                check=True,
                text=True,
                timeout=4,
            )
            rows = list(csv.reader(probe.stdout.splitlines()))
            if not rows or any(len(row) != 9 for row in rows):
                raise ValueError("invalid NVIDIA telemetry")
            index, name, total, used, free, driver, utilization, temperature, power = (
                item.strip() for item in rows[0]
            )

            def optional_float(value: str) -> float | None:
                if value.upper() in {"N/A", "[N/A]", "[NOT SUPPORTED]"}:
                    return None
                return float(value)

            return {
                "index": int(index),
                "name": name,
                "count": len(rows),
                "vram_total_mb": int(total),
                "vram_used_mb": int(used),
                "vram_free_mb": int(free),
                "driver": driver,
                "utilization_percent": optional_float(utilization),
                "temperature_c": optional_float(temperature),
                "power_w": optional_float(power),
            }
        except (OSError, subprocess.SubprocessError, IndexError, ValueError, csv.Error):
            self.logger.warning("R12C_GPU_TELEMETRY_UNAVAILABLE")
            return None

    def _git_value(self, field: str) -> str | None:
        args = ["git", "-C", str(self.repo_root), "rev-parse", "--abbrev-ref", "HEAD"]
        if field == "commit":
            args = ["git", "-C", str(self.repo_root), "rev-parse", "HEAD"]
        try:
            result = subprocess.run(args, capture_output=True, check=True, text=True, timeout=3)
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip() or None


async def close_runtime(runtime: LocalWorkerRuntime) -> None:
    await runtime.inference.aclose()
    if runtime.cloud is not None:
        await runtime.cloud.aclose()
