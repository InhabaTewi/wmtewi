from urllib.parse import quote
from typing import Literal
from uuid import UUID

import httpx
from pydantic import BaseModel, ValidationError

from apps.local_model_worker.config import WorkerConfig
from apps.local_model_worker.r12c_schemas import (
    WorkerControlTaskDispatch,
    WorkerControlTaskRead,
    WorkerControlTaskResultRequest,
)
from packages.schemas.eval_batch import (
    EvalBatchActivateRequest,
    EvalBatchActivationRead,
    EvalBatchRead,
)
from packages.schemas.inference import (
    InferenceJobClaim,
    InferenceJobClaimRequest,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobInfo,
)
from packages.schemas.worker import (
    WorkerHeartbeatRequest,
    WorkerHeartbeatResponse,
    WorkerInfo,
    WorkerRegisterRequest,
    WorkerRegisterResponse,
)

CLAIM_READ_MARGIN_SECONDS = 15.0


def build_api_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}/api/{path.lstrip('/')}"


def preview_api_urls(base_url: str, worker_id: str) -> dict[str, str]:
    if not base_url:
        return {}
    return {
        "GET workers": build_api_url(base_url, "workers"),
        "POST register": build_api_url(base_url, "workers/register"),
        "POST heartbeat": build_api_url(base_url, f"workers/{quote(worker_id, safe='._-')}/heartbeat"),
        "POST claim": build_api_url(base_url, "inference/jobs/claim"),
    }


class CloudWorkerError(RuntimeError):
    pass


class CloudUnavailableError(CloudWorkerError):
    pass


class CloudAuthenticationError(CloudWorkerError):
    pass


class CloudProtocolError(CloudWorkerError):
    pass


class WorkerCloudClient:
    """Client for the currently implemented registry and local-inference API only."""

    def __init__(
        self,
        config: WorkerConfig,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        client: httpx.AsyncClient | None = None,
        verify: bool = True,
        credential_kind: Literal["legacy", "bootstrap", "worker"] = "legacy",
    ) -> None:
        self.config = config
        if config.auth_mode == "r12c" and credential_kind not in {"bootstrap", "worker"}:
            raise CloudAuthenticationError("R12C requires an explicit credential kind")
        self._credential_kind = credential_kind
        self.base_url = config.cloud_base_url.rstrip("/")
        self.verify_ssl = verify
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.job_timeout_seconds, connect=config.connect_timeout_seconds),
            transport=transport,
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
            verify=verify,
        )
        self._owns_client = client is None

    def _url(self, path: str) -> str:
        return build_api_url(self.base_url, path)

    async def register(self, request: WorkerRegisterRequest) -> WorkerRegisterResponse:
        self._require_r12c_kind("bootstrap")
        self._require_r12c_identity(request.worker_id)
        response = await self._request("POST", "workers/register", request)
        return self._validate(response, WorkerRegisterResponse)

    async def heartbeat(self, worker_id: str, request: WorkerHeartbeatRequest) -> WorkerHeartbeatResponse:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        path = f"workers/{quote(worker_id, safe='._-')}/heartbeat"
        response = await self._request("POST", path, request)
        return self._validate(response, WorkerHeartbeatResponse)

    async def list_workers(self) -> list[WorkerInfo]:
        response = await self._request("GET", "workers")
        try:
            payload = response.json()
            return [WorkerInfo.model_validate(item) for item in payload]
        except (TypeError, ValueError, ValidationError) as exc:
            raise CloudProtocolError("Cloud returned an invalid Worker Registry response") from exc

    async def get_worker(self, worker_id: str) -> WorkerInfo:
        response = await self._request("GET", f"workers/{quote(worker_id, safe='._-')}")
        return self._validate(response, WorkerInfo)

    async def claim_control_task(self, worker_id: str) -> WorkerControlTaskDispatch | None:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        path = f"workers/{quote(worker_id, safe='._-')}/control-tasks/claim"
        response = await self._request("POST", path, allow_empty=True)
        if response.status_code == 204:
            return None
        return self._validate(response, WorkerControlTaskDispatch)

    async def submit_control_result(
        self, worker_id: str, task_id: str, request: WorkerControlTaskResultRequest
    ) -> WorkerControlTaskRead:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        path = f"workers/{quote(worker_id, safe='._-')}/control-tasks/{quote(task_id, safe='')}/result"
        response = await self._request("POST", path, request)
        return self._validate(response, WorkerControlTaskRead)

    async def claim_inference_job(
        self, worker_id: str, *, wait_seconds: float = 0, batch_id: str | None = None
    ) -> InferenceJobClaim | None:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        if self.config.auth_mode == "r12c" and (
            self.config.r12c_isolated_claim_tunnel or self.config.r12c_exact_only
        ):
            raise CloudProtocolError("R12C exact-only mode requires a specific inference job")
        request = InferenceJobClaimRequest(worker_id=worker_id, wait_seconds=wait_seconds, batch_id=batch_id)
        # A claim only blocks for wait_seconds; a connection left dead by a Core restart must not
        # stall the claim loop for the full inference timeout while heartbeats still succeed.
        timeout = httpx.Timeout(
            min(self.config.job_timeout_seconds, wait_seconds + CLAIM_READ_MARGIN_SECONDS),
            connect=self.config.connect_timeout_seconds,
        )
        response = await self._request(
            "POST", "inference/jobs/claim", request, allow_empty=True, exclude_none=True, timeout=timeout
        )
        if response.status_code == 204:
            return None
        return self._validate(response, InferenceJobClaim)

    async def claim_specific_inference_job(self, worker_id: str, job_id: UUID) -> InferenceJobClaim | None:
        if self.config.auth_mode != "r12c":
            raise CloudAuthenticationError("Specific inference claims require an R12C worker credential")
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        if not isinstance(job_id, UUID):
            raise ValueError("A UUID is required for a specific inference job")
        request = InferenceJobClaimRequest(worker_id=worker_id)
        action = "claim-exact-only" if self.config.r12c_exact_only else "claim"
        response = await self._request(
            "POST", f"inference/jobs/{job_id}/{action}", request, allow_empty=True, exclude_none=True
        )
        if response.status_code == 204:
            return None
        claim = self._validate(response, InferenceJobClaim)
        if claim.id != job_id or claim.worker_id != worker_id:
            raise CloudProtocolError("Cloud returned a claim for a different job or worker")
        return claim

    async def get_exact_only_inference_job(self, worker_id: str, job_id: UUID) -> InferenceJobInfo:
        if self.config.auth_mode != "r12c" or not self.config.r12c_exact_only:
            raise CloudAuthenticationError("Exact-only job reads require an R12C exact-only worker")
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        response = await self._request(
            "GET", f"inference/jobs/{job_id}/exact-only", params={"worker_id": worker_id}
        )
        job = self._validate(response, InferenceJobInfo)
        if job.id != job_id or job.target_worker_id != worker_id:
            raise CloudProtocolError("Cloud returned a job for a different ID or worker")
        return job

    async def list_r12c10_test_jobs(self, worker_id: str) -> list[UUID]:
        if self.config.auth_mode != "r12c" or not self.config.r12c_exact_only:
            raise CloudAuthenticationError("C10 discovery requires an R12C exact-only worker")
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        response = await self._request("GET", f"workers/{quote(worker_id, safe='._-')}/r12c10-jobs")
        try:
            payload = response.json()
            if not isinstance(payload, list) or len(payload) > 20 or any(not isinstance(value, str) for value in payload):
                raise ValueError("Invalid job list")
            jobs = [UUID(value) for value in payload]
            if len(set(jobs)) != len(jobs):
                raise ValueError("Duplicate job IDs")
            return jobs
        except (TypeError, ValueError) as exc:
            raise CloudProtocolError("Cloud returned an invalid C10 test job list") from exc

    async def list_eval_batches(self, worker_id: str) -> list[EvalBatchRead]:
        response = await self._request("GET", "eval/batches", params={"worker_id": worker_id})
        try:
            payload = response.json()
            return [EvalBatchRead.model_validate(item) for item in payload]
        except (TypeError, ValueError, ValidationError) as exc:
            raise CloudProtocolError("Cloud returned an invalid Eval Batch response") from exc

    async def activate_eval_batch(self, batch_id: str, worker_id: str) -> EvalBatchActivationRead:
        request = EvalBatchActivateRequest(worker_id=worker_id)
        path = f"eval/batches/{quote(batch_id, safe='')}/activate"
        response = await self._request("POST", path, request)
        return self._validate(response, EvalBatchActivationRead)

    async def get_inference_job(self, worker_id: str, job_id: UUID) -> InferenceJobInfo:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(worker_id)
        response = await self._request(
            "GET", f"inference/jobs/{job_id}", params={"worker_id": worker_id}
        )
        job = self._validate(response, InferenceJobInfo)
        if job.id != job_id or job.target_worker_id != worker_id:
            raise CloudProtocolError("Cloud returned a job for a different ID or worker")
        return job

    async def complete_inference_job(self, job_id: str, request: InferenceJobCompleteRequest) -> InferenceJobInfo:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(request.worker_id)
        path = f"inference/jobs/{quote(job_id, safe='')}/complete"
        response = await self._request("POST", path, request)
        return self._validate(response, InferenceJobInfo)

    async def fail_inference_job(self, job_id: str, request: InferenceJobFailRequest) -> InferenceJobInfo:
        self._require_r12c_kind("worker")
        self._require_r12c_identity(request.worker_id)
        path = f"inference/jobs/{quote(job_id, safe='')}/fail"
        response = await self._request("POST", path, request)
        return self._validate(response, InferenceJobInfo)

    def validate_new_worker_token(self, token: str) -> None:
        if self.config.auth_mode != "r12c" or self._credential_kind != "bootstrap" or not token or not token.strip():
            raise CloudAuthenticationError("R12C worker credential is required")
        if self._client.headers.get("Authorization") == f"Bearer {token}":
            raise CloudAuthenticationError("R12C worker credential must differ from bootstrap")

    def use_worker_token(self, token: str) -> None:
        self.validate_new_worker_token(token)
        self._client.headers["Authorization"] = f"Bearer {token}"
        self._credential_kind = "worker"

    def _require_r12c_kind(self, kind: Literal["bootstrap", "worker"]) -> None:
        if self.config.auth_mode == "r12c" and self._credential_kind != kind:
            raise CloudAuthenticationError(f"R12C requires {kind} credentials for this operation")

    def _require_r12c_identity(self, worker_id: str) -> None:
        if self.config.auth_mode == "r12c" and worker_id != self.config.worker_id:
            raise CloudAuthenticationError("R12C worker identity does not match the configured identity")

    async def _request(
        self,
        method: str,
        path: str,
        payload: BaseModel | None = None,
        *,
        allow_empty: bool = False,
        exclude_none: bool = False,
        params: dict | None = None,
        timeout: httpx.Timeout | None = None,
    ) -> httpx.Response:
        if (
            self.config.auth_mode == "r12c"
            and self._credential_kind == "bootstrap"
            and (method, path) != ("POST", "workers/register")
        ):
            raise CloudAuthenticationError("R12C bootstrap credentials are restricted to registration")
        extra = {"timeout": timeout} if timeout is not None else {}
        try:
            response = await self._client.request(
                method,
                self._url(path),
                params=params,
                json=payload.model_dump(mode="json", exclude_none=exclude_none) if payload is not None else None,
                **extra,
            )
        except httpx.TimeoutException as exc:
            raise CloudUnavailableError("Cloud request timed out") from exc
        except httpx.RequestError as exc:
            raise CloudUnavailableError("Cloud request failed") from exc
        if response.status_code in {401, 403}:
            raise CloudAuthenticationError("Cloud rejected worker credentials")
        if response.status_code in {408, 429, 500, 502, 503, 504}:
            raise CloudUnavailableError(f"Cloud returned HTTP {response.status_code}")
        if response.status_code == 404:
            raise CloudProtocolError("Cloud Worker API route or resource was not found")
        if response.status_code == 409:
            if self.config.auth_mode == "r12c":
                raise CloudProtocolError("Cloud returned HTTP 409")
            raise CloudProtocolError("Cloud rejected the inference job lease")
        if response.status_code == 204 and allow_empty:
            return response
        if not response.is_success:
            raise CloudProtocolError(f"Cloud returned HTTP {response.status_code}")
        return response

    @staticmethod
    def _validate(response: httpx.Response, schema):
        try:
            return schema.model_validate(response.json())
        except (TypeError, ValueError, ValidationError) as exc:
            raise CloudProtocolError("Cloud returned a response that did not match the worker contract") from exc

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
