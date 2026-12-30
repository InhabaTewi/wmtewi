"""Training Worker cloud client (T09-25D).

Wraps the configured worker-facing training endpoints:

    GET  /api/training/jobs                      (list, query: worker_id)
    POST /api/training/jobs/claim                (claim, query: worker_id, training_job_id)
    POST /api/training/jobs/{job_id}/start
    POST /api/training/jobs/{job_id}/progress    (also renews the lease + detects cancel)
    POST /api/training/jobs/{job_id}/complete
    POST /api/training/jobs/{job_id}/fail
    POST /api/training/jobs/{job_id}/adapter     (metadata-only registration, 201)

The class subclasses :class:`WorkerCloudClient` purely to reuse its battle-tested
``_request``/``_validate``/``aclose`` plumbing, the ``Authorization: Bearer`` header
injection, ``trust_env=False``, and its error taxonomy
(``CloudAuthenticationError`` / ``CloudUnavailableError`` / ``CloudProtocolError``).

Contract note: there is **no binary upload endpoint**. Adapter transfer is
out-of-band; the worker registers adapter *metadata* (sha256, size, storage
location, base model) via the ``adapter`` endpoint.
"""

from urllib.parse import quote
from pathlib import Path

import httpx

from apps.local_model_worker.client import CloudProtocolError, WorkerCloudClient, build_api_url
from apps.local_model_worker.config import WorkerConfig
from apps.local_model_worker.worker_capabilities import (
    CapabilityStateError,
    TRAINING_CAPABILITY,
    capabilities_to_enums,
    normalize_capabilities,
    resolve_capabilities,
)
from packages.schemas.training import (
    AdapterArtifactRead,
    AdapterRegisterRequest,
    TrainingCompleteRequest,
    TrainingFailRequest,
    TrainingJobClaim,
    TrainingJobRead,
    TrainingProgressRequest,
    TrainingStartRequest,
)
from packages.schemas.worker import (
    WorkerRegisterRequest,
    WorkerRegisterResponse,
    WorkerStatus,
)
from pydantic import ValidationError


def preview_training_api_urls(base_url: str, worker_id: str) -> dict[str, str]:
    if not base_url:
        return {}
    safe = quote(worker_id, safe="._-")
    return {
        "GET jobs": build_api_url(base_url, "training/jobs"),
        "POST claim": build_api_url(base_url, "training/jobs/claim"),
        "POST start": build_api_url(base_url, "training/jobs/{job_id}/start"),
        "POST progress": build_api_url(base_url, "training/jobs/{job_id}/progress"),
        "POST complete": build_api_url(base_url, "training/jobs/{job_id}/complete"),
        "POST fail": build_api_url(base_url, "training/jobs/{job_id}/fail"),
        "POST adapter": build_api_url(base_url, "training/jobs/{job_id}/adapter"),
    }


class TrainingWorkerCloudClient(WorkerCloudClient):
    """Client for the deployed worker-facing training API."""

    async def register_training_worker(
        self,
        *,
        worker_id: str,
        status: WorkerStatus = WorkerStatus.TRAINING,
        capabilities: list[str] | None = None,
        capabilities_path: Path | None = None,
    ) -> WorkerRegisterResponse:
        """Register this node as a QLoRA-training worker and obtain the
        per-worker credential used for claim/start/progress/complete/fail/adapter.

        The capability declaration is read from the **same unified shared state**
        consumed by the inference heartbeat, so the two processes can never
        diverge and re-introduce the last-writer-wins race. The declaration is a
        **union, not a replacement**: it keeps ``llm.inference`` alongside
        ``model.training.qlora`` so a training registration on the shared
        ``windows-rtx5090-01`` worker ID never drops the resident inference
        capability.

        ``model.training.qlora`` is only ever declared when it is present in the
        shared capability state; otherwise this method raises
        :class:`CapabilityStateError` (a training registration with a bare
        inference capability is a misconfiguration, not a valid training window).
        """
        if capabilities is None:
            resolved = resolve_capabilities(capabilities_path, strict=True)
        else:
            resolved = normalize_capabilities(capabilities)
        if TRAINING_CAPABILITY not in resolved:
            raise CapabilityStateError(
                "training capability is not enabled in the shared capability state"
            )
        return await self.register(
            WorkerRegisterRequest(
                worker_id=worker_id,
                status=status,
                capabilities=capabilities_to_enums(resolved),
            )
        )

    async def list_training_jobs(self, worker_id: str) -> list[TrainingJobRead]:
        response = await self._request("GET", "training/jobs", params={"worker_id": worker_id})
        try:
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("expected a JSON list")
            return [TrainingJobRead.model_validate(item) for item in payload]
        except (TypeError, ValueError, ValidationError) as exc:
            raise CloudProtocolError("Cloud returned an invalid Training Job list response") from exc

    async def claim_training_job(self, worker_id: str, training_job_id: str) -> TrainingJobClaim | None:
        # R1 contract: the claim endpoint is *targeted* — the worker names the
        # exact job it wants via the required ``training_job_id`` query param.
        response = await self._request(
            "POST",
            "training/jobs/claim",
            params={"worker_id": worker_id, "training_job_id": training_job_id},
            allow_empty=True,
        )
        if response.status_code == 204:
            return None
        # The deployed route may return 200 with an empty/null body when no job
        # is queued. Treat that identically to "nothing to claim".
        body = response.text.strip()
        if not body or body in {"null", "{}", "[]"}:
            return None
        return self._validate(response, TrainingJobClaim)

    async def start_training_job(self, job_id: str, request: TrainingStartRequest) -> TrainingJobRead:
        path = f"training/jobs/{quote(job_id, safe='')}/start"
        response = await self._request("POST", path, request)
        return self._validate(response, TrainingJobRead)

    async def report_training_progress(self, job_id: str, request: TrainingProgressRequest) -> TrainingJobRead:
        path = f"training/jobs/{quote(job_id, safe='')}/progress"
        response = await self._request("POST", path, request)
        return self._validate(response, TrainingJobRead)

    async def complete_training_job(self, job_id: str, request: TrainingCompleteRequest) -> TrainingJobRead:
        path = f"training/jobs/{quote(job_id, safe='')}/complete"
        response = await self._request("POST", path, request)
        return self._validate(response, TrainingJobRead)

    async def fail_training_job(self, job_id: str, request: TrainingFailRequest) -> TrainingJobRead:
        path = f"training/jobs/{quote(job_id, safe='')}/fail"
        response = await self._request("POST", path, request)
        return self._validate(response, TrainingJobRead)

    async def register_training_adapter(self, job_id: str, request: AdapterRegisterRequest) -> AdapterArtifactRead:
        path = f"training/jobs/{quote(job_id, safe='')}/adapter"
        response = await self._request("POST", path, request)
        return self._validate(response, AdapterArtifactRead)

    @staticmethod
    def build(worker_config: WorkerConfig, token: str) -> "TrainingWorkerCloudClient":
        """Build a client bound to a concrete worker config + bearer token."""
        return TrainingWorkerCloudClient(worker_config, token, verify=True)

    @classmethod
    def from_values(
        cls,
        *,
        worker_id: str,
        cloud_base_url: str,
        token: str,
        transport: httpx.AsyncBaseTransport | None = None,
        connect_timeout_seconds: float = 5,
        job_timeout_seconds: float = 120,
        verify: bool = True,
    ) -> "TrainingWorkerCloudClient":
        """Build a client from raw values without a full WorkerConfig object.

        Constructs a minimal config-shaped object so the parent class's
        ``_request``/timeout plumbing keeps working unchanged. TLS certificate
        verification is ON by default (``verify=True``) and is never inherited
        from system proxy/env settings (``trust_env=False`` in the parent).
        """
        from apps.local_model_worker.config import WorkerConfig

        cfg = WorkerConfig(
            worker_id=worker_id,
            cloud_base_url=cloud_base_url,
            connect_timeout_seconds=connect_timeout_seconds,
            job_timeout_seconds=job_timeout_seconds,
        )
        return cls(cfg, token, transport=transport, verify=verify)

    # The parent class keeps its own httpx.AsyncClient reference; expose it so
    # tests can inject a MockTransport through the same construction path.
    @classmethod
    def with_transport(
        cls, worker_config: WorkerConfig, token: str, transport: httpx.AsyncBaseTransport
    ) -> "TrainingWorkerCloudClient":
        return cls(worker_config, token, transport=transport, verify=True)
