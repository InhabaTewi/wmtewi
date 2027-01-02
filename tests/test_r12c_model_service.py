import hashlib
import io
import json
import socket
import subprocess

import httpx
import pytest

from apps.local_model_worker import r12c_model_service as module
from apps.local_model_worker.r12c_model_service import (
    ModelServiceConfig,
    ModelServiceError,
    ModelServiceManager,
)


class FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.returncode = None
        self.signals = []

    def poll(self):
        return self.returncode

    def send_signal(self, value):
        self.signals.append(value)
        self.returncode = 0

    def wait(self, timeout):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("llama-server", timeout)
        return self.returncode


@pytest.fixture
def setup_manager(tmp_path, monkeypatch):
    executable = tmp_path / "llama-server.exe"
    model = tmp_path / "model.gguf"
    key = tmp_path / "model.key"
    executable.write_bytes(b"executable")
    model.write_bytes(b"model")
    key.write_text("test-model-key", encoding="utf-8")
    config = ModelServiceConfig(
        executable=executable, model=model, model_sha256=hashlib.sha256(b"model").hexdigest(),
        api_key_file=key, identity_directory=tmp_path, alias="test-model", port=29187,
        startup_timeout_seconds=2, max_restarts=1,
    )
    monkeypatch.setattr(module, "_require_private_directory", lambda path: None)
    monkeypatch.setattr(module, "_require_private_file", lambda path: None)
    processes = []

    def spawn(*args, **kwargs):
        process = FakeProcess(1000 + len(processes))
        processes.append(process)
        if "--verbose" in args[0]:
            kwargs["stdout"].write("offloaded 34/34 layers to GPU\n")
        kwargs["stdout"].flush()
        return process

    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    manager = ModelServiceManager(config)
    monkeypatch.setattr(manager, "_gpu_process_present", lambda: True)
    healthy = [True]

    def handler(request):
        if not healthy[0]:
            return httpx.Response(503)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "test-model"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(manager, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29187", transport=httpx.MockTransport(handler)
    ))
    return manager, processes, healthy


def test_model_requires_gpu_probe_and_becomes_unready_when_api_fails(setup_manager):
    manager, processes, healthy = setup_manager
    manager.start()
    try:
        assert not manager.is_ready()
        manager.verify_loaded()
        assert manager.is_ready()
        healthy[0] = False
        assert not manager.is_ready()
        healthy[0] = True
        processes[0].returncode = 1
        assert not manager.is_ready()
    finally:
        manager.stop()


def test_router_child_uses_private_stop_command_and_rejects_unverified_requests(setup_manager):
    manager, processes, _ = setup_manager
    manager.config.router_child = True
    manager.start()
    child = processes[0]
    with pytest.raises(ModelServiceError, match="MODEL_NOT_READY"):
        manager.complete("test")
    manager.verify_loaded()
    assert manager.complete("test") == "OK"

    class ControlPipe(io.BytesIO):
        def close(self):
            assert self.getvalue() == b"cmd_router_to_child:exit\n"
            child.returncode = 0
            super().close()

    child.stdin = ControlPipe()
    manager.stop()
    assert not child.signals and child.stdin.closed and manager.pid is None


def test_model_restart_is_bounded_and_stop_targets_owned_process(setup_manager):
    manager, processes, _healthy = setup_manager
    manager.start()
    manager.verify_loaded()
    processes[0].returncode = 1
    assert manager.recover_if_exited()
    assert manager.is_ready()
    processes[1].returncode = 2
    with pytest.raises(ModelServiceError, match="RESTART_LIMIT"):
        manager.recover_if_exited()
    manager.stop()


def test_unhealthy_live_model_is_gracefully_restarted(setup_manager, monkeypatch):
    manager, processes, healthy = setup_manager
    manager.start()
    manager.verify_loaded()
    healthy[0] = False
    verify = manager.verify_loaded

    def verify_after_restart():
        healthy[0] = True
        verify()

    monkeypatch.setattr(manager, "verify_loaded", verify_after_restart)
    try:
        assert manager.recover_if_unhealthy()
        assert len(processes[0].signals) == 1
        assert manager.is_ready()
    finally:
        manager.stop()


def test_duplicate_manager_is_refused_and_stop_is_graceful(setup_manager):
    manager, processes, _healthy = setup_manager
    manager.start()
    contender = ModelServiceManager(manager.config)
    try:
        with pytest.raises(ModelServiceError, match="ALREADY_RUNNING"):
            contender.start()
    finally:
        manager.stop()
    assert len(processes) == 1
    assert len(processes[0].signals) == 1


def test_bad_model_hash_does_not_start_a_process(setup_manager):
    manager, processes, _healthy = setup_manager
    manager.config.model.write_bytes(b"modified")
    with pytest.raises(ModelServiceError, match="HASH_MISMATCH"):
        manager.start()
    assert not processes


def test_chat_max_tokens_is_configurable_and_metadata_captured(setup_manager, monkeypatch):
    manager, processes, _healthy = setup_manager
    manager.start()
    manager.verify_loaded()
    captured = []

    def handler(request):
        captured.append(json.loads(request.read()))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "hello"}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 4, "total_tokens": 11},
        })

    monkeypatch.setattr(manager, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29187", transport=httpx.MockTransport(handler)
    ))
    try:
        result = manager.chat_detailed([{"role": "user", "content": "hi"}])
        assert result.content == "hello"
        assert result.finish_reason == "length"
        assert result.completion_tokens == 4
        assert result.total_tokens == 11
        assert captured[-1]["max_tokens"] == 2048
        manager.chat([{"role": "user", "content": "hi"}], max_tokens=512)
        assert captured[-1]["max_tokens"] == 512
        manager.chat_detailed([{"role": "user", "content": "hi"}], max_tokens=4096)
        assert captured[-1]["max_tokens"] == 4096
    finally:
        manager.stop()


def test_spawn_port_conflict_writes_diagnostic_log_and_clear_error(setup_manager, monkeypatch):
    manager, _processes, _healthy = setup_manager
    monkeypatch.setattr(manager, "_port_holder_hint", lambda: " (held by PID 12000)")
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]
        manager.config.port = port
        with pytest.raises(ModelServiceError, match="MODEL_PORT_UNAVAILABLE") as err:
            manager._spawn()
    assert str(port) in str(err.value)
    assert "held by PID 12000" in str(err.value)
    logs = list(manager.config.identity_directory.glob("model-service-*.log"))
    assert len(logs) == 1, "port conflict must still leave a diagnostic log file"
    content = logs[0].read_text(encoding="utf-8")
    assert f"127.0.0.1:{port}" in content
    assert "held by PID 12000" in content


def test_spawn_sets_graph_reuse_disable_and_pool_checkpoint_policy(setup_manager, monkeypatch):
    manager, _processes, _healthy = setup_manager
    manager.config.context_checkpoints = 0
    captured = {}
    original_popen = module.subprocess.Popen

    def capturing_popen(*args, **kwargs):
        captured["argv"] = args[0]
        captured["env"] = kwargs["env"]
        return original_popen(*args, **kwargs)

    monkeypatch.setattr(module.subprocess, "Popen", capturing_popen)
    manager.start()
    try:
        assert captured["env"]["LLAMA_GRAPH_REUSE_DISABLE"] == "1"
        assert captured["env"]["GGML_CUDA_DISABLE_GRAPHS"] == "1"
        argv = captured["argv"]
        assert "--slot-prompt-similarity" in argv
        assert argv[argv.index("--slot-prompt-similarity") + 1] == "0"
        assert "--cache-ram" in argv
        assert argv[argv.index("--cache-ram") + 1] == "0"
        assert argv[argv.index("--ctx-checkpoints") + 1] == "0"
    finally:
        manager.stop()


def test_chat_timeout_force_stops_wedged_process_and_allows_clean_reload(setup_manager, monkeypatch):
    manager, processes, _healthy = setup_manager
    manager.start()
    manager.verify_loaded()
    wedged = processes[0]
    killed = []

    def hang_signal(_sig):
        # Simulate a deadlocked CUDA decode thread that ignores graceful signal.
        pass

    def kill():
        killed.append(wedged.pid)
        wedged.returncode = -9

    wedged.send_signal = hang_signal
    wedged.kill = kill

    def timeout_handler(request):
        assert request.extensions["timeout"]["read"] == 1.25
        raise httpx.ReadTimeout("decode stall")

    monkeypatch.setattr(manager, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29187", transport=httpx.MockTransport(timeout_handler)
    ))
    with pytest.raises(ModelServiceError, match="MODEL_GENERATION_TIMEOUT"):
        manager.chat_detailed([{"role": "user", "content": "hi"}], timeout_seconds=1.25)
    assert killed == [wedged.pid]
    assert manager.pid is None
    assert not manager._lock_held


def test_stop_kills_wedged_process_that_ignores_graceful_exit(setup_manager):
    manager, processes, _healthy = setup_manager
    manager.start()
    wedged = processes[0]
    killed = []
    wedged.send_signal = lambda _sig: None

    def kill():
        killed.append(wedged.pid)
        wedged.returncode = -9

    wedged.kill = kill
    manager.stop(timeout=0.01)
    assert killed == [wedged.pid]
    assert manager.pid is None and not manager._lock_held


def test_old_request_timeout_does_not_stop_replaced_process(setup_manager, monkeypatch):
    manager, processes, _ = setup_manager
    manager.start()
    manager.verify_loaded()
    original_client = manager._client

    def timeout_after_replacement(_request):
        processes[0].returncode = 1
        monkeypatch.setattr(manager, "_client", original_client)
        assert manager.recover_if_exited()
        raise httpx.ReadTimeout("stale generation")

    monkeypatch.setattr(manager, "_client", lambda: httpx.Client(
        base_url="http://127.0.0.1:29187", transport=httpx.MockTransport(timeout_after_replacement),
    ))
    try:
        with pytest.raises(ModelServiceError, match="MODEL_GENERATION_TIMEOUT"):
            manager.complete("test")
        assert manager.pid == processes[1].pid
        assert not processes[1].signals and manager.is_ready()
    finally:
        manager.stop()
