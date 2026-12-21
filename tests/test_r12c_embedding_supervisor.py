import subprocess

import httpx
import pytest

from apps.local_model_worker import r12c_embedding_supervisor as module
from apps.local_model_worker.r12c_embedding_service import DIMENSION, MODEL_ID
from apps.local_model_worker.r12c_embedding_supervisor import (
    EmbeddingServiceSupervisor,
    EmbeddingSupervisorConfig,
    EmbeddingSupervisorError,
)


class FakeProcess:
    def __init__(self, pid: int, returncode: int | None = None) -> None:
        self.pid = pid
        self.returncode = returncode
        self.signals = []

    def poll(self):
        return self.returncode

    def send_signal(self, value):
        self.signals.append(value)
        self.returncode = 0

    def wait(self, timeout):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("embedding-service", timeout)
        return self.returncode


@pytest.fixture
def setup_supervisor(tmp_path, monkeypatch):
    identity = tmp_path / "identity"
    identity.mkdir()
    supervisor_python = tmp_path / "supervisor-python.exe"
    supervisor_python.write_bytes(b"python")
    service_python = tmp_path / "service-python.exe"
    service_python.write_bytes(b"python")
    model = tmp_path / "model"
    model.mkdir()
    key = identity / "embedding.key"
    key.write_text("test-embedding-key-not-a-real-secret", encoding="utf-8")
    config = EmbeddingSupervisorConfig(
        supervisor_python_executable=supervisor_python,
        service_python_executable=service_python,
        project_root=tmp_path,
        model_directory=model,
        api_key_file=key,
        identity_directory=identity,
        port=29110,
        startup_timeout_seconds=1,
        poll_interval_seconds=0.01,
        health_interval_seconds=0.1,
        restart_delay_seconds=0,
        max_restarts=1,
    )
    monkeypatch.setattr(module, "_require_private_directory", lambda *_: None)
    monkeypatch.setattr(module, "_require_private_file", lambda *_: None)
    supervisor = EmbeddingServiceSupervisor(config)
    return supervisor


def test_ready_probe_requires_expected_model_and_finite_1536_vector(setup_supervisor, monkeypatch):
    supervisor = setup_supervisor
    supervisor._process = FakeProcess(1234)
    payload = {"model": MODEL_ID, "data": [{"embedding": [1.0] + [0.0] * (DIMENSION - 1)}]}

    def handler(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": MODEL_ID}]})
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(supervisor, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29110", transport=httpx.MockTransport(handler)
    ))
    assert supervisor.is_ready()

    payload["data"][0]["embedding"][0] = float("nan")
    assert not supervisor.is_ready()


def test_ready_probe_rejects_wrong_model(setup_supervisor, monkeypatch):
    supervisor = setup_supervisor
    supervisor._process = FakeProcess(1234)

    def handler(*_):
        return httpx.Response(200, json={"data": [{"id": "wrong-model"}]})

    monkeypatch.setattr(supervisor, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29110", transport=httpx.MockTransport(handler)
    ))
    assert not supervisor.is_ready()


def test_exited_owned_process_is_restarted_with_a_bounded_budget(setup_supervisor, monkeypatch):
    supervisor = setup_supervisor
    first = FakeProcess(1234, returncode=9)
    second = FakeProcess(1235)
    supervisor._process = first
    starts = []

    def spawn():
        starts.append(True)
        supervisor._process = second

    monkeypatch.setattr(supervisor, "_spawn", spawn)
    monkeypatch.setattr(supervisor, "verify_loaded", lambda: None)
    assert supervisor.recover_if_exited()
    assert supervisor._process is second
    assert len(starts) == 1

    second.returncode = 10
    with pytest.raises(EmbeddingSupervisorError, match="RESTART_LIMIT"):
        supervisor.recover_if_exited()
    assert len(starts) == 1


def test_unhealthy_service_is_gracefully_stopped_before_restart(setup_supervisor, monkeypatch):
    supervisor = setup_supervisor
    first = FakeProcess(1234)
    second = FakeProcess(1235)
    supervisor._process = first
    monkeypatch.setattr(supervisor, "is_ready", lambda: False)
    monkeypatch.setattr(supervisor, "_spawn", lambda: setattr(supervisor, "_process", second))
    monkeypatch.setattr(supervisor, "verify_loaded", lambda: None)

    assert supervisor.recover_if_unhealthy()
    assert first.signals
    assert supervisor._process is second


def test_key_must_be_inside_private_identity_directory(setup_supervisor, tmp_path):
    supervisor = setup_supervisor
    external_key = tmp_path / "outside.key"
    external_key.write_text("not-a-real-secret", encoding="utf-8")
    supervisor.config.api_key_file = external_key
    with pytest.raises(EmbeddingSupervisorError, match="KEY_MUST_BE_IN_IDENTITY_DIRECTORY"):
        supervisor._validate_inputs()
