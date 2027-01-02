import asyncio
import argparse
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from apps.local_model_worker import config as config_module
from apps.local_model_worker import runtime as runtime_module
from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudProtocolError,
    CloudUnavailableError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import WorkerConfig, load_config, read_r12c_credentials
from apps.local_model_worker.runtime import LocalWorkerRuntime
from apps.local_model_worker.r12c_schemas import R12CWorkerHeartbeatRequest, WorkerControlTaskResultRequest
from apps.gpu_worker.worker_token import WorkerTokenStore
from packages.schemas.inference import (
    InferenceJobClaim,
    InferenceJobCompleteRequest,
    InferenceJobFailRequest,
    InferenceJobInfo,
    InferenceJobResult,
    InferenceJobStatus,
)
from packages.schemas.worker import (
    WorkerCapability, WorkerHeartbeatRequest, WorkerRegisterRequest, WorkerRegisterResponse, WorkerStatus,
)
from scripts.windows_worker_heartbeat import _heartbeat_loop
from scripts import windows_worker_heartbeat as heartbeat_module


def r12c_config(tmp_path: Path, **overrides) -> WorkerConfig:
    values = {
        "auth_mode": "r12c",
        "worker_id": "windows-rtx5090-r12c-01",
        "cloud_base_url": "http://127.0.0.1:25094",
        "r12c_worker_token_file": tmp_path / "worker.identity",
        "r12c_bootstrap_token_file": tmp_path / "bootstrap.identity",
        "r12c_claim_admission_file": tmp_path / "claim.admission",
    }
    values.update(overrides)
    return WorkerConfig(**values)


def registration_response(token: str = "worker-credential") -> dict:
    now = datetime.now(UTC).isoformat()
    return {
        "worker": {
            "id": str(uuid4()),
            "worker_id": "windows-rtx5090-r12c-01",
            "effective_status": "ONLINE",
            "last_heartbeat_at": now,
            "last_seen_at": now,
            "created_at": now,
            "updated_at": now,
        },
        "heartbeat_interval_seconds": 10,
        "server_time": now,
        "worker_token": token,
    }


class MemoryTokenStore:
    def __init__(self) -> None:
        self.saved = None

    def write(self, token: str) -> None:
        self.saved = token


class OfflineInference:
    async def health(self, model_alias):
        return False, []

    async def aclose(self):
        pass


@pytest.mark.parametrize(
    ("healthy", "model_source", "expected"),
    [(False, "UNCONFIGURED", "not_configured"), (False, "model", "faulted"), (True, "model", "installed")],
)
def test_r12c_heartbeat_reports_only_observed_inference_status(tmp_path, healthy, model_source, expected):
    cfg = r12c_config(tmp_path, local_model_source=model_source)
    runtime = LocalWorkerRuntime(cfg, None, OfflineInference())
    state = {
        "gpu": None,
        "local_inference": {"status": "online" if healthy else "offline"},
        "commit": "abc",
    }

    request = R12CWorkerHeartbeatRequest(**runtime._metadata(state, WorkerStatus.DEGRADED))
    payload = request.model_dump(mode="json")
    assert payload["capabilities"] == ["llm.inference"]
    assert payload["capability_statuses"] == {"llm.inference": expected}
    if not healthy:
        assert payload["loaded_model"] is None


def test_r12c_heartbeat_rejects_unknown_capability_status():
    with pytest.raises(ValidationError):
        R12CWorkerHeartbeatRequest(capability_statuses={"llm.inference": "ready"})


def test_r12c_heartbeat_omits_status_for_undeclared_capability(tmp_path):
    runtime = LocalWorkerRuntime(r12c_config(tmp_path), None, OfflineInference())
    runtime._resolve_capabilities = lambda: []
    state = {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    request = R12CWorkerHeartbeatRequest(**runtime._metadata(state, WorkerStatus.DEGRADED))
    assert request.model_dump(mode="json")["capability_statuses"] == {}


def test_r12c_optional_inventory_reports_unavailable_without_declaring_capabilities(tmp_path):
    runtime = LocalWorkerRuntime(
        r12c_config(tmp_path, r12c_capability_inventory=True), None, OfflineInference()
    )
    state = {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    request = R12CWorkerHeartbeatRequest(**runtime._metadata(state, WorkerStatus.DEGRADED))
    payload = request.model_dump(mode="json")
    assert payload["capabilities"] == ["llm.inference"]
    assert payload["capability_statuses"] == {
        "llm.inference": "faulted",
        "llm.training": "unauthorized",
        "model.training.qlora": "unauthorized",
        "asr": "not_configured",
        "tts": "not_configured",
        "vision": "not_configured",
    }


@pytest.mark.asyncio
async def test_exact_only_requires_verified_model_before_any_claim(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    verified = [False]
    calls = []

    class Inference:
        async def health(self, alias):
            return True, [alias]

    class Cloud:
        async def heartbeat(self, worker_id, request):
            calls.append(("heartbeat", request.status, request.capability_statuses))

        async def claim_specific_inference_job(self, worker_id, job_id):
            calls.append(("claim", job_id))
            return None

    runtime = LocalWorkerRuntime(cfg, Cloud(), Inference(), model_readiness=lambda: verified[0])
    runtime.registered = True
    monkeypatch.setattr(runtime, "_gpu_status", lambda: None)
    monkeypatch.setattr(runtime, "_git_value", lambda key: "revision")
    job_id = uuid4()
    assert await runtime.run_specific_once(job_id) == "LOCAL_INFERENCE_UNAVAILABLE"
    assert [item[0] for item in calls] == ["heartbeat"]
    verified[0] = True
    assert await runtime.run_specific_once(job_id) == "NO_JOB_AVAILABLE"
    assert calls[-1] == ("claim", job_id)
    assert calls[-2][2][WorkerCapability.LLM_INFERENCE] == "available"
    runtime.current_job = str(job_id)
    state = await runtime.status()
    assert runtime._metadata(state, WorkerStatus.ONLINE)["capability_statuses"][WorkerCapability.LLM_INFERENCE] == "running"


def exact_claim_and_info(worker_id, *, status=InferenceJobStatus.CLAIMED, result=None, lease=None):
    now = datetime.now(UTC)
    expiry = lease or now + timedelta(seconds=60)
    claim = InferenceJobClaim(
        id=uuid4(), request_id=uuid4(), trace_id=uuid4(), worker_id=worker_id,
        claim_token="synthetic-" + "c" * 40, lease_expires_at=expiry,
        payload={"messages": [{"role": "user", "content": "synthetic"}], "response_schema": {}},
    )
    info = InferenceJobInfo(
        id=claim.id, request_id=claim.request_id, trace_id=claim.trace_id,
        status=status, target_worker_id=worker_id, model_alias=None, model_version_requirement=None,
        claimed_by_worker_id=worker_id, result=result, error_code=None, error_message=None,
        created_at=now, queued_at=now, claimed_at=now, completed_at=None, failed_at=None,
        expires_at=now + timedelta(seconds=120), lease_expires_at=expiry,
    )
    return claim, info


@pytest.mark.asyncio
async def test_lost_exact_claim_response_is_queried_but_never_reclaimed(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    claim, info = exact_claim_and_info(cfg.worker_id)
    calls = []

    class Inference:
        async def health(self, alias):
            return True, [alias]

    class Cloud:
        async def heartbeat(self, worker_id, request):
            calls.append("heartbeat")

        async def claim_specific_inference_job(self, worker_id, job_id):
            calls.append("claim")
            raise CloudUnavailableError("synthetic response loss")

        async def get_exact_only_inference_job(self, worker_id, job_id):
            calls.append("read")
            return info

    runtime = LocalWorkerRuntime(cfg, Cloud(), Inference(), model_readiness=lambda: True)
    runtime.registered = True
    monkeypatch.setattr(runtime, "_gpu_status", lambda: None)
    monkeypatch.setattr(runtime, "_git_value", lambda key: "revision")
    assert await runtime.run_specific_once(claim.id) == "CLAIM_TOKEN_LOST_LEASE_ACTIVE"
    assert calls == ["heartbeat", "claim", "read"]


@pytest.mark.asyncio
@pytest.mark.parametrize("already_completed", [True, False])
async def test_lost_complete_response_queries_before_replay(tmp_path, already_completed):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    result = InferenceJobResult(structured_output={"speech": "synthetic"})
    claim, active = exact_claim_and_info(cfg.worker_id)
    succeeded = active.model_copy(update={"status": InferenceJobStatus.SUCCEEDED, "result": result})
    request = InferenceJobCompleteRequest(worker_id=cfg.worker_id, claim_token=claim.claim_token, result=result)
    calls = []

    class Cloud:
        async def complete_inference_job(self, job_id, submitted):
            calls.append(("complete", submitted))
            if len([item for item in calls if item[0] == "complete"]) == 1:
                raise CloudUnavailableError("synthetic response loss")
            return succeeded

        async def get_exact_only_inference_job(self, worker_id, job_id):
            calls.append(("read", job_id))
            return succeeded if already_completed else active

    runtime = LocalWorkerRuntime(cfg, Cloud(), OfflineInference())
    await runtime._complete_exact_with_recovery(claim, request)
    assert [item[0] for item in calls] == (
        ["complete", "read"] if already_completed else ["complete", "read", "complete"]
    )
    assert all(item[1] == request for item in calls if item[0] == "complete")


@pytest.mark.asyncio
async def test_complete_recovery_never_repeats_model_generation(tmp_path):
    cfg = r12c_config(tmp_path, r12c_exact_only=True, log_root=tmp_path)
    claim, active = exact_claim_and_info(cfg.worker_id)
    calls = []

    class Inference:
        async def generate(self, *args):
            calls.append("generate")
            return {"structured_output": {"speech": "synthetic"}, "latency_ms": 1}

    class Cloud:
        async def complete_inference_job(self, job_id, submitted):
            calls.append("complete")
            if calls.count("complete") == 1:
                raise CloudUnavailableError("synthetic response loss")
            return active.model_copy(update={"status": InferenceJobStatus.SUCCEEDED, "result": submitted.result})

        async def get_exact_only_inference_job(self, worker_id, job_id):
            calls.append("read")
            return active

    runtime = LocalWorkerRuntime(cfg, Cloud(), Inference(), token_store=MemoryTokenStore())
    assert await runtime.execute_inference_job(claim) == "succeeded"
    assert calls == ["generate", "complete", "read", "complete"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", ["result", "worker", "expired"])
async def test_uncertain_complete_never_accepts_mismatch_or_expired_lease(tmp_path, mismatch):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    result = InferenceJobResult(structured_output={"speech": "synthetic"})
    claim, active = exact_claim_and_info(cfg.worker_id)
    if mismatch == "result":
        observed = active.model_copy(update={
            "status": InferenceJobStatus.SUCCEEDED,
            "result": InferenceJobResult(structured_output={"speech": "other"}),
        })
    elif mismatch == "worker":
        observed = active.model_copy(update={"claimed_by_worker_id": "another-worker"})
    else:
        observed = active.model_copy(update={"lease_expires_at": datetime.now(UTC) - timedelta(seconds=1)})
    calls = []

    class Cloud:
        async def complete_inference_job(self, job_id, submitted):
            calls.append("complete")
            raise CloudUnavailableError("synthetic response loss")

        async def get_exact_only_inference_job(self, worker_id, job_id):
            calls.append("read")
            return observed

    runtime = LocalWorkerRuntime(cfg, Cloud(), OfflineInference())
    request = InferenceJobCompleteRequest(worker_id=cfg.worker_id, claim_token=claim.claim_token, result=result)
    with pytest.raises(CloudProtocolError):
        await runtime._complete_exact_with_recovery(claim, request)
    assert calls == ["complete", "read"]


@pytest.mark.asyncio
async def test_exact_only_client_never_falls_back_to_unscoped_or_old_route(tmp_path):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(404)

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(CloudProtocolError, match="requires a specific"):
            await cloud.claim_inference_job(cfg.worker_id)
        job_id = uuid4()
        with pytest.raises(CloudProtocolError, match="not found"):
            await cloud.claim_specific_inference_job(cfg.worker_id, job_id)
        assert paths == [f"/api/inference/jobs/{job_id}/claim-exact-only"]
    finally:
        await cloud.aclose()


@pytest.mark.asyncio
async def test_c10_test_discovery_is_bound_to_the_exact_worker(tmp_path):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    job_id = uuid4()
    paths = []

    def handler(request):
        paths.append(request.url.path)
        return httpx.Response(200, json=[str(job_id)])

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker", transport=httpx.MockTransport(handler))
    try:
        assert await cloud.list_r12c10_test_jobs(cfg.worker_id) == [job_id]
        with pytest.raises(CloudAuthenticationError):
            await cloud.list_r12c10_test_jobs("different-worker")
        assert paths == [f"/api/workers/{cfg.worker_id}/r12c10-jobs"]
    finally:
        await cloud.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [[123], ["not-a-uuid"], [str(UUID(int=1))] * 2, ["x"] * 21])
async def test_c10_test_discovery_rejects_malformed_job_lists(tmp_path, body):
    cfg = r12c_config(tmp_path, r12c_exact_only=True)
    cloud = WorkerCloudClient(
        cfg, "worker-credential", credential_kind="worker",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)),
    )
    try:
        with pytest.raises(CloudProtocolError, match="invalid C10"):
            await cloud.list_r12c10_test_jobs(cfg.worker_id)
    finally:
        await cloud.aclose()


def test_r12c_config_ignores_legacy_environment(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({
        "auth_mode": "r12c",
        "worker_id": "windows-rtx5090-r12c-01",
        "cloud_base_url": "http://127.0.0.1:25094",
        "r12c_worker_token_file": "worker.identity",
    }), encoding="utf-8")
    monkeypatch.setenv("INABA_WORKER_ID", "old-worker")
    monkeypatch.setenv("INABA_CLOUD_BASE_URL", "https://old.invalid")
    result = load_config(p)
    assert result.worker_id == "windows-rtx5090-r12c-01"
    assert result.cloud_base_url == "http://127.0.0.1:25094"
    assert result.r12c_worker_token_file == tmp_path / "worker.identity"


@pytest.mark.parametrize("changes", [
    {"cloud_base_url": "http://127.0.0.1:51029"},
    {"worker_id": "windows-rtx5090-01"},
    {"worker_id": "windows-r12c-synthetic-01"},
    {"r12c_worker_token_file": None},
    {"worker_token_file": "legacy-service-token.txt"},
    {"r12c_worker_token_file": "heartbeat.lock"},
])
def test_r12c_config_rejects_unsafe_identity_or_transport(tmp_path, changes):
    with pytest.raises(ValidationError):
        r12c_config(tmp_path, **changes)


def test_isolated_claim_tunnel_requires_explicit_opt_in(tmp_path):
    with pytest.raises(ValidationError):
        r12c_config(tmp_path, cloud_base_url="http://127.0.0.1:25095")
    cfg = r12c_config(
        tmp_path, cloud_base_url="http://127.0.0.1:25095", r12c_isolated_claim_tunnel=True
    )
    assert cfg.cloud_base_url == "http://127.0.0.1:25095"
    with pytest.raises(ValidationError):
        r12c_config(tmp_path, r12c_isolated_claim_tunnel=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [204, 404])
async def test_specific_claim_never_falls_back_to_unscoped_endpoint(tmp_path, status):
    cfg = r12c_config(tmp_path)
    paths = []
    job_id = uuid4()

    def handler(req):
        paths.append(req.url.path)
        return httpx.Response(status)

    cloud = WorkerCloudClient(
        cfg, "worker-credential", credential_kind="worker", transport=httpx.MockTransport(handler)
    )
    if status == 204:
        assert await cloud.claim_specific_inference_job(cfg.worker_id, job_id) is None
    else:
        with pytest.raises(CloudProtocolError):
            await cloud.claim_specific_inference_job(cfg.worker_id, job_id)
    assert paths == [f"/api/inference/jobs/{job_id}/claim"]
    await cloud.aclose()


@pytest.mark.asyncio
async def test_specific_claim_rejects_a_mismatched_response(tmp_path):
    cfg = r12c_config(tmp_path)
    job_id = uuid4()
    claim = InferenceJobClaim(
        id=uuid4(), request_id=uuid4(), trace_id=uuid4(), worker_id=cfg.worker_id,
        claim_token="c" * 40, lease_expires_at=datetime.now(UTC) + timedelta(seconds=30),
        payload={"messages": [{"role": "user", "content": "synthetic"}], "response_schema": {}},
    )
    cloud = WorkerCloudClient(
        cfg, "worker-credential", credential_kind="worker",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=claim.model_dump(mode="json"))),
    )
    with pytest.raises(CloudProtocolError, match="different job or worker"):
        await cloud.claim_specific_inference_job(cfg.worker_id, job_id)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_specific_claim_rejects_legacy_credentials_before_request(tmp_path):
    cfg = WorkerConfig(worker_id="legacy-worker", cloud_base_url="http://127.0.0.1:25094")
    cloud = WorkerCloudClient(
        cfg, "legacy-credential", transport=httpx.MockTransport(lambda req: pytest.fail("unexpected request"))
    )
    with pytest.raises(CloudAuthenticationError):
        await cloud.claim_specific_inference_job(cfg.worker_id, uuid4())
    await cloud.aclose()


@pytest.mark.asyncio
async def test_isolated_claim_tunnel_rejects_unscoped_claim_before_request(tmp_path):
    cfg = r12c_config(
        tmp_path, cloud_base_url="http://127.0.0.1:25095", r12c_isolated_claim_tunnel=True
    )
    cloud = WorkerCloudClient(
        cfg, "worker-credential", credential_kind="worker",
        transport=httpx.MockTransport(lambda req: pytest.fail("unexpected unscoped request")),
    )
    with pytest.raises(CloudProtocolError, match="requires a specific"):
        await cloud.claim_inference_job(cfg.worker_id)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_unscoped_claim_read_timeout_is_bounded_while_heartbeat_keeps_job_timeout(tmp_path):
    cfg = r12c_config(tmp_path)
    timeouts = {}

    def handler(request):
        timeouts.setdefault(request.url.path.rsplit("/", 1)[-1], []).append(request.extensions["timeout"]["read"])
        if request.url.path.endswith("/claim"):
            return httpx.Response(204)
        raise httpx.ReadTimeout("dead connection", request=request)

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker", transport=httpx.MockTransport(handler))
    try:
        assert await cloud.claim_inference_job(cfg.worker_id) is None
        assert await cloud.claim_inference_job(cfg.worker_id, wait_seconds=5) is None
        with pytest.raises(CloudUnavailableError):
            await cloud.heartbeat(cfg.worker_id, WorkerHeartbeatRequest())
    finally:
        await cloud.aclose()
    assert timeouts == {"claim": [15.0, 20.0], "heartbeat": [cfg.job_timeout_seconds]}


def test_stored_worker_identity_precedes_bootstrap_without_creating_files(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    calls = []
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(config_module, "_require_private_file", lambda path: None)

    def read(path):
        calls.append(path)
        return "worker-credential"

    monkeypatch.setattr(config_module, "_read_token_file", read)
    assert read_r12c_credentials(cfg) == ("worker-credential", "worker")
    assert calls == [cfg.r12c_worker_token_file]


def test_bootstrap_only_when_worker_identity_is_absent(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(config_module, "_require_private_file", lambda path: None)

    def read(path):
        if path == cfg.r12c_worker_token_file:
            raise FileNotFoundError
        return "bootstrap-credential"

    monkeypatch.setattr(config_module, "_read_token_file", read)
    assert read_r12c_credentials(cfg) == ("bootstrap-credential", "bootstrap")


def test_empty_or_unreadable_worker_identity_never_falls_back(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(config_module, "_require_private_file", lambda path: None)
    monkeypatch.setattr(config_module, "_read_token_file", lambda path: "")
    with pytest.raises(ValueError, match="R12C_WORKER_TOKEN_EMPTY"):
        read_r12c_credentials(cfg)

    def denied(path):
        raise PermissionError

    monkeypatch.setattr(config_module, "_read_token_file", denied)
    with pytest.raises(ValueError, match="R12C_WORKER_TOKEN_READ_FAILED"):
        read_r12c_credentials(cfg)


def test_unprotected_store_is_rejected_before_credentials_are_read(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)

    def reject(path):
        raise ValueError("R12C_PRIVATE_DIRECTORY_ACL_INVALID")

    monkeypatch.setattr(config_module, "_require_private_directory", reject)
    monkeypatch.setattr(config_module, "_read_token_file", lambda path: pytest.fail("unexpected read"))
    with pytest.raises(ValueError, match="R12C_PRIVATE_DIRECTORY_ACL_INVALID"):
        read_r12c_credentials(cfg)


@pytest.mark.asyncio
async def test_bootstrap_registration_then_worker_heartbeat_and_claim(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    calls = []
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(runtime_module, "_require_private_file", lambda path: None)

    def handler(req):
        body = json.loads(req.content) if req.content else None
        calls.append((req.url.path, req.headers.get("authorization"), body))
        if req.url.path.endswith("/register"):
            return httpx.Response(200, json=registration_response())
        if req.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json=registration_response())
        if req.url.path.endswith("/claim"):
            return httpx.Response(204)
        raise AssertionError("unexpected route")

    cloud = WorkerCloudClient(cfg, "bootstrap-credential", credential_kind="bootstrap",
                              transport=httpx.MockTransport(handler))
    with pytest.raises(CloudAuthenticationError):
        await cloud.claim_inference_job(cfg.worker_id)
    assert not calls
    store = MemoryTokenStore()
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=store)
    runtime._resolve_capabilities = lambda: ["llm.inference"]

    async def status():
        return {
            "gpu": {
                "name": "GPU", "count": 1, "vram_total_mb": 100,
                "vram_used_mb": 20, "vram_free_mb": 79,
                "utilization_percent": 7, "temperature_c": 31,
            },
            "local_inference": {"status": "online"},
            "commit": "abc123",
        }

    runtime.status = status
    assert await runtime.run_once() == "NO_JOB_AVAILABLE"
    assert store.saved == "worker-credential"
    assert not config_module.r12c_registration_marker(cfg.r12c_worker_token_file).exists()
    assert [c[1] for c in calls] == [
        "Bearer bootstrap-credential", "Bearer worker-credential", "Bearer worker-credential",
    ]
    assert calls[1][2]["vram_free_mb"] == 79
    assert calls[1][2]["gpu_utilization_percent"] == 7
    assert calls[1][2]["gpu_temperature_c"] == 31
    assert calls[1][2]["service_version"] == "abc123"
    assert calls[1][2]["capability_statuses"] == {"llm.inference": "installed"}
    assert await runtime.run_once() == "NO_JOB_AVAILABLE"
    assert sum(path.endswith("/register") for path, _, _ in calls) == 1
    await cloud.aclose()


@pytest.mark.asyncio
async def test_existing_worker_token_avoids_registration(tmp_path):
    cfg = r12c_config(tmp_path)
    calls = []

    def handler(req):
        calls.append((req.url.path, req.headers["authorization"]))
        return httpx.Response(200, json=registration_response())

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker",
                              transport=httpx.MockTransport(handler))
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    runtime.registered = True
    runtime._resolve_capabilities = lambda: ["llm.inference"]

    async def status():
        return {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    runtime.status = status
    await _heartbeat_loop(cfg, runtime)
    assert len(calls) == 1 and calls[0][0].endswith("/heartbeat")
    with pytest.raises(CloudAuthenticationError):
        await cloud.register(WorkerRegisterRequest(worker_id=cfg.worker_id))
    with pytest.raises(CloudAuthenticationError):
        await cloud.heartbeat("another-worker", WorkerHeartbeatRequest())
    await cloud.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [409, 422])
async def test_strict_registration_conflict_or_validation_fails_closed(tmp_path, status, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    cloud = WorkerCloudClient(cfg, "bootstrap-credential", credential_kind="bootstrap",
                              transport=httpx.MockTransport(lambda req: httpx.Response(status)))
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    runtime._resolve_capabilities = lambda: ["llm.inference"]

    async def state():
        return {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    runtime.status = state
    with pytest.raises(CloudProtocolError):
        await _heartbeat_loop(cfg, runtime)
    assert not runtime.registered
    await cloud.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_worker_auth_errors_stop_without_exposing_credentials(tmp_path, status):
    cfg = r12c_config(tmp_path)
    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker",
                              transport=httpx.MockTransport(lambda req: httpx.Response(status)))
    with pytest.raises(CloudAuthenticationError) as error:
        await cloud.heartbeat(cfg.worker_id, WorkerHeartbeatRequest())
    assert "worker-credential" not in str(error.value)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_transport_timeout_is_recoverable_without_registering(tmp_path):
    cfg = r12c_config(tmp_path)

    def handler(req):
        raise httpx.ReadTimeout("timeout", request=req)

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker",
                              transport=httpx.MockTransport(handler))
    with pytest.raises(CloudUnavailableError):
        await cloud.heartbeat(cfg.worker_id, WorkerHeartbeatRequest())
    await cloud.aclose()


@pytest.mark.asyncio
async def test_missing_issued_credential_or_persistence_error_stops_before_heartbeat(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json=registration_response(token=""))

    cloud = WorkerCloudClient(cfg, "bootstrap-credential", credential_kind="bootstrap",
                              transport=httpx.MockTransport(handler))
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    runtime._resolve_capabilities = lambda: ["llm.inference"]

    async def state():
        return {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    runtime.status = state
    with pytest.raises(CloudProtocolError):
        await _heartbeat_loop(cfg, runtime)
    assert len(calls) == 1 and calls[0].endswith("/register")
    assert not runtime.registered

    class BrokenStore:
        def write(self, token):
            raise OSError("write failed")

    runtime.token_store = BrokenStore()
    with pytest.raises(CloudProtocolError, match="owner recovery required"):
        runtime.activate_registration(WorkerRegisterResponse.model_validate(registration_response()))
    await cloud.aclose()


@pytest.mark.asyncio
async def test_control_task_client_routes_require_worker_identity(tmp_path):
    cfg = r12c_config(tmp_path)
    now = datetime.now(UTC).isoformat()
    task_id = str(uuid4())
    task = {
        "task_id": task_id, "worker_id": cfg.worker_id, "action": "stop",
        "capability": "llm.inference", "idempotency_key": "test-key", "expires_at": now,
    }
    calls = []

    def handler(req):
        calls.append((req.url.path, req.headers["authorization"]))
        if req.url.path.endswith("/claim"):
            return httpx.Response(200, json=task)
        return httpx.Response(200, json={
            **task, "status": "SUCCEEDED", "requested_by_user_id": str(uuid4()),
            "created_at": now, "claimed_at": now, "completed_at": now, "error_category": None,
        })

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker",
                              transport=httpx.MockTransport(handler))
    dispatch = await cloud.claim_control_task(cfg.worker_id)
    assert dispatch.task_id == UUID(task_id)
    result = await cloud.submit_control_result(
        cfg.worker_id, task_id, WorkerControlTaskResultRequest(status="SUCCEEDED")
    )
    assert result.status == "SUCCEEDED"
    assert all(header == "Bearer worker-credential" for _, header in calls)
    await cloud.aclose()


@pytest.mark.asyncio
async def test_failure_report_rejects_another_worker_identity(tmp_path):
    cfg = r12c_config(tmp_path)
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json={})

    cloud = WorkerCloudClient(cfg, "worker-credential", credential_kind="worker",
                              transport=httpx.MockTransport(handler))
    with pytest.raises(CloudAuthenticationError):
        await cloud.fail_inference_job(
            str(uuid4()),
            InferenceJobFailRequest(
                worker_id="another-worker", claim_token="c" * 40,
                error_code="INFERENCE_ERROR", error_message="failed",
            ),
        )
    assert not calls
    await cloud.aclose()


@pytest.mark.asyncio
async def test_expired_lease_never_runs_inference_or_submits_result(tmp_path):
    cfg = r12c_config(tmp_path, log_root=tmp_path)
    runtime = LocalWorkerRuntime(cfg, None, OfflineInference(), token_store=MemoryTokenStore())
    claim = InferenceJobClaim(
        id=uuid4(), request_id=uuid4(), trace_id=uuid4(), worker_id=cfg.worker_id,
        claim_token="c" * 40, lease_expires_at=datetime.now(UTC) - timedelta(seconds=1),
        payload={"messages": [{"role": "user", "content": "synthetic"}], "response_schema": {}},
    )
    assert await runtime.execute_inference_job(claim) == "LEASE_EXPIRED_OR_INVALID"


@pytest.mark.asyncio
async def test_lease_deadline_cancels_only_the_in_memory_test_coroutine(tmp_path):
    cfg = r12c_config(tmp_path, log_root=tmp_path)

    class SlowFake:
        async def generate(self, *args):
            await asyncio.sleep(1)
            pytest.fail("the lease should have expired")

    runtime = LocalWorkerRuntime(cfg, None, SlowFake(), token_store=MemoryTokenStore())
    claim = InferenceJobClaim(
        id=uuid4(), request_id=uuid4(), trace_id=uuid4(), worker_id=cfg.worker_id,
        claim_token="c" * 40, lease_expires_at=datetime.now(UTC) + timedelta(milliseconds=30),
        payload={"messages": [{"role": "user", "content": "synthetic"}], "response_schema": {}},
    )
    assert await runtime.execute_inference_job(claim) == "LEASE_EXPIRED_OR_INVALID"


@pytest.mark.asyncio
async def test_registration_connection_failure_blocks_all_automatic_retries(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    calls = []
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)

    def handler(req):
        calls.append(req.url.path)
        raise httpx.ConnectError("simulated tunnel failure", request=req)

    cloud = WorkerCloudClient(
        cfg, "bootstrap-credential", credential_kind="bootstrap", transport=httpx.MockTransport(handler)
    )
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    request = WorkerRegisterRequest(worker_id=cfg.worker_id)
    with pytest.raises(CloudProtocolError, match="outcome unknown"):
        await runtime.register_worker(request)
    with pytest.raises(CloudProtocolError, match="recovery"):
        await runtime.register_worker(request)
    with pytest.raises(ValueError, match="REGISTRATION_RECOVERY_REQUIRED"):
        config_module.read_r12c_credentials(cfg)
    assert calls == ["/api/workers/register"]
    await cloud.aclose()


@pytest.mark.asyncio
async def test_existing_worker_file_prevents_racing_bootstrap_registration(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    cfg.r12c_worker_token_file.write_text("ordinary-test-data", encoding="ascii")
    calls = []

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json=registration_response())

    cloud = WorkerCloudClient(
        cfg, "bootstrap-fixture", credential_kind="bootstrap", transport=httpx.MockTransport(handler)
    )
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    with pytest.raises(CloudProtocolError, match="credential already exists"):
        await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    assert not calls
    assert not config_module.r12c_registration_marker(cfg.r12c_worker_token_file).exists()
    await cloud.aclose()


@pytest.mark.asyncio
async def test_write_failure_keeps_marker_and_prevents_restart_registration(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    calls = []
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)

    def handler(req):
        calls.append(req.url.path)
        return httpx.Response(200, json=registration_response())

    class BrokenStore:
        def write(self, token):
            raise OSError("simulated storage failure")

    cloud = WorkerCloudClient(
        cfg, "bootstrap-credential", credential_kind="bootstrap", transport=httpx.MockTransport(handler)
    )
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=BrokenStore())
    with pytest.raises(CloudProtocolError, match="owner recovery required"):
        await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    with pytest.raises(ValueError, match="REGISTRATION_RECOVERY_REQUIRED"):
        config_module.read_r12c_credentials(cfg)
    with pytest.raises(CloudProtocolError, match="recovery"):
        await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    assert calls == ["/api/workers/register"]
    await cloud.aclose()


@pytest.mark.asyncio
async def test_registration_response_for_another_worker_is_never_saved(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    payload = registration_response()
    payload["worker"]["worker_id"] = "another-worker"
    cloud = WorkerCloudClient(
        cfg, "bootstrap-credential", credential_kind="bootstrap",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)),
    )
    store = MemoryTokenStore()
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=store)
    with pytest.raises(CloudProtocolError, match="another worker identity"):
        await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    assert store.saved is None
    assert config_module.r12c_registration_marker(cfg.r12c_worker_token_file).exists()
    await cloud.aclose()


@pytest.mark.asyncio
async def test_bootstrap_returned_as_worker_token_is_never_saved_or_reused(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(runtime_module, "_require_private_directory", lambda path: None)
    cloud = WorkerCloudClient(
        cfg, "bootstrap-fixture", credential_kind="bootstrap",
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json=registration_response(token="bootstrap-fixture"))
        ),
    )
    store = MemoryTokenStore()
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=store)
    with pytest.raises(CloudAuthenticationError, match="differ from bootstrap"):
        await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    assert store.saved is None
    assert config_module.r12c_registration_marker(cfg.r12c_worker_token_file).exists()
    await cloud.aclose()


def test_missing_both_credentials_is_rejected(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    monkeypatch.setattr(config_module, "_require_private_directory", lambda path: None)
    with pytest.raises(ValueError, match="R12C_BOOTSTRAP_REQUIRED"):
        config_module.read_r12c_credentials(cfg)


def test_private_file_rejects_multiple_hardlinks(tmp_path):
    original = tmp_path / "ordinary-test-data"
    link = tmp_path / "hardlink"
    original.write_text("not a credential", encoding="ascii")
    os.link(original, link)
    with pytest.raises(ValueError, match="R12C_PRIVATE_FILE_REQUIRED"):
        config_module._require_private_file(original)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACL acceptance test")
def test_windows_private_file_acl_and_broad_grant_rejection(tmp_path):
    folder = make_windows_private_directory(tmp_path)
    file = folder / "ordinary-test-data"
    file.write_text("not a credential", encoding="ascii")
    config_module._require_private_directory(folder)
    config_module._require_private_file(file)
    subprocess.run(
        ["icacls.exe", str(file), "/grant:r", "*S-1-1-0:R"],
        check=True, capture_output=True,
    )
    with pytest.raises(ValueError, match="R12C_PRIVATE_FILE_ACL_INVALID"):
        config_module._require_private_file(file)


def make_windows_private_directory(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir()
    sid = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
        text=True,
    ).strip()
    subprocess.run(
        ["icacls.exe", str(folder), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
        check=True, capture_output=True,
    )
    return folder


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt", reason="Windows token-store acceptance test")
async def test_real_private_store_persists_dummy_and_reloads_after_restart(tmp_path):
    folder = make_windows_private_directory(tmp_path)
    cfg = r12c_config(tmp_path, r12c_worker_token_file=folder / "test.identity")
    dummy = "dummy-value-for-local-test-only"
    cloud = WorkerCloudClient(
        cfg, "bootstrap-fixture", credential_kind="bootstrap",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=registration_response(token=dummy))),
    )
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=WorkerTokenStore(cfg.r12c_worker_token_file))
    await runtime.register_worker(WorkerRegisterRequest(worker_id=cfg.worker_id))
    assert config_module.read_r12c_credentials(cfg) == (dummy, "worker")
    assert not config_module.r12c_registration_marker(cfg.r12c_worker_token_file).exists()
    cfg.r12c_worker_token_file.unlink()
    await cloud.aclose()


def test_r12c_gpu_parser_uses_reported_metrics_and_count(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    runtime = LocalWorkerRuntime(cfg, None, OfflineInference(), token_store=MemoryTokenStore())
    output = (
        '0, NVIDIA GeForce RTX 5090, 32607, 3523, 28579, 581.29, 16, 32, 79.22\n'
        '1, Test GPU, 1000, 100, 900, 581.29, N/A, [N/A], [Not Supported]\n'
    )
    monkeypatch.setattr(runtime_module.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, output))
    gpu = runtime._r12c_gpu_status()
    assert gpu == {
        "index": 0, "name": "NVIDIA GeForce RTX 5090", "count": 2,
        "vram_total_mb": 32607, "vram_used_mb": 3523, "vram_free_mb": 28579,
        "driver": "581.29", "utilization_percent": 16.0, "temperature_c": 32.0, "power_w": 79.22,
    }


def test_r12c_does_not_read_legacy_capability_state(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    runtime = LocalWorkerRuntime(cfg, None, OfflineInference(), token_store=MemoryTokenStore())
    monkeypatch.setattr(runtime_module, "resolve_capabilities", lambda *args, **kwargs: pytest.fail("legacy state read"))
    assert runtime._resolve_capabilities() == ["llm.inference"]


@pytest.mark.asyncio
async def test_legacy_heartbeat_still_continues_after_registration_503(tmp_path):
    cfg = WorkerConfig(worker_id="legacy-test", cloud_base_url="http://127.0.0.1:12345")
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if req.url.path.endswith("/register"):
            return httpx.Response(503)
        payload = registration_response()
        payload["worker"]["worker_id"] = cfg.worker_id
        return httpx.Response(200, json=payload)

    cloud = WorkerCloudClient(cfg, "legacy-test-value", transport=httpx.MockTransport(handler))
    runtime = LocalWorkerRuntime(cfg, cloud, OfflineInference(), token_store=MemoryTokenStore())
    runtime._resolve_capabilities = lambda: ["llm.inference"]

    async def state():
        return {"gpu": None, "local_inference": {"status": "offline"}, "commit": "abc"}

    runtime.status = state
    await _heartbeat_loop(cfg, runtime)
    assert runtime.registered
    assert calls == ["/api/workers/register", "/api/workers/legacy-test/heartbeat"]
    await cloud.aclose()


@pytest.mark.asyncio
async def test_r12c_heartbeat_uses_isolated_lock_not_legacy_lock(tmp_path, monkeypatch):
    cfg = r12c_config(tmp_path)
    paths = []
    monkeypatch.setattr(heartbeat_module, "load_config", lambda path: cfg)
    monkeypatch.setattr(heartbeat_module, "_require_private_directory", lambda path: None)

    class BusyLock:
        def __init__(self, path):
            paths.append(path)

        def acquire(self):
            return False

    monkeypatch.setattr(heartbeat_module, "SingleInstanceLock", BusyLock)
    args = argparse.Namespace(config=tmp_path / "config.json", lock_file=heartbeat_module.DEFAULT_LOCK_FILE)
    assert await heartbeat_module._run(args) == 0
    assert paths == [tmp_path / "heartbeat.lock"]
