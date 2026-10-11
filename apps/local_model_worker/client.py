from urllib.parse import quote

import httpx

from apps.local_model_worker.config import WorkerConfig


class CloudWorkerError(RuntimeError):
    pass


class CloudUnavailableError(CloudWorkerError):
    pass


class CloudAuthenticationError(CloudWorkerError):
    pass


class CloudProtocolError(CloudWorkerError):
    pass


class WorkerCloudClient:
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
        )
        self._owns_client = client is None

    async def register(self, status: dict) -> dict:
        return await self._request("POST", self.config.register_path, payload=status)

    async def heartbeat(self, status: dict) -> dict:
        return await self._request("POST", self.config.heartbeat_path, payload=status)

    async def poll_job(self, worker_id: str) -> dict | None:
        result = await self._request("GET", self.config.poll_path, params={"worker_id": worker_id}, allow_empty=True)
        if result is None or result.get("job") is None and result.get("id") is None:
            return None
        return result.get("job", result)

    async def job_heartbeat(self, job_id: str, payload: dict) -> dict:
        return await self._request("POST", self._job_path(self.config.job_heartbeat_path, job_id), payload=payload)

    async def job_log(self, job_id: str, payload: dict) -> dict:
        return await self._request("POST", self._job_path(self.config.job_log_path, job_id), payload=payload)

    async def complete_job(self, job_id: str, payload: dict) -> dict:
        return await self._request("POST", self._job_path(self.config.job_complete_path, job_id), payload=payload)

    async def fail_job(self, job_id: str, payload: dict) -> dict:
        return await self._request("POST", self._job_path(self.config.job_fail_path, job_id), payload=payload)

    async def register_artifact(self, payload: dict) -> dict:
        return await self._request("POST", self.config.artifact_register_path, payload=payload)

    def _job_path(self, template: str, job_id: str) -> str:
        return template.replace("{job_id}", quote(job_id, safe=""))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict | None = None,
        params: dict | None = None,
        allow_empty: bool = False,
    ) -> dict | None:
        try:
            response = await self._client.request(
                method,
                f"{self.base_url}/{path.lstrip('/')}",
                json=payload,
                params=params,
            )
        except httpx.TimeoutException as exc:
            raise CloudUnavailableError("Cloud request timed out") from exc
        except httpx.RequestError as exc:
            raise CloudUnavailableError("Cloud request failed") from exc
        if response.status_code in {401, 403}:
            raise CloudAuthenticationError("Cloud rejected worker credentials")
        if response.status_code in {408, 429, 500, 502, 503, 504}:
            raise CloudUnavailableError(f"Cloud returned HTTP {response.status_code}")
        if response.status_code == 204 and allow_empty:
            return None
        if not response.is_success:
            raise CloudProtocolError(f"Cloud returned HTTP {response.status_code}")
        if not response.content:
            return {} if not allow_empty else None
        try:
            result = response.json()
        except ValueError as exc:
            raise CloudProtocolError("Cloud returned invalid JSON") from exc
        if not isinstance(result, dict):
            raise CloudProtocolError("Cloud response must be a JSON object")
        return result

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()