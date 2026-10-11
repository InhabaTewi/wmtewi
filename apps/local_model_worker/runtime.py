import asyncio
import hashlib
import json
import re
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from apps.local_model_worker.client import CloudWorkerError, WorkerCloudClient
from apps.local_model_worker.config import WorkerConfig


SENSITIVE_KEY = re.compile(r"token|password|cookie|session|authorization|private.?key|provider.?key|api.?key|secret", re.I)
SENSITIVE_VALUE = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+|((?:api[_-]?key|token|password)\s*[:=]\s*)[^\s,;]+")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: "<redacted>" if SENSITIVE_KEY.search(str(key)) else redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return SENSITIVE_VALUE.sub(lambda match: (match.group(1) or match.group(2) or "") + "<redacted>", value)
    return value


class LocalInferenceUnavailable(RuntimeError):
    pass


class LocalInferenceClient:
    def __init__(
        self,
        config: WorkerConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = config.local_inference_base_url.rstrip("/")
        headers = {}
        if config.local_inference_api_key_file and config.local_inference_api_key_file.is_file():
            api_key = config.local_inference_api_key_file.read_text(encoding="utf-8").strip()
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.job_timeout_seconds, connect=config.connect_timeout_seconds),
            transport=transport,
            headers=headers,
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

    async def health(self) -> tuple[bool, list[str]]:
        try:
            models = await self.models()
        except LocalInferenceUnavailable:
            return False, []
        return bool(models), [model["id"] for model in models]

    async def generate(self, messages: list[dict[str, str]], model_id: str | None = None) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            response = await self._client.post(
                f"{self.base_url}/chat/completions",
                json={
                    "model": model_id or "inaba-local-qwen",
                    "messages": messages,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "max_tokens": 512,
                },
            )
        except httpx.RequestError as exc:
            raise LocalInferenceUnavailable("local inference request failed") from exc
        if not response.is_success:
            raise LocalInferenceUnavailable(f"local inference returned HTTP {response.status_code}")
        try:
            body = response.json()
            choice = body["choices"][0]["message"]["content"]
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise LocalInferenceUnavailable("local inference returned an invalid completion") from exc
        model = body.get("model") or model_id or "unknown"
        return {
            "response": choice,
            "model_id": model,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "fallback_used": False,
        }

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
    ) -> None:
        self.config = config
        self.cloud = cloud
        self.inference = inference
        self.repo_root = repo_root or Path(__file__).resolve().parents[2]
        self.current_job: str | None = None

    async def status(self) -> dict[str, Any]:
        healthy, model_ids = await self.inference.health()
        return {
            "worker_id": self.config.worker_id,
            "hostname": socket.gethostname(),
            "branch": self._git_value("branch"),
            "commit": self._git_value("commit"),
            "gpu": self._gpu_status(),
            "local_inference": {"status": "online" if healthy else "offline", "models": model_ids},
            "capabilities": list(self.config.capabilities),
            "current_job": self.current_job,
            "queue_status": "polling" if self.cloud else "offline",
        }

    async def run_once(self) -> str:
        if self.cloud is None:
            raise RuntimeError("Cloud client is not configured")
        status = await self.status()
        await self.cloud.register(status)
        await self.cloud.heartbeat(status)
        job = await self.cloud.poll_job(self.config.worker_id)
        if job is None:
            return "idle"
        return await self.execute_job(job)

    async def execute_job(self, job: dict[str, Any]) -> str:
        job_id = job.get("id", job.get("job_id"))
        task_type = job.get("type", job.get("task_type", job.get("kind", "")))
        if not isinstance(job_id, (str, int)) or not str(job_id) or not isinstance(task_type, str):
            raise ValueError("Cloud job is missing a valid id or type")
        job_id = str(job_id)
        task_type = task_type.strip().lower().replace("-", "_")
        payload = job.get("payload") or {}
        if not isinstance(payload, dict):
            await self._fail(job_id, "INVALID_JOB", "Job payload must be an object")
            return "failed"

        self.current_job = job_id
        started = time.perf_counter()
        try:
            await self._progress(job_id, 0, "running")
            if task_type == "mock_train":
                result, artifacts, summary = await self._mock_train(job_id, payload)
            elif task_type == "mock_eval":
                result, artifacts, summary = await self._mock_eval(payload)
            elif task_type in {"local_inference", "inference"}:
                result = await self._local_inference(payload)
                artifacts, summary = [], "Local inference completed"
            else:
                await self._fail(job_id, "UNSUPPORTED_TASK", "Task type is not supported by this worker")
                return "failed"

            for artifact in artifacts:
                await self.cloud.register_artifact({"worker_id": self.config.worker_id, "job_id": job_id, **artifact})
            result["duration_ms"] = round((time.perf_counter() - started) * 1000)
            await self._progress(job_id, 100, "succeeded")
            await self.cloud.job_log(job_id, {"worker_id": self.config.worker_id, "level": "info", "summary": summary})
            self._write_log(job_id, "succeeded", summary)
            await self.cloud.complete_job(
                job_id,
                {
                    "worker_id": self.config.worker_id,
                    "status": "succeeded",
                    "result": result,
                    "logs_summary": summary,
                    "artifacts": artifacts,
                },
            )
            return "succeeded"
        except CloudWorkerError:
            raise
        except LocalInferenceUnavailable:
            await self._fail(job_id, "LOCAL_INFERENCE_UNAVAILABLE", "Local inference service is unavailable")
            return "failed"
        except ValueError:
            await self._fail(job_id, "INVALID_JOB", "Job payload or worker capability is invalid")
            return "failed"
        except Exception:
            await self._fail(job_id, "TASK_EXECUTION_ERROR", "Worker task execution failed")
            return "failed"
        finally:
            self.current_job = None

    async def _mock_train(self, job_id: str, payload: dict) -> tuple[dict, list[dict], str]:
        if "mock_train" not in self.config.capabilities:
            raise ValueError("mock_train capability is disabled")
        await self._log(job_id, "Mock training started; no model weights will be changed")
        artifact = self._write_artifact(
            job_id,
            "mock-training-manifest",
            {
                "task": "mock_train",
                "real_training": False,
                "base_model": "not-loaded",
                "synthetic_steps": 3,
                "synthetic_loss": [1.0, 0.75, 0.5],
            },
        )
        return {"real_training": False, "synthetic_steps": 3}, [artifact], "Mock training completed; no weights were changed"

    async def _mock_eval(self, payload: dict) -> tuple[dict, list[dict], str]:
        if "mock_eval" not in self.config.capabilities:
            raise ValueError("mock_eval capability is disabled")
        cases = payload.get("cases", [])
        if not isinstance(cases, list):
            raise ValueError("mock_eval cases must be a list")
        results = []
        for index, case in enumerate(cases):
            if not isinstance(case, dict):
                continue
            expected = case.get("expected")
            actual = case.get("actual")
            passed = case.get("passed")
            if not isinstance(passed, bool):
                passed = expected == actual if expected is not None else False
            results.append(
                {
                    "case_id": str(case.get("case_id", f"case-{index + 1}"))[:128],
                    "passed": passed,
                    "latency_ms": 1,
                }
            )
        pass_count = sum(result["passed"] for result in results)
        fail_count = len(results) - pass_count
        score = pass_count / len(results) if results else 0.0
        result = {"score": score, "pass_count": pass_count, "fail_count": fail_count, "cases": results}
        return result, [], "Mock evaluation completed"

    async def _local_inference(self, payload: dict) -> dict:
        if "inference" not in self.config.capabilities:
            raise LocalInferenceUnavailable("inference capability is disabled")
        messages = payload.get("messages")
        if messages is None and isinstance(payload.get("prompt"), str):
            messages = [{"role": "user", "content": payload["prompt"]}]
        if not isinstance(messages, list) or not all(
            isinstance(item, dict) and isinstance(item.get("role"), str) and isinstance(item.get("content"), str)
            for item in messages
        ):
            raise ValueError("local inference requires a messages list or prompt")
        return await self.inference.generate(messages, payload.get("model_id"))

    async def _progress(self, job_id: str, progress: int, status: str) -> None:
        await self.cloud.job_heartbeat(
            job_id,
            {"worker_id": self.config.worker_id, "status": status, "progress": progress},
        )

    async def _log(self, job_id: str, summary: str) -> None:
        await self.cloud.job_log(job_id, {"worker_id": self.config.worker_id, "level": "info", "summary": summary})

    async def _fail(self, job_id: str, code: str, summary: str) -> None:
        await self.cloud.job_log(job_id, {"worker_id": self.config.worker_id, "level": "error", "summary": summary})
        self._write_log(job_id, "failed", summary)
        await self.cloud.fail_job(
            job_id,
            {"worker_id": self.config.worker_id, "error_code": code, "message": summary, "logs_summary": summary},
        )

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