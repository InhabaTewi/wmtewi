"""Own a loopback-only SSH tunnel to the isolated R12-C Core."""

import os
import shutil
import signal
import socket
import subprocess
import time
from typing import Literal

import httpx
from pydantic import BaseModel, Field


class TunnelError(RuntimeError):
    pass


class TunnelConfig(BaseModel):
    host_alias: Literal["AliyunServer2"] = "AliyunServer2"
    local_port: int = Field(ge=1024, le=65535)
    startup_timeout_seconds: float = Field(default=30, gt=0, le=120)


class TunnelManager:
    def __init__(self, config: TunnelConfig) -> None:
        self.config = config
        self._process: subprocess.Popen | None = None

    def start(self) -> None:
        if self._process is not None:
            raise TunnelError("TUNNEL_ALREADY_OWNED")
        if os.name != "nt":
            raise TunnelError("TUNNEL_REQUIRES_WINDOWS")
        executable = shutil.which("ssh")
        if executable is None:
            raise TunnelError("SSH_NOT_FOUND")
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", self.config.local_port))
            except OSError as exc:
                raise TunnelError("TUNNEL_PORT_UNAVAILABLE") from exc
        command = [
            executable, "-N", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=2", "-L",
            f"127.0.0.1:{self.config.local_port}:127.0.0.1:51029",
        ]
        command.append(self.config.host_alias)
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        try:
            deadline = time.monotonic() + self.config.startup_timeout_seconds
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    raise TunnelError("SSH_EXITED_DURING_STARTUP")
                if self._owns_listener() and self._core_live():
                    return
                time.sleep(0.5)
            raise TunnelError("TUNNEL_STARTUP_TIMEOUT")
        except (TunnelError, OSError, subprocess.SubprocessError):
            self.stop()
            raise

    def _owns_listener(self) -> bool:
        if self._process is None or self._process.poll() is not None:
            return False
        result = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                "Get-NetTCPConnection -State Listen -ErrorAction Stop | "
                f"Where-Object {{ $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq {self.config.local_port} }} | "
                "Select-Object -ExpandProperty OwningProcess",
            ],
            capture_output=True, text=True, timeout=10, check=True,
        )
        return result.stdout.strip() == str(self._process.pid)

    def _core_live(self) -> bool:
        try:
            with httpx.Client(trust_env=False, timeout=3) as client:
                return client.get(f"http://127.0.0.1:{self.config.local_port}/health/live").status_code == 200
        except httpx.RequestError:
            return False

    def recover_if_exited(self) -> bool:
        if self._process is None:
            self.start()
            return True
        if self._process.poll() is None:
            return False
        self._process = None
        self.start()
        return True

    def stop(self, timeout: float = 10) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            process.send_signal(signal.CTRL_BREAK_EVENT)
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise TunnelError("TUNNEL_GRACEFUL_STOP_TIMEOUT") from exc
        self._process = None
