import asyncio
import hashlib
import json
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from apps.local_model_worker.client import CloudAuthenticationError, CloudUnavailableError
from apps.local_model_worker.config import WorkerConfig
from apps.local_model_worker.r12c_model_service import ModelServiceConfig
from scripts import windows_r12c_supervisor as supervisor


def supervisor_config(tmp_path):
    worker = WorkerConfig(
        auth_mode="r12c", r12c_exact_only=True, worker_id="worker-01",
        cloud_base_url="http://127.0.0.1:25094", r12c_worker_token_file=tmp_path / "worker.token",
        r12c_claim_admission_file=tmp_path / "claim.admission",
        local_inference_base_url="http://127.0.0.1:25109/v1",
        local_inference_api_key_file=tmp_path / "model.key", local_model_alias="model",
    )
    model = ModelServiceConfig(
        executable=tmp_path / "llama.exe", model=tmp_path / "model.gguf",
        model_sha256=hashlib.sha256(b"model").hexdigest(), api_key_file=tmp_path / "model.key",
        identity_directory=tmp_path, alias="model", port=25109,
    )
    return supervisor.SupervisorConfig(worker=worker, model=model, worker_record_id=uuid4())


def test_supervisor_rejects_mismatched_model_and_bootstrap(tmp_path):
    config = supervisor_config(tmp_path)
    config.validate_binding()
    config.worker.local_model_alias = "other"
    with pytest.raises(ValueError, match="alias"):
        config.validate_binding()
    config.worker.local_model_alias = "model"
    config.worker.r12c_bootstrap_token_file = tmp_path / "bootstrap"
    with pytest.raises(ValueError, match="existing exact-only"):
        config.validate_binding()
    config.worker.r12c_bootstrap_token_file = None
    config.tunnel = supervisor.TunnelConfig(local_port=25095)
    with pytest.raises(ValueError, match="managed loopback tunnel"):
        config.validate_binding()


@pytest.mark.asyncio
async def test_supervisor_stops_owned_model_when_cloud_remains_unavailable(tmp_path, monkeypatch):
    config = supervisor_config(tmp_path)
    events = []
    monkeypatch.setattr(supervisor, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(supervisor, "read_r12c_credentials", lambda config: ("test", "worker"))

    class Lock:
        def __init__(self, path): pass
        def acquire(self): return True
        def release(self): events.append("lock_released")

    class Manager:
        def __init__(self, config): pass
        def start(self): events.append("model_started")
        def verify_loaded(self): pass
        def is_ready(self): return True
        def stop(self): events.append("model_stopped")

    class Cloud:
        def __init__(self, config, token, credential_kind): pass
        def enable_observations(self): pass
        async def get_worker(self, worker_id):
            return type("Worker", (), {"id": config.worker_record_id, "worker_id": worker_id})()
        async def heartbeat(self, worker_id, request):
            raise CloudUnavailableError("test outage")

    class Runtime:
        def __init__(self, cfg, cloud, inference, model_readiness):
            self.config, self.cloud = cfg, cloud
            self.current_job = None
            self.heartbeat_interval_seconds = 5
        async def status(self):
            return {"local_inference": {"status": "online"}}
        def _metadata(self, state, status):
            return {}

    class Journal:
        def __init__(self, path): pass
        def attempted(self): return set()

    async def close(runtime):
        events.append("runtime_closed")

    monkeypatch.setattr(supervisor, "SingleInstanceLock", Lock)
    monkeypatch.setattr(supervisor, "ModelServiceManager", Manager)
    monkeypatch.setattr(supervisor, "RecordingWorkerCloud", Cloud)
    monkeypatch.setattr(supervisor, "LocalInferenceClient", lambda config: None)
    monkeypatch.setattr(supervisor, "LocalWorkerRuntime", Runtime)
    monkeypatch.setattr(supervisor, "ExactJobJournal", Journal)
    monkeypatch.setattr(supervisor, "close_runtime", close)
    await supervisor.run(config, [], 1)
    assert events == ["model_started", "model_stopped", "runtime_closed", "lock_released"]


@pytest.mark.asyncio
async def test_heartbeat_disables_claims_during_outage_and_recovers():
    stopping = asyncio.Event()
    cloud_ready = [True]
    states = []

    class Cloud:
        async def heartbeat(self, worker_id, request):
            states.append(cloud_ready[0])
            if len(states) == 1:
                raise CloudUnavailableError("test outage")
            stopping.set()

    class Runtime:
        cloud = Cloud()
        config = type("Config", (), {"worker_id": "worker-01"})()
        heartbeat_interval_seconds = 0.001
        current_job = None

        async def status(self):
            return {"local_inference": {"status": "online"}}

        def _metadata(self, state, status):
            return {}

    await supervisor.heartbeat_loop(Runtime(), None, asyncio.Lock(), [False], cloud_ready, stopping)
    assert states == [False, False]
    assert cloud_ready == [True]


@pytest.mark.asyncio
async def test_tunnel_recovery_keeps_claims_disabled_until_heartbeat_succeeds():
    stopping = asyncio.Event()
    cloud_ready = [True]
    recovery_states = []

    class Cloud:
        calls = 0

        async def heartbeat(self, worker_id, request):
            self.calls += 1
            if self.calls == 1:
                raise CloudUnavailableError("test outage")
            stopping.set()

    class Runtime:
        cloud = Cloud()
        config = type("Config", (), {"worker_id": "worker-01"})()
        heartbeat_interval_seconds = 0.001
        current_job = None

        async def status(self):
            return {"local_inference": {"status": "online"}}

        def _metadata(self, state, status):
            return {}

    class Tunnel:
        def recover_if_exited(self):
            recovery_states.append(cloud_ready[0])
            return True

    await supervisor.heartbeat_loop(Runtime(), None, asyncio.Lock(), [False], cloud_ready, stopping, Tunnel())
    assert recovery_states == [False]
    assert cloud_ready == [True]


@pytest.mark.asyncio
async def test_tunnel_start_retries_transient_failure(monkeypatch):
    class Tunnel:
        calls = 0

        def start(self):
            self.calls += 1
            if self.calls == 1:
                raise supervisor.TunnelError("SSH_EXITED_DURING_STARTUP")

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(supervisor.asyncio, "sleep", no_wait)
    tunnel = Tunnel()
    assert await supervisor.start_tunnel(tunnel, None, 10)
    assert tunnel.calls == 2


@pytest.mark.asyncio
async def test_tunnel_start_does_not_retry_an_occupied_port():
    class Tunnel:
        def start(self):
            raise supervisor.TunnelError("TUNNEL_PORT_UNAVAILABLE")

    with pytest.raises(supervisor.TunnelError, match="TUNNEL_PORT_UNAVAILABLE"):
        await supervisor.start_tunnel(Tunnel(), None, 10)


@pytest.mark.asyncio
async def test_supervisor_rejects_existing_stop_marker(tmp_path, monkeypatch):
    config = supervisor_config(tmp_path)
    marker = tmp_path / "stop"
    marker.write_text("", encoding="utf-8")
    monkeypatch.setattr(supervisor, "_require_private_directory", lambda path: None)
    with pytest.raises(ValueError, match="already exists"):
        await supervisor.run(config, [], 0, stop_file=marker)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_state", ["none", "verified", "wrong_worker", "not_terminal", "explicit"])
async def test_supervisor_discovers_only_explicit_c10_test_jobs(tmp_path, monkeypatch, failure_state):
    config = supervisor_config(tmp_path)
    config.cloud_test_discovery = True
    config.worker.local_model_source = "test/model"
    config.worker.local_model_revision = "test-revision"
    marker = tmp_path / "stop"
    job_id = uuid4()
    failed_job_id = uuid4()
    discovered = [job_id] if failure_state == "none" else [failed_job_id, job_id]
    attempts = set()
    executed = []
    monkeypatch.setattr(supervisor, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(supervisor, "_require_private_file", lambda path: None)
    monkeypatch.setattr(supervisor, "read_r12c_credentials", lambda config: ("test", "worker"))

    class Lock:
        def __init__(self, path): pass
        def acquire(self): return True
        def release(self): pass

    class Manager:
        def __init__(self, config): pass
        def start(self): pass
        def verify_loaded(self): pass
        def is_ready(self): return True
        def stop(self): pass

    class Cloud:
        def __init__(self, config, token, credential_kind): pass
        def enable_observations(self): pass
        async def get_worker(self, worker_id):
            return SimpleNamespace(id=config.worker_record_id, worker_id=worker_id)
        async def heartbeat(self, worker_id, request): pass
        async def list_r12c10_test_jobs(self, worker_id): return discovered
        async def get_exact_only_inference_job(self, worker_id, requested_id):
            if requested_id == failed_job_id:
                return SimpleNamespace(
                    id=failed_job_id, target_worker_id=worker_id,
                    claimed_by_worker_id="other" if failure_state == "wrong_worker" else worker_id,
                    status=SimpleNamespace(value="CLAIMED" if failure_state == "not_terminal" else "FAILED"),
                    result=None, trace_id=uuid4(),
                    error_code=SimpleNamespace(value="INVALID_RESULT"),
                )
            return SimpleNamespace(
                status=SimpleNamespace(value="SUCCEEDED"), trace_id=uuid4(),
                result=SimpleNamespace(model="test/model", model_version="test-revision", inference_ms=1),
            )

    class Runtime:
        def __init__(self, cfg, cloud, inference, model_readiness):
            self.config, self.cloud = cfg, cloud
            self.current_job = None
            self.heartbeat_interval_seconds = 0.01
        async def status(self): return {"local_inference": {"status": "online"}}
        def _metadata(self, state, status): return {}
        async def run_specific_once(self, requested_id):
            executed.append(requested_id)
            if requested_id == failed_job_id:
                return "failed"
            marker.write_text("", encoding="utf-8")
            return "succeeded"

    class Journal:
        def __init__(self, path): pass
        def attempted(self): return set(attempts)
        def record_attempt(self, requested_id): attempts.add(requested_id)

    async def close(runtime): pass

    monkeypatch.setattr(supervisor, "SingleInstanceLock", Lock)
    monkeypatch.setattr(supervisor, "ModelServiceManager", Manager)
    monkeypatch.setattr(supervisor, "RecordingWorkerCloud", Cloud)
    monkeypatch.setattr(supervisor, "LocalInferenceClient", lambda config: None)
    monkeypatch.setattr(supervisor, "LocalWorkerRuntime", Runtime)
    monkeypatch.setattr(supervisor, "ExactJobJournal", Journal)
    monkeypatch.setattr(supervisor, "close_runtime", close)
    if failure_state == "explicit":
        with pytest.raises(RuntimeError, match="Explicit job did not complete successfully"):
            await supervisor.run(config, [failed_job_id], 7, stop_file=marker)
        assert executed == [failed_job_id]
        assert attempts == {failed_job_id}
    elif failure_state in {"wrong_worker", "not_terminal"}:
        with pytest.raises(RuntimeError, match="Persisted failed exact job"):
            await supervisor.run(config, [], 7, stop_file=marker)
        assert executed == [failed_job_id]
        assert attempts == {failed_job_id}
    else:
        await supervisor.run(config, [], 7, stop_file=marker)
        assert executed == discovered
        assert attempts == set(discovered)


@pytest.mark.asyncio
async def test_http_events_have_timestamps_and_never_log_credentials(tmp_path, capsys):
    config = supervisor_config(tmp_path).worker
    cloud = supervisor.RecordingWorkerCloud(
        config, "private-test-value", credential_kind="worker",
        transport=httpx.MockTransport(lambda request: httpx.Response(403)),
    )
    cloud.enable_observations()
    try:
        with pytest.raises(CloudAuthenticationError):
            await cloud._request("GET", "workers/worker-01")
    finally:
        await cloud.aclose()
    output = capsys.readouterr().out
    assert "private-test-value" not in output
    events = [json.loads(line) for line in output.splitlines()]
    assert [event["event"] for event in events] == ["http_request", "http_response"]
    assert events[0]["observation_id"] == events[1]["observation_id"]
    assert events[1]["status"] == 403
    assert all(datetime.fromisoformat(event["time_utc"]).utcoffset().total_seconds() == 0 for event in events)
