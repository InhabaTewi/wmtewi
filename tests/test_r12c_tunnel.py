import os
import signal
import socket
import subprocess

import pytest

from apps.local_model_worker import r12c_tunnel
from scripts.r13_07_prepare_embedding_socket import assign_socket, prepare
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


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="Uses the Linux SSH host filesystem")
def test_remote_socket_cleanup_removes_only_a_stale_owned_socket(tmp_path):
    path = tmp_path / "gte.sock"
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        server.listen()
        with pytest.raises(FileExistsError, match="active listener"):
            prepare(path)
        assert path.is_socket()
    prepare(path)
    assert not path.exists()
    prepare(path)


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="Uses the Linux SSH host filesystem")
def test_remote_socket_cleanup_refuses_symlink_and_public_directory(tmp_path):
    path = tmp_path / "gte.sock"
    target = tmp_path / "keep"
    target.write_text("preserve")
    path.symlink_to(target)
    with pytest.raises(PermissionError, match="owned Unix socket"):
        prepare(path)
    assert path.is_symlink() and target.read_text() == "preserve"
    path.unlink()
    tmp_path.chmod(0o755)
    with pytest.raises(PermissionError, match="mode-0700"):
        prepare(path)


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="Uses the Linux SSH host filesystem")
def test_remote_assignment_only_accepts_a_private_real_socket(tmp_path):
    path = tmp_path / "gte.sock"
    target = tmp_path / "keep"
    target.write_text("preserve")
    path.symlink_to(target)
    with pytest.raises(PermissionError, match="private socket"):
        assign_socket(path, os.geteuid())
    path.unlink()
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        path.chmod(0o660)
        with pytest.raises(PermissionError, match="private socket"):
            assign_socket(path, os.geteuid())
        path.chmod(0o600)
        assign_socket(path, os.geteuid())
        assert path.stat().st_mode & 0o777 == 0o600
    assert target.read_text() == "preserve"


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows process groups")
def test_reverse_tunnel_retries_preparation_after_an_owned_child_exits(tmp_path, monkeypatch):
    stop = tmp_path / "r12c14-embedding-tunnel.stop"
    remote = "/tmp/dedicated/gte.sock"
    prep_calls = []
    starts = []

    def prep(path):
        prep_calls.append(path)
        return len(prep_calls) > 1

    def launch(args, **kwargs):
        starts.append(args)
        if len(starts) == 2:
            stop.touch()
        return type("Exited", (), {"pid": 123, "poll": lambda self: 1, "returncode": 1})()

    monkeypatch.setattr(windows_r12c14_embedding_tunnel, "_require_private_directory", lambda _: None)
    monkeypatch.setattr(windows_r12c14_embedding_tunnel, "prepare_remote_socket", prep)
    monkeypatch.setattr(windows_r12c14_embedding_tunnel.subprocess, "Popen", launch)
    monkeypatch.setattr(windows_r12c14_embedding_tunnel.time, "sleep", lambda _: None)
    windows_r12c14_embedding_tunnel.run(tmp_path, remote, 25572)
    assert prep_calls == [remote, remote, remote]
    assert len(starts) == 2
    assert all(f"{remote}:127.0.0.1:25572" in command for command in starts)
