import os
import signal
import socket
import subprocess

import pytest

from apps.local_model_worker import r12c_tunnel
from scripts import windows_r12c14_embedding_tunnel
from scripts.windows_worker_heartbeat import SingleInstanceLock


def test_tunnel_listener_must_belong_to_owned_process(monkeypatch):
    manager = r12c_tunnel.TunnelManager(r12c_tunnel.TunnelConfig(local_port=25095))
    manager._process = type("Process", (), {"pid": 123, "poll": lambda self: None})()
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, stdout="456\n", stderr=""),
    )
    assert not manager._owns_listener()


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows listener inspection")
def test_tunnel_listener_lookup_handles_unbound_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        manager = r12c_tunnel.TunnelManager(r12c_tunnel.TunnelConfig(local_port=sock.getsockname()[1]))
        manager._process = type("Process", (), {"pid": -1, "poll": lambda self: None})()
        assert not manager._owns_listener()


def test_tunnel_recovery_only_restarts_an_exited_owned_process(monkeypatch):
    manager = r12c_tunnel.TunnelManager(r12c_tunnel.TunnelConfig(local_port=25095))
    manager._process = type("Process", (), {"poll": lambda self: None})()
    starts = []
    monkeypatch.setattr(manager, "start", lambda: starts.append(True))
    assert not manager.recover_if_exited()
    manager._process = type("Process", (), {"poll": lambda self: 1})()
    assert manager.recover_if_exited()
    assert starts == [True]


def test_tunnel_starts_a_new_process_after_a_failed_restart(monkeypatch):
    manager = r12c_tunnel.TunnelManager(r12c_tunnel.TunnelConfig(local_port=25095))
    starts = []
    monkeypatch.setattr(manager, "start", lambda: starts.append(True))
    assert manager.recover_if_exited()
    assert starts == [True]


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows process groups")
def test_embedding_tunnel_recovers_owned_process_and_stops_gracefully(tmp_path, monkeypatch):
    stop = tmp_path / "r12c14-embedding-tunnel.stop"
    processes = []

    class Process:
        def __init__(self, command, **kwargs):
            self.command = command
            self.pid = len(processes) + 1
            self.returncode = 1 if not processes else None
            self.signals = []
            processes.append(self)

        def poll(self):
            return self.returncode

        def send_signal(self, value):
            self.signals.append(value)
            self.returncode = 0

        def wait(self, timeout=None):
            return self.returncode

    def sleep(seconds):
        if seconds == 2:
            stop.touch()

    monkeypatch.setattr(windows_r12c14_embedding_tunnel, "_require_private_directory", lambda _: None)
    monkeypatch.setattr(windows_r12c14_embedding_tunnel.subprocess, "Popen", Process)
    monkeypatch.setattr(windows_r12c14_embedding_tunnel.time, "sleep", sleep)

    windows_r12c14_embedding_tunnel.run(tmp_path)

    assert len(processes) == 2
    assert processes[0].signals == []
    assert processes[1].signals == [signal.CTRL_BREAK_EVENT]
    assert "StrictHostKeyChecking=yes" in processes[1].command
    assert "127.0.0.1:25112:127.0.0.1:25110" in processes[1].command
    assert processes[1].command[-1] == "AliyunServer2"


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows process groups")
def test_embedding_tunnel_refuses_existing_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(windows_r12c14_embedding_tunnel, "_require_private_directory", lambda _: None)
    lock = SingleInstanceLock(tmp_path / "r12c14-embedding-tunnel.lock")
    assert lock.acquire()
    try:
        with pytest.raises(RuntimeError, match="Another process owns"):
            windows_r12c14_embedding_tunnel.run(tmp_path)
    finally:
        lock.release()
