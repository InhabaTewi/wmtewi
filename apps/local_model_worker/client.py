from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from apps.local_model_worker.config import WorkerConfig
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
    ) -> None:
        self.config = config
        self.base_url = config.cloud_base_url.rstrip("/")
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(config.job_timeout_seconds, connect=config.connect_timeout_seconds),
            transport=transport,
            headers={"Authorization": f"Bearer {token}"},
            trust_env=False,
        )
        self._owns_client = client is None

    def _url(self, path: str) -> str:
        return build_api_url(self.base_url, path)

    async def register(self, request: WorkerRegisterRequest) -> WorkerRegisterResponse:
        response = await self._request("POST", "workers/register", request)
        return self._validate(response, WorkerRegisterResponse)

    async def heartbeat(self, worker_id: str, request: WorkerHeartbeatRequest) -> WorkerHeartbeatResponse:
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

    async def claim_inference_job(
        self, worker_id: str, *, wait_seconds: float = 0, batch_id: str | None = None
    ) -> InferenceJobClaim | None:
        request = InferenceJobClaimRequest(worker_id=worker_id, wait_seconds=wait_seconds, batch_id=batch_id)
        response = await self._request("POST", "inference/jobs/claim", request, allow_empty=True, exclude_none=True)
        if response.status_code == 204:
            return None
        return self._validate(response, InferenceJobClaim)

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

    async def complete_inference_job(self, job_id: str, request: InferenceJobCompleteRequest) -> InferenceJobInfo:
        path = f"inference/jobs/{quote(job_id, safe='')}/complete"
        response = await self._request("POST", path, request)
        return self._validate(response, InferenceJobInfo)

    async def fail_inference_job(self, job_id: str, request: InferenceJobFailRequest) -> InferenceJobInfo:
        path = f"inference/jobs/{quote(job_id, safe='')}/fail"
        response = await self._request("POST", path, request)
        return self._validate(response, InferenceJobInfo)

    async def _request(
        self,
        method: str,
        path: str,
        payload: BaseModel | None = None,
        *,
        allow_empty: bool = False,
        exclude_none: bool = False,
        params: dict | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.request(
                method,
                self._url(path),
                params=params,
                json=payload.model_dump(mode="json", exclude_none=exclude_none) if payload is not None else None,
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
