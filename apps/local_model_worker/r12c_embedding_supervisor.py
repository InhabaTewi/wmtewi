"""Supervise the pinned, loopback-only R12-C embedding service."""

import argparse
import json
import os
import socket
import stat
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import BaseModel, Field, field_validator

from apps.local_model_worker.config import (
    _require_private_directory,
    _require_private_file,
    require_machine_protected_file,
)
from apps.local_model_worker.private_file import PrivateSingleInstanceLock as SingleInstanceLock
from apps.local_model_worker.private_file import open_private
from apps.local_model_worker.r12c_claim_admission import ClaimAdmissionError, ClaimAdmissionFile
from apps.local_model_worker.r12c_embedding_service import (
    ASSET_HASHES,
    DIMENSION,
    MAINTENANCE_FILE,
    MODEL_ID,
    asset_sha256,
)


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
    drain_timeout_seconds: float = Field(default=30, gt=0, le=600)
    start_in_maintenance: bool = False
    probe_key_file: Path | None = None
    allow_real_managed: bool = False
    worker_id: str | None = None
    claim_admission_file: Path | None = None

    @field_validator(
        "supervisor_python_executable",
        "service_python_executable",
        "project_root",
        "model_directory",
        "api_key_file",
        "identity_directory",
        "claim_admission_file",
    )
    @classmethod
    def absolute_path(cls, value: Path) -> Path:
        if value is not None and not value.is_absolute():
            raise ValueError("embedding supervisor paths must be absolute")
        return value


def _process_exists(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            error = ctypes.get_last_error()
            if error == 87:  # ERROR_INVALID_PARAMETER
                return False
            raise OSError(error, "Unable to inspect owned service process")
        try:
            result = kernel32.WaitForSingleObject(handle, 0)
            if result == 0:  # WAIT_OBJECT_0
                return False
            if result == 0x102:  # WAIT_TIMEOUT
                return True
            raise OSError(ctypes.get_last_error(), "Unable to inspect owned service process")
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _managed_service_executable(executable: Path) -> Path:
    """Avoid the Windows venv redirector while retaining its argv[0]."""
    if os.name != "nt":
        raise EmbeddingSupervisorError("EMBEDDING_MANAGED_WINDOWS_REQUIRED")
    for directory in (executable.parent, executable.parent.parent):
        config = directory / "pyvenv.cfg"
        try:
            config.lstat()
        except FileNotFoundError:
            continue
        if config.is_symlink() or not config.is_file():
            raise EmbeddingSupervisorError("EMBEDDING_VENV_CONFIG_INVALID")
        with config.open("rb") as stream:
            content = stream.read(65537)
        if len(content) > 65536:
            raise EmbeddingSupervisorError("EMBEDDING_VENV_CONFIG_INVALID")
        try:
            lines = content.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise EmbeddingSupervisorError("EMBEDDING_VENV_CONFIG_INVALID") from exc
        homes = [value.strip() for line in lines if "=" in line
                 for key, value in [line.split("=", 1)] if key.strip().lower() == "home"]
        if (len(homes) != 1 or not Path(homes[0]).is_absolute()
                or executable.name.lower() not in {"python.exe", "pythonw.exe"}):
            raise EmbeddingSupervisorError("EMBEDDING_VENV_CONFIG_INVALID")
        base = Path(homes[0]) / executable.name
        if not base.is_file():
            raise EmbeddingSupervisorError("EMBEDDING_VENV_BASE_INTERPRETER_MISSING")
        return base
    return executable


def _windows_loopback_listeners(port: int) -> set[tuple[str, int]]:
    if os.name != "nt":
        raise EmbeddingSupervisorError("EMBEDDING_WINDOWS_LISTENER_IDENTITY_REQUIRED")
    import ctypes
    from ctypes import wintypes

    class TcpRow(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in
                    ("state", "local_address", "local_port", "remote_address", "remote_port", "pid")]

    query = ctypes.WinDLL("iphlpapi", use_last_error=True).GetExtendedTcpTable
    query.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), wintypes.BOOL,
                      wintypes.ULONG, wintypes.ULONG, wintypes.ULONG]
    query.restype = wintypes.DWORD
    size = wintypes.ULONG()
    result = query(None, ctypes.byref(size), False, socket.AF_INET, 3, 0)
    for _ in range(4):
        if result != 122 or not 4 <= size.value <= 16 * 1024 * 1024:
            raise EmbeddingSupervisorError(f"EMBEDDING_LISTENER_QUERY_FAILED:{result}")
        buffer = ctypes.create_string_buffer(size.value)
        result = query(buffer, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if result == 0:
            count = wintypes.DWORD.from_buffer_copy(buffer).value
            offset = ctypes.sizeof(wintypes.DWORD)
            if offset + count * ctypes.sizeof(TcpRow) > len(buffer):
                raise EmbeddingSupervisorError("EMBEDDING_LISTENER_TABLE_INVALID")
            owners = set()
            for index in range(count):
                row = TcpRow.from_buffer_copy(buffer, offset + index * ctypes.sizeof(TcpRow))
                address = socket.inet_ntoa(bytes(ctypes.c_uint32(row.local_address)))
                if (row.state == 2 and address in {"127.0.0.1", "0.0.0.0"}
                        and socket.ntohs(row.local_port & 0xffff) == port):
                    owners.add((address, row.pid))
            return owners
    raise EmbeddingSupervisorError(f"EMBEDDING_LISTENER_QUERY_FAILED:{result}")


class EmbeddingServiceSupervisor:
    def __init__(self, config: EmbeddingSupervisorConfig) -> None:
        self.config = config
        self._lock = SingleInstanceLock(config.identity_directory / "r12c21-embedding-supervisor.lock")
        self._lock_held = False
        self._process: subprocess.Popen | None = None
        self._log = None
        self._restart_count = 0
        self._stop_file = config.identity_directory / "r12c21-embedding-supervisor.stop"
        self._maintenance_file = config.identity_directory / MAINTENANCE_FILE
        self._ownership_file = config.identity_directory / "r12c21-embedding-child-owned.json"
        self._ownership_registered = False
        self._retain_ownership = False
        self._instance_id: str | None = None
        self._startup_incomplete = False
        self._child_spawned = False
        self._health_failures: list[tuple[str, float]] = []
        self._health_unresolved = False
        self._shutdown_unconfirmed = False
        self.cancel_start = threading.Event()
        self.on_cancel_delivered: Callable[[], None] | None = None
        self._stop_signal_lock = threading.Lock()
        self._stop_signal_attempted = False
        self._managed_generation: str | None = None
        self._managed_instance_id: str | None = None
        self._managed_process_created: Callable[[], None] | None = None
        self._managed_creation_state = "SERVICE_NOT_CREATED"
        self._managed_expected_executable: Path | None = None

    def _validate_inputs(self) -> None:
        _require_private_directory(self.config.identity_directory)
        _require_private_file(self.config.api_key_file)
        if self.config.api_key_file.parent != self.config.identity_directory:
            raise EmbeddingSupervisorError("EMBEDDING_KEY_MUST_BE_IN_IDENTITY_DIRECTORY")
        if self.config.start_in_maintenance:
            if (self.config.probe_key_file is None
                    or self.config.probe_key_file.parent != self.config.identity_directory
                    or self.config.max_restarts != 0):
                raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_START_CONFIG_INVALID")
            _require_private_file(self.config.probe_key_file)
        elif self.config.probe_key_file is not None:
            raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_START_CONFIG_INVALID")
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
        if self._maintenance_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_MUST_NOT_BE_A_SYMLINK")
        if self._maintenance_file.exists():
            _require_private_file(self._maintenance_file)
            if not self.config.start_in_maintenance:
                raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_PRESENT")
        elif self.config.start_in_maintenance:
            raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_REQUIRED")
        if self._ownership_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_OWNERSHIP_MARKER_MUST_NOT_BE_A_SYMLINK")
        if self._ownership_file.exists():
            _require_private_file(self._ownership_file)
            raise EmbeddingSupervisorError("EMBEDDING_OWNERSHIP_MARKER_PRESENT")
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

    def _ensure_service_lock_available(self) -> None:
        path = self.config.identity_directory / "embedding-service.lock"
        if path.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_SERVICE_LOCK_MUST_NOT_BE_A_SYMLINK")
        lock = SingleInstanceLock(path)
        if not lock.acquire():
            raise EmbeddingSupervisorError("EMBEDDING_SERVICE_ALREADY_RUNNING")
        try:
            _require_private_file(path)
        finally:
            lock.release()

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
        self._log = open_private(path, "x", encoding="utf-8", buffering=1)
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
        if not self._lock_held:
            if not self._lock.acquire():
                raise EmbeddingSupervisorError("EMBEDDING_SUPERVISOR_ALREADY_RUNNING")
            self._lock_held = True
        try:
            self._ensure_service_lock_available()
            self._open_log()
            self._spawn()
        except (OSError, ValueError, EmbeddingSupervisorError):
            if self._startup_incomplete and self._managed_generation is not None:
                raise
            if self._startup_incomplete:
                self._stop_starting_process(self._process)
                self._clear_ownership()
                self._process = None
                self._startup_incomplete = False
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

    def _health(self) -> dict:
        result = {"http": "UNKNOWN", "model": "UNKNOWN", "inference": "UNKNOWN",
                  "active_requests": None, "maintenance": None, "warmup_pending": None,
                  "recent_inference_failures": 0}
        process = self._process
        if process is None or process.poll() is not None:
            return result
        try:
            with self._client() as client:
                status = client.get("/v1/status")
                status.raise_for_status()
                state = status.json()
                if (not isinstance(state, dict) or state.get("instance_id") != self._instance_id
                        or self._instance_id is None or type(state.get("maintenance")) is not bool
                        or type(state.get("active_requests")) is not int or state["active_requests"] < 0
                        or type(state.get("model_ready")) is not bool
                        or state.get("last_inference") not in ("PASS", "FAIL", "UNKNOWN")
                        or type(state.get("recent_inference_failures")) is not int
                        or not 0 <= state["recent_inference_failures"] <= 3
                        or (self.config.start_in_maintenance and type(state.get("warmup_pending")) is not bool)):
                    return result
                result.update(http="PASS", active_requests=state["active_requests"],
                              maintenance=state["maintenance"], inference=state["last_inference"],
                              recent_inference_failures=state["recent_inference_failures"],
                              warmup_pending=state.get("warmup_pending"))
                if state["maintenance"] and not self.config.start_in_maintenance:
                    return result
                result["model"] = "FAIL"
                models = client.get("/v1/models")
                models.raise_for_status()
                payload = models.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if state["model_ready"] and isinstance(data, list) and any(
                    isinstance(item, dict) and item.get("id") == MODEL_ID for item in data
                ):
                    result["model"] = "PASS"
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
            self._emit("embedding_health_check_error", error=type(exc).__name__, http=result["http"])
        return result

    def is_ready(self) -> bool:
        health = self._health()
        return health["http"] == "PASS" and health["model"] == "PASS" and health["maintenance"] is False

    def verify_loaded(self) -> None:
        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while time.monotonic() < deadline:
            if self.cancel_start.is_set():
                raise EmbeddingSupervisorError("EMBEDDING_START_CANCELLED")
            if self._stop_requested():
                raise EmbeddingSupervisorError("EMBEDDING_STOP_REQUESTED_DURING_STARTUP")
            process = self._process
            if process is None:
                raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
            if process.poll() is not None:
                raise EmbeddingSupervisorError("EMBEDDING_PROCESS_EXITED_DURING_STARTUP")
            if self._managed_generation is not None:
                progress = self._progress_record()
                if progress is None or progress.get("event") != "HTTP_BIND_READY":
                    time.sleep(min(self.config.poll_interval_seconds, 1))
                    continue
                if (progress.get("pid") != process.pid
                        or _windows_loopback_listeners(self.config.port) != {("127.0.0.1", process.pid)}
                        or process.poll() is not None):
                    raise EmbeddingSupervisorError("EMBEDDING_LISTENER_OWNERSHIP_UNCONFIRMED")
            if self.config.start_in_maintenance:
                health = self._health()
                ready = (health["http"] == "PASS" and health["model"] == "PASS"
                         and health["maintenance"] is True and health["warmup_pending"] is True
                         and health["active_requests"] == 0)
                if ready:
                    with _maintenance_control_lock(self.config.identity_directory):
                        if not self._maintenance_requested():
                            raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_REQUIRED")
                        self._probe_maintenance()
                        health = self._health()
                        ready = (health["http"] == "PASS" and health["model"] == "PASS"
                                 and health["maintenance"] is True and health["active_requests"] == 0
                                 and health["inference"] == "PASS" and health["warmup_pending"] is True)
                        if not ready:
                            raise EmbeddingSupervisorError("EMBEDDING_PROBE_POSTCHECK_FAILED")
                        self._complete_warmup()
                        health = self._health()
                        ready = (health["http"] == "PASS" and health["model"] == "PASS"
                                 and health["maintenance"] is True and health["active_requests"] == 0
                                 and health["inference"] == "PASS" and health["warmup_pending"] is False)
                        if not ready:
                            raise EmbeddingSupervisorError("EMBEDDING_WARMUP_COMPLETION_UNCONFIRMED")
            else:
                ready = self.is_ready()
            if ready:
                if self.cancel_start.is_set():
                    raise EmbeddingSupervisorError("EMBEDDING_START_CANCELLED")
                self._startup_incomplete = False
                self._emit("embedding_ready", model=MODEL_ID, dimension=DIMENSION, pid=process.pid,
                           startup_self_test="PASS",
                           http_inference="PASS" if self.config.start_in_maintenance else "UNKNOWN")
                return
            time.sleep(min(self.config.poll_interval_seconds, 1))
        current, completed = self._startup_progress()
        self._emit("embedding_startup_timeout", pid=self._process.pid if self._process else None,
                   current_stage=current, last_completed_stage=completed)
        raise EmbeddingSupervisorError(
            f"EMBEDDING_STARTUP_TIMEOUT:current={current}:last_completed={completed}"
        )

    def _probe_maintenance(self) -> None:
        self._warmup_request("/internal/embedding-probe", {"status": "PASS", "model": MODEL_ID,
                                                           "dimensions": DIMENSION})

    def _complete_warmup(self) -> None:
        self._warmup_request("/internal/embedding-warmup-complete", {"status": "PASS"})

    def _warmup_request(self, endpoint: str, expected: dict[str, str | int]) -> None:
        path = self.config.probe_key_file
        if path is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROBE_KEY_MISSING")
        _require_private_file(path)
        key = path.read_text(encoding="utf-8").strip()
        try:
            with self._client() as client:
                response = client.post(endpoint, headers={"Authorization": f"Bearer {key}"})
                response.raise_for_status()
                if response.json() != expected:
                    raise EmbeddingSupervisorError("EMBEDDING_PROBE_RESPONSE_INVALID")
        except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
            self._emit("embedding_probe_error", error=type(exc).__name__)
            raise EmbeddingSupervisorError("EMBEDDING_PROBE_UNCONFIRMED") from exc

    def _progress_record(self) -> dict | None:
        if self._instance_id is None:
            return None
        path = self.config.identity_directory / f"r12c21-embedding-startup-{self._instance_id}.jsonl"
        phases = {"ASSET_VERIFY", "TORCH_IMPORT", "GPU_CHECK", "TOKENIZER_LOAD", "MODEL_LOAD",
                  "CUDA_TRANSFER", "EMBEDDING_PROBE", "GPU_PID_VERIFY", "HTTP_BIND"}
        events = {f"{phase}_{suffix}" for phase in phases for suffix in ("START", "DONE")}
        events.add("HTTP_BIND_READY")
        events.update({"CHILD_STOP_REQUESTED", "DRAIN_TIMEOUT", "SERVER_WAIT_TIMEOUT",
                       "SERVER_STOP_REQUESTED", "SERVICE_EXITING"})
        try:
            if path.is_symlink():
                raise ValueError("startup progress is a symlink")
            _require_private_file(path)
            with path.open("rb") as source:
                data = source.read(16385)
            if len(data) > 16384:
                raise ValueError("startup progress is oversized")
            lines = data.split(b"\n")[:-1]
            if not lines:
                raise ValueError("startup progress has no complete event")
            progress = json.loads(lines[-1])
            if (not isinstance(progress, dict) or progress.get("instance_id") != self._instance_id
                    or progress.get("event") not in events
                    or progress.get("last_completed") not in
                    {event for event in events if event.endswith(("_DONE", "_READY"))} | {"NONE"}):
                raise ValueError("startup progress is invalid")
            return progress
        except (OSError, ValueError, TypeError) as exc:
            self._emit("embedding_startup_progress_unavailable", error=type(exc).__name__)
            return None

    def _startup_progress(self) -> tuple[str, str]:
        progress = self._progress_record()
        if progress is None:
            return "UNKNOWN", "UNKNOWN"
        return progress["event"], progress["last_completed"]

    def _stop_requested(self) -> bool:
        if self._stop_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_MUST_NOT_BE_A_SYMLINK")
        if not self._stop_file.exists():
            return False
        _require_private_file(self._stop_file)
        return True

    def _restart(self, reason: str) -> None:
        if self._maintenance_requested():
            raise EmbeddingSupervisorError("EMBEDDING_RESTART_BLOCKED_BY_MAINTENANCE")
        if self._restart_count >= self.config.max_restarts:
            self._retain_ownership = True
            self._emit("embedding_restart_limit_reached", reason=reason, attempts=self._restart_count)
            raise EmbeddingSupervisorError("EMBEDDING_RESTART_LIMIT_REACHED")
        if self._process is not None and self._process.poll() is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_STILL_RUNNING")
        self._restart_count += 1
        self._emit("embedding_restart", reason=reason, attempt=self._restart_count)
        self._clear_ownership()
        self._process = None
        if self.config.restart_delay_seconds:
            time.sleep(self.config.restart_delay_seconds)
        self._ensure_port_available()
        self._ensure_service_lock_available()
        self._spawn()
        self.verify_loaded()
        self._health_failures.clear()
        self._health_unresolved = False

    def _spawn(self) -> None:
        if self._log is None:
            raise EmbeddingSupervisorError("EMBEDDING_LOG_MISSING")
        if self._process is not None or self._ownership_registered:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_ALREADY_OWNED")
        with self._stop_signal_lock:
            self._stop_signal_attempted = False
        env = os.environ.copy()
        site_paths = [str(self.config.project_root), *(str(path) for path in self.config.dependency_paths)]
        for name in ("HF_TOKEN", "HF_HUB_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
            env.pop(name, None)
        env["HF_HUB_OFFLINE"] = "1"
        env["TRANSFORMERS_OFFLINE"] = "1"
        env["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
        self._instance_id = uuid.uuid4().hex
        env["R12C_EMBEDDING_INSTANCE_ID"] = self._instance_id
        if self._managed_generation is not None:
            if self._managed_instance_id is None:
                raise EmbeddingSupervisorError("EMBEDDING_MANAGED_INSTANCE_ID_MISSING")
            env["R12C_MANAGER_SUPERVISOR_INSTANCE_ID"] = self._managed_instance_id
            env["R12C_MANAGER_GENERATION"] = self._managed_generation
            identity = getattr(self, "_managed_supervisor_identity", None)
            if not isinstance(identity, dict):
                raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SUPERVISOR_IDENTITY_MISSING")
            env["R12C_MANAGER_SUPERVISOR_IDENTITY"] = json.dumps(identity, separators=(",", ":"))
        else:
            env.pop("R12C_MANAGER_SUPERVISOR_INSTANCE_ID", None)
            env.pop("R12C_MANAGER_GENERATION", None)
            env.pop("R12C_MANAGER_SUPERVISOR_IDENTITY", None)
        executable = (_managed_service_executable(self.config.service_python_executable)
                      if self._managed_generation is not None else None)
        managed_site_packages = None
        if executable is not None and executable != self.config.service_python_executable:
            managed_site_packages = self.config.service_python_executable.parent.parent / "Lib" / "site-packages"
            if not managed_site_packages.is_dir():
                raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SITE_PACKAGES_MISSING")
            site_paths.append(str(managed_site_packages))
        env["PYTHONPATH"] = os.pathsep.join(site_paths)
        if self._managed_generation is not None and self._managed_process_created is None:
            raise EmbeddingSupervisorError("EMBEDDING_MANAGED_PROCESS_RECORDER_MISSING")
        self._managed_expected_executable = executable
        with open_private(self._ownership_file, "x", encoding="utf-8") as marker:
            self._ownership_registered = True
            marker.write(json.dumps({"instance_id": self._instance_id, "supervisor_pid": os.getpid(),
                                     "time_utc": datetime.now(UTC).isoformat()}) + "\n")
        _require_private_file(self._ownership_file)
        flags = getattr(subprocess, "DETACHED_PROCESS", 0)
        try:
            module = "apps.local_model_worker.r12c_embedding_service"
            service_arguments = [
                "--model-directory", str(self.config.model_directory),
                "--api-key-file", str(self.config.api_key_file),
                "--port", str(self.config.port),
                "--supervised", "--drain-timeout", str(self.config.drain_timeout_seconds),
            ]
            if self.config.start_in_maintenance:
                if self.config.probe_key_file is None:
                    raise EmbeddingSupervisorError("EMBEDDING_PROBE_KEY_MISSING")
                service_arguments.extend(["--start-in-maintenance", "--probe-key-file",
                                          str(self.config.probe_key_file)])
            if managed_site_packages is not None:
                command = [
                    str(self.config.service_python_executable), "-u", "-c",
                    "import runpy,site,sys; module=sys.argv[1]; site.addsitedir(sys.argv[2]); "
                    "sys.argv=[module,*sys.argv[3:]]; runpy.run_module(module,run_name='__main__')",
                    module, str(managed_site_packages), *service_arguments,
                ]
            else:
                command = [str(self.config.service_python_executable), "-u", "-m", module,
                           *service_arguments]
            if self._managed_generation is not None:
                self._managed_creation_state = "CREATION_UNCONFIRMED"
            self._process = subprocess.Popen(
                command,
                cwd=self.config.project_root,
                env=env,
                stdin=subprocess.PIPE,
                stdout=self._log,
                stderr=subprocess.STDOUT,
                creationflags=flags,
                **({"executable": str(executable)} if executable is not None else {}),
            )
            self._child_spawned = True
        except (OSError, ValueError, EmbeddingSupervisorError):
            if self._managed_generation is not None and self._managed_creation_state == "CREATION_UNCONFIRMED":
                self._startup_incomplete = True
                self._retain_ownership = True
            else:
                self._clear_ownership()
            raise
        self._startup_incomplete = True
        if self._managed_generation is not None:
            self._managed_creation_state = "SERVICE_CREATED_IDENTITY_INCOMPLETE"
            if self._managed_process_created is None:
                raise EmbeddingSupervisorError("EMBEDDING_MANAGED_PROCESS_RECORDER_MISSING")
            self._managed_process_created()
        with open_private(self._ownership_file, "a", encoding="utf-8") as marker:
            marker.write(json.dumps({"instance_id": self._instance_id, "child_pid": self._process.pid}) + "\n")
        self._emit("embedding_process_started", pid=self._process.pid, port=self.config.port)

    def _ensure_owned_process_exited(self, *, allow_unregistered_managed_exit: bool = False) -> None:
        if self._process is not None and self._process.poll() is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_STILL_RUNNING")
        if self._process is not None:
            progress = self._progress_record()
            pid = progress.get("pid") if progress is not None else None
            managed = self._managed_generation is not None
            identity_reader = getattr(self, "_managed_service_identity", None)
            service_identity = identity_reader() if managed and identity_reader is not None else None
            service_exit = getattr(self, "_managed_service_exit", None)
            if managed and service_identity is None and allow_unregistered_managed_exit:
                model_instance = self._instance_id
                registration = (self.config.identity_directory /
                                f"r12c21-embedding-service-{model_instance}.json")
                if (self._process.poll() is None or pid != self._process.pid
                        or registration.exists() or registration.is_symlink()):
                    raise EmbeddingSupervisorError("EMBEDDING_FAILED_START_EXIT_UNCONFIRMED")
                return
            if (managed and isinstance(service_identity, tuple) and len(service_identity) == 3
                    and service_identity[0] == self._process.pid and service_exit is not None):
                if isinstance(pid, int) and not isinstance(pid, bool) and 0 < pid <= 0xFFFFFFFF:
                    if pid != service_identity[0]:
                        raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SERVICE_IDENTITY_UNCONFIRMED")
                if service_exit()[0] != "EXITED":
                    raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SERVICE_EXIT_UNCONFIRMED")
                return
            if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= 0xFFFFFFFF:
                raise EmbeddingSupervisorError("EMBEDDING_SERVICE_PROCESS_ID_UNKNOWN")
            if managed and (not isinstance(service_identity, tuple) or len(service_identity) != 3
                            or pid != service_identity[0]):
                raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SERVICE_IDENTITY_UNCONFIRMED")
            if pid != self._process.pid:
                try:
                    if _process_exists(pid):
                        raise EmbeddingSupervisorError("EMBEDDING_SERVICE_PROCESS_STILL_RUNNING")
                except OSError as exc:
                    raise EmbeddingSupervisorError("EMBEDDING_SERVICE_PROCESS_STATUS_UNKNOWN") from exc
            if managed:
                if service_exit is None or service_exit()[0] != "EXITED":
                    raise EmbeddingSupervisorError("EMBEDDING_MANAGED_SERVICE_EXIT_UNCONFIRMED")

    def _clear_ownership(self, *, allow_unregistered_managed_exit: bool = False) -> None:
        if not self._ownership_registered:
            return
        self._ensure_owned_process_exited(
            allow_unregistered_managed_exit=allow_unregistered_managed_exit)
        if self._ownership_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_OWNERSHIP_MARKER_MUST_NOT_BE_A_SYMLINK")
        _require_private_file(self._ownership_file)
        with self._ownership_file.open("rb") as marker:
            first_line = marker.readline(4097)
        try:
            record = json.loads(first_line)
        except ValueError as exc:
            raise EmbeddingSupervisorError("EMBEDDING_OWNERSHIP_MARKER_INVALID") from exc
        if (len(first_line) > 4096 or not isinstance(record, dict)
                or record.get("instance_id") != self._instance_id):
            raise EmbeddingSupervisorError("EMBEDDING_OWNERSHIP_MARKER_INVALID")
        self._ownership_file.unlink()
        self._ownership_registered = False
        if self._process is not None:
            self._emit("embedding_child_exit_confirmed", pid=self._process.pid)

    def _clear_failed_start_ownership(self, generation: str,
                                      process_identity: tuple[int, str, str]) -> None:
        from apps.local_model_worker.gpu_supervisor_control import _popen_identity

        process = self._process
        service_identity = getattr(self, "_managed_service_identity", lambda: None)()
        service_exit = getattr(self, "_managed_service_exit", None)
        service_exit_result = (
            service_exit() if service_identity is not None and service_exit is not None else None
        )
        if (self._managed_generation != generation or process is None
                or not isinstance(process_identity, tuple) or len(process_identity) != 3
                or process_identity[0] != process.pid or process.poll() is None
                or _popen_identity(process) != process_identity
                or (service_identity is not None
                    and (service_identity != process_identity or service_exit_result is None
                         or service_exit_result[0] != "EXITED"
                         or type(service_exit_result[1]) is not int))):
            raise EmbeddingSupervisorError("EMBEDDING_FAILED_START_IDENTITY_UNCONFIRMED")
        progress = self._progress_record()
        if not isinstance(progress, dict) or progress.get("pid") != process.pid:
            raise EmbeddingSupervisorError("EMBEDDING_FAILED_START_PROGRESS_UNCONFIRMED")
        self._ensure_owned_process_exited(allow_unregistered_managed_exit=True)
        self._clear_ownership(allow_unregistered_managed_exit=True)
        self._process = None

    def recover_if_exited(self) -> bool:
        process = self._process
        if process is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
        exit_code = process.poll()
        if exit_code is None:
            return False
        if self._maintenance_requested():
            return False
        self._emit("embedding_process_exited", pid=process.pid, exit_code=exit_code)
        self._restart("process_exit")
        return True

    def recover_if_unhealthy(self) -> bool:
        process = self._process
        if process is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_NOT_STARTED")
        if self._maintenance_requested():
            self._emit("embedding_maintenance_active", pid=process.pid)
            self._health_failures.clear()
            return False
        if self._health_unresolved:
            return False
        health = self._health()
        self._emit("embedding_health", pid=process.pid, **health)
        if health["maintenance"] is True or self._maintenance_requested():
            self._health_failures.clear()
            return False
        inference_failed = health["recent_inference_failures"] >= 3
        if health["http"] == "PASS" and health["model"] == "PASS" and not inference_failed:
            self._health_failures.clear()
            return False
        kind = "MODEL" if health["http"] == "PASS" and health["model"] == "FAIL" else "UNKNOWN"
        if inference_failed:
            kind = "INFERENCE"
        self._health_failures.append((kind, time.monotonic()))
        if kind != "INFERENCE" and len(self._health_failures) < 3:
            return False
        window = max(60.0, 4 * self.config.health_interval_seconds + 30 + self.config.poll_interval_seconds)
        confirmed = (kind == "INFERENCE" or
                     (all(failure == "MODEL" for failure, _ in self._health_failures)
                      and self._health_failures[-1][1] - self._health_failures[0][1] <= window))
        if not confirmed or health["active_requests"] != 0:
            self._health_unresolved = True
            self._emit("embedding_health_unresolved", pid=process.pid, reason=kind,
                       active_requests=health["active_requests"])
            return False
        if process.poll() is None and not self._drain_and_stop(process, skip_if_maintenance=True):
            self._emit("embedding_maintenance_active", pid=process.pid)
            self._health_failures.clear()
            return False
        self._emit("embedding_process_unhealthy", pid=process.pid, exit_code=process.poll(), reason=kind)
        self._restart("health_failure_confirmed")
        self._health_failures.clear()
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
                    if self._maintenance_requested():
                        self._emit("embedding_maintenance_active")
                    else:
                        self.recover_if_unhealthy()
                    next_probe = time.monotonic() + self.config.health_interval_seconds
                time.sleep(self.config.poll_interval_seconds)
            self._emit("embedding_stop_requested")
        finally:
            try:
                if self._shutdown_unconfirmed:
                    self._emit("embedding_ownership_retained", reason="shutdown_unconfirmed")
                    self._close_log()
                    self._release_lock()
                else:
                    self.stop()
            finally:
                if self._process is None and self._stop_file.exists() and not self._stop_file.is_symlink():
                    self._stop_file.unlink()

    def stop(self) -> None:
        process = self._process
        if self._startup_incomplete:
            self._stop_starting_process(process)
        elif process is not None and process.poll() is None:
            self._drain_and_stop(process)
        if self._retain_ownership:
            self._emit("embedding_ownership_retained", reason="restart_limit_reached")
        else:
            self._clear_ownership()
        self._process = None
        self._startup_incomplete = False
        self._close_log()
        self._release_lock()

    def _stop_starting_process(self, process: subprocess.Popen | None) -> None:
        marker_error: Exception | None = None
        stop_attempted = False
        try:
            with _maintenance_control_lock(self.config.identity_directory):
                if self._managed_generation is not None:
                    _verify_maintenance_owner(self.config.identity_directory, self._managed_generation)
                else:
                    try:
                        if not self._maintenance_requested():
                            _request_maintenance(self.config.identity_directory)
                    except (OSError, ValueError, EmbeddingSupervisorError) as exc:
                        marker_error = exc
                        self._emit("embedding_startup_failure_marker_error", error=type(exc).__name__)
                if process is not None and process.poll() is None:
                    stop_attempted = True
                    self._stop_process(process, self.config.drain_timeout_seconds + 5)
        except (OSError, ValueError, EmbeddingSupervisorError) as exc:
            if (self._managed_generation is None and not stop_attempted
                    and process is not None and process.poll() is None):
                try:
                    self._stop_process(process, self.config.drain_timeout_seconds + 5)
                except EmbeddingSupervisorError as stop_exc:
                    self._emit("embedding_startup_cleanup_failed", pid=process.pid, error=str(stop_exc),
                               maintenance_marker_present=self._maintenance_file.exists())
                    raise
            self._emit("embedding_startup_cleanup_failed", pid=process.pid if process else None,
                       error=type(exc).__name__, maintenance_marker_present=self._maintenance_file.exists())
            raise
        if marker_error is not None:
            raise EmbeddingSupervisorError("EMBEDDING_STARTUP_FAILURE_MARKER_UNAVAILABLE") from marker_error
        self._emit("embedding_startup_launcher_exit_observed", pid=process.pid if process else None,
                   maintenance_marker_present=True)

    def _maintenance_requested(self) -> bool:
        if self._maintenance_file.is_symlink():
            raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_MUST_NOT_BE_A_SYMLINK")
        if not self._maintenance_file.exists():
            return False
        _require_private_file(self._maintenance_file)
        return True

    def _drain_and_stop(self, process: subprocess.Popen, *, skip_if_maintenance: bool = False) -> bool:
        try:
            with _maintenance_control_lock(self.config.identity_directory):
                if self._managed_generation is not None:
                    _verify_maintenance_owner(self.config.identity_directory, self._managed_generation)
                if skip_if_maintenance and self._maintenance_requested():
                    return False
                self._drain_and_stop_locked(process)
                return True
        except (OSError, ValueError, EmbeddingSupervisorError):
            self._shutdown_unconfirmed = True
            self._emit("embedding_shutdown_unconfirmed", pid=process.pid)
            raise

    def _drain_and_stop_locked(self, process: subprocess.Popen) -> None:
        created = not self._maintenance_requested()
        if created:
            _request_maintenance(self.config.identity_directory)
        deadline = time.monotonic() + self.config.drain_timeout_seconds
        try:
            with self._client() as client:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise EmbeddingSupervisorError("EMBEDDING_DRAIN_TIMEOUT")
                    response = client.get("/v1/status", timeout=min(remaining, 2))
                    response.raise_for_status()
                    state = response.json()
                    if not isinstance(state, dict):
                        raise EmbeddingSupervisorError("EMBEDDING_DRAIN_STATUS_INVALID")
                    active = state.get("active_requests")
                    if (state.get("instance_id") != self._instance_id or self._instance_id is None
                            or state.get("maintenance") is not True or type(active) is not int or active < 0):
                        raise EmbeddingSupervisorError("EMBEDDING_DRAIN_STATUS_INVALID")
                    if active == 0:
                        break
                    time.sleep(min(self.config.poll_interval_seconds, remaining))
        except (httpx.HTTPError, OSError, ValueError, TypeError) as exc:
            raise EmbeddingSupervisorError("EMBEDDING_DRAIN_STATUS_UNAVAILABLE") from exc
        self._stop_process(process, 30)
        if self._ownership_registered:
            self._ensure_owned_process_exited()
        if created:
            _resume_maintenance(self.config.identity_directory, allow_stop_marker=True)

    def _stop_process(self, process: subprocess.Popen, timeout: float) -> None:
        try:
            with self._stop_signal_lock:
                if process is not self._process:
                    raise EmbeddingSupervisorError("EMBEDDING_SHUTDOWN_PROCESS_NOT_OWNED")
                if self._stop_signal_attempted:
                    raise EmbeddingSupervisorError("EMBEDDING_SHUTDOWN_ALREADY_ATTEMPTED")
                if process.stdin is None:
                    raise EmbeddingSupervisorError("EMBEDDING_SHUTDOWN_PIPE_UNAVAILABLE")
                self._stop_signal_attempted = True
                process.stdin.write(b"S")
                process.stdin.flush()
            if self.cancel_start.is_set() and self.on_cancel_delivered is not None:
                self.on_cancel_delivered()
            process.wait(timeout=timeout)
        except OSError as exc:
            raise EmbeddingSupervisorError("EMBEDDING_SHUTDOWN_PIPE_FAILED") from exc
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


def load_config(path: Path, *, machine_protected: bool = False,
                authorized_sid: str | None = None) -> EmbeddingSupervisorConfig:
    if machine_protected:
        if not authorized_sid:
            raise ValueError("R12C_MACHINE_PROTECTED_FILE_AUTHORIZATION_REQUIRED")
        require_machine_protected_file(path, authorized_sid)
    else:
        _require_private_file(path)
    return EmbeddingSupervisorConfig.model_validate_json(path.read_text(encoding="utf-8"))


def real_managed_admission(config: EmbeddingSupervisorConfig) -> dict[str, str]:
    """Return static admission evidence; UNKNOWN never satisfies required evidence."""
    def path_exists_as(path: Path | None, expected: Callable[[int], bool]) -> str:
        if not isinstance(path, Path):
            return "UNKNOWN"
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            return "NOT_SATISFIED"
        except OSError:
            return "UNKNOWN"
        return "CONFIRMED" if expected(mode) else "NOT_SATISFIED"

    assets = "CONFIRMED" if ASSET_HASHES else "NOT_SATISFIED"
    for name, expected in ASSET_HASHES.items():
        try:
            actual = asset_sha256(config.model_directory / name)
        except FileNotFoundError:
            assets = "NOT_SATISFIED"
            break
        except OSError:
            assets = "UNKNOWN"
            break
        if actual != expected:
            assets = "NOT_SATISFIED"
            break
    claim_state = "UNKNOWN"
    worker_id = getattr(config, "worker_id", None)
    claim_admission_file = getattr(config, "claim_admission_file", None)
    if worker_id and claim_admission_file is not None:
        try:
            ClaimAdmissionFile(claim_admission_file, worker_id).require_closed_and_idle()
            claim_state = "CONFIRMED"
        except ClaimAdmissionError:
            claim_state = "NOT_SATISFIED"
        except (OSError, RuntimeError, ValueError):
            claim_state = "UNKNOWN"
    isolation = "UNKNOWN"
    try:
        identity_directory = config.identity_directory.resolve()
        model_directory = config.model_directory.resolve()
        api_key_file = config.api_key_file
        probe_key_file = config.probe_key_file
        paths_are_separate = (
            identity_directory != model_directory
            and identity_directory not in model_directory.parents
            and model_directory not in identity_directory.parents
        )
        maintenance_configured = (
            config.start_in_maintenance
            and config.max_restarts == 0
            and api_key_file.resolve().parent == identity_directory
            and probe_key_file is not None
            and probe_key_file.resolve().parent == identity_directory
        )
        if paths_are_separate and maintenance_configured:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind(("127.0.0.1", config.port))
            isolation = "CONFIRMED"
        else:
            isolation = "NOT_SATISFIED"
    except (AttributeError, OSError, RuntimeError, ValueError):
        isolation = "NOT_SATISFIED"
    return {
        "configuration": "CONFIRMED" if config.allow_real_managed else "NOT_SATISFIED",
        "model_directory_exists": path_exists_as(config.model_directory, stat.S_ISDIR),
        "identity_directory_exists": path_exists_as(getattr(config, "identity_directory", None), stat.S_ISDIR),
        "service_interpreter_exists": path_exists_as(config.service_python_executable, stat.S_ISREG),
        "model_weights": assets,
        "gpu_process_ownership": "UNKNOWN",
        "gpu_budget_and_reserve": "UNKNOWN",
        "tasks_and_leases": claim_state,
        "isolated_identity_and_port": isolation,
    }


def require_real_managed_admission(config: EmbeddingSupervisorConfig) -> dict[str, str]:
    evidence = real_managed_admission(config)
    required = ("configuration", "model_directory_exists", "identity_directory_exists",
                "service_interpreter_exists",
                "model_weights", "tasks_and_leases", "isolated_identity_and_port")
    if not evidence or any(evidence.get(key) != "CONFIRMED" for key in required):
        raise EmbeddingSupervisorError("REAL_MANAGED_ADMISSION_UNCONFIRMED")
    return evidence


def request_stop(identity_directory: Path) -> None:
    _require_private_directory(identity_directory)
    path = identity_directory / "r12c21-embedding-supervisor.stop"
    if path.is_symlink():
        raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_MUST_NOT_BE_A_SYMLINK")
    if path.exists():
        _require_private_file(path)
        raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_ALREADY_EXISTS")
    with open_private(path, "x", encoding="utf-8") as marker:
        marker.write(datetime.now(UTC).isoformat())
    _require_private_file(path)


@contextmanager
def _maintenance_control_lock(identity_directory: Path) -> Iterator[None]:
    _require_private_directory(identity_directory)
    path = identity_directory / "r12c21-embedding-maintenance.lock"
    if path.is_symlink():
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_LOCK_MUST_NOT_BE_A_SYMLINK")
    if path.exists():
        _require_private_file(path)
    lock = SingleInstanceLock(path)
    if not lock.acquire():
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_CONTROL_BUSY")
    try:
        _require_private_file(path)
        yield
    finally:
        lock.release()


def _request_maintenance(identity_directory: Path, generation: str | None = None) -> None:
    _require_private_directory(identity_directory)
    path = identity_directory / MAINTENANCE_FILE
    if path.is_symlink():
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_MUST_NOT_BE_A_SYMLINK")
    with open_private(path, "x", encoding="utf-8") as marker:
        marker.write(json.dumps({"generation": generation}) if generation else datetime.now(UTC).isoformat())
    _require_private_file(path)


def _verify_maintenance_owner(identity_directory: Path, generation: str | None,
                              *, allow_stop_marker: bool = False) -> Path:
    _require_private_directory(identity_directory)
    path = identity_directory / MAINTENANCE_FILE
    if path.is_symlink():
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_MUST_NOT_BE_A_SYMLINK")
    if not allow_stop_marker and (identity_directory / "r12c21-embedding-supervisor.stop").exists():
        raise EmbeddingSupervisorError("EMBEDDING_STOP_MARKER_PRESENT")
    _require_private_file(path)
    with path.open("r", encoding="utf-8") as marker:
        content = marker.read(4097)
    if len(content) > 4096:
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_MARKER_INVALID")
    try:
        marker_data = json.loads(content)
    except ValueError:
        marker_data = None
    owner = marker_data.get("generation") if isinstance(marker_data, dict) else None
    if owner != generation or (generation is not None and not owner):
        raise EmbeddingSupervisorError("EMBEDDING_MAINTENANCE_OWNER_MISMATCH")
    return path


def _resume_maintenance(identity_directory: Path, *, allow_stop_marker: bool = False,
                        generation: str | None = None) -> None:
    _verify_maintenance_owner(identity_directory, generation, allow_stop_marker=allow_stop_marker).unlink()


def request_maintenance(identity_directory: Path, *, generation: str | None = None) -> None:
    with _maintenance_control_lock(identity_directory):
        _request_maintenance(identity_directory, generation)


def resume_maintenance(identity_directory: Path, *, generation: str | None = None,
                       commit_guard: Callable[[], AbstractContextManager[None]] | None = None) -> None:
    with _maintenance_control_lock(identity_directory):
        path = _verify_maintenance_owner(identity_directory, generation)
        with commit_guard() if commit_guard is not None else nullcontext():
            path.unlink()


def transfer_maintenance(identity_directory: Path, old_generation: str, new_generation: str) -> None:
    with _maintenance_control_lock(identity_directory):
        path = _verify_maintenance_owner(identity_directory, old_generation)
        temporary = identity_directory / f".maintenance-{uuid.uuid4().hex}.tmp"
        try:
            with open_private(temporary, "x", encoding="utf-8") as marker:
                marker.write(json.dumps({"generation": new_generation}))
                marker.flush()
                os.fsync(marker.fileno())
            _require_private_file(temporary)
            _verify_maintenance_owner(identity_directory, old_generation)
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--request-stop", action="store_true")
    action.add_argument("--request-maintenance", action="store_true")
    action.add_argument("--resume", action="store_true")
    action.add_argument("--check-config", action="store_true")
    action.add_argument("--manager-controlled", action="store_true")
    parser.add_argument("--machine-protected-config", action="store_true")
    parser.add_argument("--authorized-sid")
    parser.add_argument("--instance-id")
    parser.add_argument("--generation")
    parser.add_argument("--isolated-synthetic-test", action="store_true")
    parser.add_argument("--isolated-real-managed", action="store_true")
    parser.add_argument("--synthetic-fail-start", action="store_true")
    args = parser.parse_args()
    if args.manager_controlled:
        if (args.isolated_synthetic_test == args.isolated_real_managed
                or not args.instance_id or not args.generation):
            parser.error("--manager-controlled requires exactly one isolated mode and instance identity")
        if args.machine_protected_config and (not args.isolated_real_managed or not args.authorized_sid):
            parser.error("--machine-protected-config requires real-managed mode and authorized SID")
        if args.authorized_sid and not args.machine_protected_config:
            parser.error("--authorized-sid requires --machine-protected-config")
        from apps.local_model_worker.gpu_supervisor_control import SupervisorControl, SyntheticServiceSupervisor

        config = load_config(args.config, machine_protected=args.machine_protected_config,
                             authorized_sid=args.authorized_sid)
        if not config.start_in_maintenance or config.max_restarts != 0:
            raise EmbeddingSupervisorError("MANAGED_ISOLATION_CONFIG_INVALID")
        if args.isolated_synthetic_test:
            if config.model_directory != config.identity_directory:
                raise EmbeddingSupervisorError("SYNTHETIC_ISOLATION_CONFIG_INVALID")
            supervisor = SyntheticServiceSupervisor(config)
            supervisor.fail_start = args.synthetic_fail_start
        else:
            if args.synthetic_fail_start:
                parser.error("--synthetic-fail-start requires synthetic mode")
            require_real_managed_admission(config)
            supervisor = EmbeddingServiceSupervisor(config)
        control = SupervisorControl(supervisor, args.instance_id,
                                    args.generation, config.identity_directory)
        stop_event = threading.Event()
        threading.Thread(target=lambda: (control.exit_reported.wait(), stop_event.set()), daemon=True).start()
        control.serve(stop_event=stop_event)
        return
    if args.isolated_synthetic_test:
        parser.error("--isolated-synthetic-test requires --manager-controlled")
    if args.isolated_real_managed:
        parser.error("--isolated-real-managed requires --manager-controlled")
    if args.synthetic_fail_start:
        parser.error("--synthetic-fail-start requires --manager-controlled")
    if args.instance_id or args.generation:
        parser.error("--instance-id and --generation require --manager-controlled")
    if args.machine_protected_config or args.authorized_sid:
        parser.error("--machine-protected-config and --authorized-sid require --manager-controlled")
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
    if args.request_maintenance or args.resume:
        config = load_config(args.config)
        if args.request_maintenance:
            request_maintenance(config.identity_directory)
            print("EMBEDDING_MAINTENANCE_REQUESTED", flush=True)
        else:
            resume_maintenance(config.identity_directory)
            print("EMBEDDING_MAINTENANCE_RESUMED", flush=True)
        return
    config = load_config(args.config)
    EmbeddingServiceSupervisor(config).run_forever()


if __name__ == "__main__":
    main()
