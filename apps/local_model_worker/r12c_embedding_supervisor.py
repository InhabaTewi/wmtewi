"""Supervise the pinned, loopback-only R12-C embedding service."""

import argparse
import json
import math
import os
import signal
import socket
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, field_validator

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from apps.local_model_worker.r12c_embedding_service import DIMENSION, MODEL_ID
from scripts.windows_worker_heartbeat import SingleInstanceLock


class EmbeddingSupervisorError(RuntimeError):
    pass


class EmbeddingSupervisorConfig(BaseModel):
    supervisor_python_executable: Path
    service_python_executable: Path
    project_root: Path
    model_directory: Path
    api_key_file: Path
    identity_directory: Path
    dependency_paths: list[Path] = Field(default_factory=list)
    port: int = Field(default=25110, ge=1024, le=65535)
    startup_timeout_seconds: float = Field(default=180, gt=0, le=600)
    poll_interval_seconds: float = Field(default=2, gt=0, le=30)
    health_interval_seconds: float = Field(default=30, gt=0, le=300)
    restart_delay_seconds: float = Field(default=5, ge=0, le=60)
    max_restarts: int = Field(default=3, ge=0, le=10)

    @field_validator(
        "supervisor_python_executable",
        "service_python_executable",
        "project_root",
        "model_directory",
        "api_key_file",
        "identity_directory",
    )
    @classmethod
    def absolute_path(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError("embedding supervisor paths must be absolute")
        return value


class EmbeddingServiceSupervisor:
    def __init__(self, config: EmbeddingSupervisorConfig) -> None:
        self.config = config
        self._lock = SingleInstanceLock(config.identity_directory / "r12c21-embedding-supervisor.lock")
        self._lock_held = False
        self._process: subprocess.Popen | None = None
        self._log = None
        self._restart_count = 0
        self._stop_file = config.identity_directory / "r12c21-embedding-supervisor.stop"

    def _validate_inputs(self) -> None:
        _require_private_directory(self.config.identity_directory)
        _require_private_file(self.config.api_key_file)
        if self.config.api_key_file.parent != self.config.identity_directory:
            raise EmbeddingSupervisorError("EMBEDDING_KEY_MUST_BE_IN_IDENTITY_DIRECTORY")
        if (
            not self.config.supervisor_python_executable.is_file()
            or not self.config.service_python_executable.is_file()
            or not self.config.project_root.is_dir()
            or not self.config.model_directory.is_dir()
            or any(not path.is_dir() for path in self.config.dependency_paths)
        ):
            raise EmbeddingSupervisorError("EMBEDDING_SERVICE_INPUT_MISSING")
        if self._stop_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_MUST_NOT_BE_A_SYMLINK")
        if self._stop_file.exists():
            _require_private_file(self._stop_file)
            raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_PRESENT")
        lock_path = self.config.identity_directory / "r12c21-embedding-supervisor.lock"
        if lock_path.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_SUPERVISOR_LOCK_MUST_NOT_BE_A_SYMLINK")
        if lock_path.exists():
            _require_private_file(lock_path)

    def _ensure_port_available(self) -> None:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", self.config.port))
            except OSError as exc:
                raise EmbeddingSupervisorError("EMBEDDING_PORT_ALREADY_IN_USE") from exc

    def _emit(self, event: str, **fields) -> None:
        record = json.dumps({
            "event": event,
            "time_utc": datetime.now(UTC).isoformat(),
            "monotonic_ns": time.monotonic_ns(),
            **fields,
        }, ensure_ascii=True)
        print(record, flush=True)
        if self._log is not None:
            self._log.write(record + "\n")
            self._log.flush()

    def _open_log(self) -> None:
        path = self.config.identity_directory / f"r12c21-embedding-{time.time_ns()}.log"
        self._log = path.open("x", encoding="utf-8", buffering=1)
        try:
            _require_private_file(path)
        except ValueError:
            self._log.close()
            self._log = None
            raise

    def start(self) -> None:
        if self._process is not None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_ALREADY_OWNED")
        self._validate_inputs()
        self._ensure_port_available()
        if not self._lock.acquire():
            raise EmbeddingSupervisorError("EMBEDDING_SUPERVISOR_ALREADY_RUNNING")
        self._lock_held = True
        try:
            self._open_log()
            self._spawn()
        except (OSError, ValueError):
            self._close_log()
            self._release_lock()
            raise

    def _client(self) -> httpx.Client:
        _require_private_file(self.config.api_key_file)
        api_key = self.config.api_key_file.read_text(encoding="utf-8").strip()
        if not api_key:
            raise EmbeddingSupervisorError("EMBEDDING_API_KEY_EMPTY")
        return httpx.Client(
            base_url=f"http://127.0.0.1:{self.config.port}",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=10,
            trust_env=False,
        )

    def is_ready(self) -> bool:
        process = self._process
        if process is None or process.poll() is not None:
            return False
        try:
            with self._client() as client:
                models = client.get("/v1/models")
                models.raise_for_status()
                data = models.json().get("data")
                if not isinstance(data, list) or not any(
                    isinstance(item, dict) and item.get("id") == MODEL_ID for item in data
                ):
                    return False
                response = client.post(
                    "/v1/embeddings",
                    json={"model": MODEL_ID, "input": "R12-C embedding supervisor health probe"},
                )
                response.raise_for_status()
                payload = response.json()
                vectors = payload.get("data")
                if payload.get("model") != MODEL_ID or not isinstance(vectors, list) or len(vectors) != 1:
                    return False
                if not isinstance(vectors[0], dict):
                    return False
                vector = vectors[0].get("embedding")
                return (
                    isinstance(vector, list)
                    and len(vector) == DIMENSION
                    and all(
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and math.isfinite(value)
                        for value in vector
                    )
                )
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
            return False

    def verify_loaded(self) -> None:
        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while time.monotonic() < deadline:
            if self._stop_requested():
                raise EmbeddingSupervisorError("EMBEDDING_STOP_REQUESTED_DURING_STARTUP")
            process = self._process
            if process is None:
                raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
            if process.poll() is not None:
                raise EmbeddingSupervisorError("EMBEDDING_PROCESS_EXITED_DURING_STARTUP")
            if self.is_ready():
                self._emit("embedding_ready", model=MODEL_ID, dimension=DIMENSION, pid=process.pid)
                return
            time.sleep(min(self.config.poll_interval_seconds, 1))
        raise EmbeddingSupervisorError("EMBEDDING_STARTUP_TIMEOUT")

    def _stop_requested(self) -> bool:
        if self._stop_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_MUST_NOT_BE_A_SYMLINK")
        if not self._stop_file.exists():
            return False
        _require_private_file(self._stop_file)
        return True

    def _restart(self, reason: str) -> None:
        if self._restart_count >= self.config.max_restarts:
            self._emit("embedding_restart_limit_reached", reason=reason, attempts=self._restart_count)
            raise EmbeddingSupervisorError("EMBEDDING_RESTART_LIMIT_REACHED")
        self._restart_count += 1
        self._emit("embedding_restart", reason=reason, attempt=self._restart_count)
        self._process = None
        if self.config.restart_delay_seconds:
            time.sleep(self.config.restart_delay_seconds)
        self._ensure_port_available()
        self._spawn()
        self.verify_loaded()

    def _spawn(self) -> None:
        if self._log is None:
            raise EmbeddingSupervisorError("EMBEDDING_LOG_MISSING")
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            [str(self.config.project_root), *(str(path) for path in self.config.dependency_paths)]
        )
        for name in ("HF_TOKEN", "HF_HUB_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
            env.pop(name, None)
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        self._process = subprocess.Popen(
            [
                str(self.config.service_python_executable), "-u", "-m",
                "apps.local_model_worker.r12c_embedding_service",
                "--model-directory", str(self.config.model_directory),
                "--api-key-file", str(self.config.api_key_file),
                "--port", str(self.config.port),
            ],
            cwd=self.config.project_root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        self._emit("embedding_process_started", pid=self._process.pid, port=self.config.port)

    def recover_if_exited(self) -> bool:
        process = self._process
        if process is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
        exit_code = process.poll()
        if exit_code is None:
            return False
        self._emit("embedding_process_exited", pid=process.pid, exit_code=exit_code)
        self._restart("process_exit")
        return True

    def recover_if_unhealthy(self) -> bool:
        process = self._process
        if process is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
        if self.is_ready():
            return False
        if process.poll() is None:
            self._stop_process(process, 30)
        self._emit("embedding_process_unhealthy", pid=process.pid, exit_code=process.poll())
        self._restart("health_probe_failed")
        return True

    def run_forever(self) -> None:
        self.start()
        try:
            self.verify_loaded()
            next_probe = time.monotonic() + self.config.health_interval_seconds
            while not self._stop_requested():
                if self.recover_if_exited():
                    next_probe = time.monotonic() + self.config.health_interval_seconds
                    continue
                if time.monotonic() >= next_probe:
                    if self.is_ready():
                        process = self._process
                        self._emit("embedding_heartbeat", model=MODEL_ID, dimension=DIMENSION,
                                   pid=process.pid if process else None)
                    else:
                        self.recover_if_unhealthy()
                    next_probe = time.monotonic() + self.config.health_interval_seconds
                time.sleep(self.config.poll_interval_seconds)
            self._emit("embedding_stop_requested")
        finally:
            try:
                self.stop()
            finally:
                if self._process is None and self._stop_file.exists() and not self._stop_file.is_symlink():
                    self._stop_file.unlink()

    def stop(self) -> None:
        process = self._process
        if process is not None and process.poll() is None:
            self._stop_process(process, 30)
        self._process = None
        self._close_log()
        self._release_lock()

    @staticmethod
    def _stop_process(process: subprocess.Popen, timeout: float) -> None:
        process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise EmbeddingSupervisorError("EMBEDDING_GRACEFUL_STOP_TIMEOUT") from exc

    def _close_log(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None

    def _release_lock(self) -> None:
        if self._lock_held:
            self._lock.release()
            self._lock_held = False


def load_config(path: Path) -> EmbeddingSupervisorConfig:
    _require_private_file(path)
    return EmbeddingSupervisorConfig.model_validate_json(path.read_text(encoding="utf-8"))


def request_stop(identity_directory: Path) -> None:
    _require_private_directory(identity_directory)
    path = identity_directory / "r12c21-embedding-supervisor.stop"
    if path.is_symlink():
        raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_MUST_NOT_BE_A_SYMLINK")
    if path.exists():
        _require_private_file(path)
        raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_ALREADY_EXISTS")
    with path.open("x", encoding="utf-8") as marker:
        marker.write(datetime.now(UTC).isoformat())
    _require_private_file(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--request-stop", action="store_true")
    parser.add_argument("--check-config", action="store_true")
    args = parser.parse_args()
    if args.check_config:
        config = load_config(args.config)
        EmbeddingServiceSupervisor(config)._validate_inputs()
        print("EMBEDDING_SUPERVISOR_CONFIG_VALID", flush=True)
        return
    if args.request_stop:
        config = load_config(args.config)
        request_stop(config.identity_directory)
        print("EMBEDDING_STOP_REQUESTED", flush=True)
        return
    config = load_config(args.config)
    EmbeddingServiceSupervisor(config).run_forever()


if __name__ == "__main__":
    main()
