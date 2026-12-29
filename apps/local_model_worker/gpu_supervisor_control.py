"""Instance-bound Windows control channel for an embedding supervisor."""

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from apps.local_model_worker.gpu_gte_adapter import windows_process_identity
from apps.local_model_worker.private_file import open_private
from apps.local_model_worker.r12c_embedding_supervisor import (
    EmbeddingServiceSupervisor, EmbeddingSupervisorConfig, EmbeddingSupervisorError, _process_exists,
)

_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)\b(password|passwd|token|secret|api[_-]?key|authorization)\b\s*[:=]\s*"
    r"(?:bearer\s+)?(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_VALUE = re.compile(r"(?i)\bbearer\s+\S+")
PROCESS_EVIDENCE_PROTOCOL = 2


def _safe_exception_message(exc: BaseException) -> str:
    parts = [str(value) if type(value) in {str, int, float, bool} or value is None
             else f"<{type(value).__name__}>" for value in exc.args]
    message = ", ".join(parts)
    message = _SENSITIVE_ASSIGNMENT.sub("<redacted>", message)
    message = _BEARER_VALUE.sub("Bearer <redacted>", message)
    return message[:2048]


def _exception_diagnostics(exc: BaseException) -> dict:
    seen: set[int] = set()

    def describe(current: BaseException | None, relation: str, depth: int = 0) -> dict | None:
        if current is None:
            return None
        if depth >= 8:
            return {"relation": relation, "truncated": True}
        if id(current) in seen:
            return {"relation": relation, "type": type(current).__name__, "reference": True}
        seen.add(id(current))
        frames = traceback.extract_tb(current.__traceback__) if current.__traceback__ is not None else []
        return {
            "relation": relation,
            "type": type(current).__name__,
            "message": _safe_exception_message(current),
            "frames": [{"file": frame.filename, "line": frame.lineno, "function": frame.name}
                       for frame in frames[-32:]],
            "cause": describe(current.__cause__, "cause", depth + 1),
            "context": describe(current.__context__, "context", depth + 1),
            "context_suppressed": current.__suppress_context__,
        }

    chain = describe(exc, "raised")
    return {
        "error_message": _safe_exception_message(exc),
        "traceback": chain["frames"] if chain is not None else [],
        "exception_chain": chain,
    }


def _pipe_client_pid(pipe) -> int:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_pid = kernel.GetNamedPipeClientProcessId
    get_pid.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    get_pid.restype = wintypes.BOOL
    pid = wintypes.ULONG()
    if not get_pid(int(pipe), ctypes.byref(pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    return pid.value


def _popen_handle_creation(process: subprocess.Popen) -> tuple[int, str]:
    import pywintypes
    import win32process

    handle = getattr(process, "_handle", None)
    if handle is None:
        raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_MISSING")
    try:
        if win32process.GetProcessId(int(handle)) != process.pid:
            raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_PID_MISMATCH")
        created = win32process.GetProcessTimes(int(handle))["CreationTime"].isoformat()
        return process.pid, created
    except pywintypes.error as exc:
        raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_IDENTITY_UNAVAILABLE") from exc


def _popen_identity(process: subprocess.Popen) -> tuple[int, str, str]:
    pid, created = _popen_handle_creation(process)
    handle = process._handle
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        query = kernel.QueryFullProcessImageNameW
        query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        query.restype = wintypes.BOOL
        size = wintypes.DWORD(32768)
        image = ctypes.create_unicode_buffer(size.value)
        if not query(int(handle), 0, image, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return pid, os.path.normcase(os.path.abspath(image.value)), created
    except OSError as exc:
        raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_IMAGE_UNAVAILABLE") from exc


def _owned_handle_matches(process: subprocess.Popen, identity: tuple[int, str, str]) -> bool:
    pid, created = _popen_handle_creation(process)
    if (pid, created) != (identity[0], identity[2]):
        return False
    return process.poll() is not None or _popen_identity(process) == tuple(identity)


class SyntheticServiceSupervisor(EmbeddingServiceSupervisor):
    """Fixed, GPU-free child used only by the explicitly isolated manager configuration."""

    fail_start = False

    def __init__(self, config: EmbeddingSupervisorConfig) -> None:
        super().__init__(config)
        self._synthetic_child: subprocess.Popen | None = None

    def _spawn(self) -> None:
        self._instance_id = uuid.uuid4().hex
        with open_private(self._ownership_file, "x", encoding="utf-8") as marker:
            self._ownership_registered = True
            marker.write(json.dumps({"instance_id": self._instance_id, "supervisor_pid": os.getpid()}) + "\n")
            marker.flush()
            os.fsync(marker.fileno())
        executable = Path(sys.base_prefix) / "python.exe"
        # The fixed child cannot load site hooks or spawn a service behind a launcher.
        self._process = subprocess.Popen(
            [str(executable), "-I", "-S", "-u", "-c",
             f"import sys,time; sys.stdin.buffer.read(1); time.sleep({4 if self.fail_start else 1})"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
        self._synthetic_child = self._process
        self._child_spawned = True
        self._startup_incomplete = True
        with open_private(self._ownership_file, "a", encoding="utf-8") as marker:
            marker.write(json.dumps({"instance_id": self._instance_id, "child_pid": self._process.pid}) + "\n")
            marker.flush()
            os.fsync(marker.fileno())
        progress = self.config.identity_directory / f"r12c21-embedding-startup-{self._instance_id}.jsonl"
        with open_private(progress, "x", encoding="utf-8") as stream:
            stream.write(json.dumps({"instance_id": self._instance_id, "event": "MODEL_LOAD_START",
                                     "last_completed": "NONE", "pid": self._process.pid}) + "\n")
        if self.fail_start:
            raise RuntimeError("SYNTHETIC_STARTUP_FAILURE")

    def _ensure_owned_process_exited(self) -> None:
        process = self._process
        if process is None or process is not self._synthetic_child:
            return super()._ensure_owned_process_exited()
        if process.poll() is None:
            raise EmbeddingSupervisorError("EMBEDDING_PROCESS_STILL_RUNNING")

    def verify_loaded(self) -> None:
        if self._process is None or self._process.poll() is not None:
            raise RuntimeError("SYNTHETIC_CHILD_NOT_RUNNING")


def _uuid(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return uuid.UUID(value).hex == value
    except ValueError:
        return False


def _token_identity(token) -> tuple[str, bool]:
    import win32security

    sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    return (win32security.ConvertSidToStringSid(sid),
            bool(win32security.GetTokenInformation(token, win32security.TokenElevation)))


def current_token_identity() -> tuple[str, bool]:
    import win32api
    import win32con
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        return _token_identity(token)
    finally:
        token.Close()


def _popen_token_sid(process: subprocess.Popen) -> str:
    import pywintypes
    import win32con
    import win32security

    try:
        token = win32security.OpenProcessToken(int(process._handle), win32con.TOKEN_QUERY)
    except pywintypes.error as exc:
        raise RuntimeError("SUPERVISOR_PROCESS_TOKEN_UNAVAILABLE") from exc
    try:
        return _token_identity(token)[0]
    finally:
        token.Close()


def _windows_process_descendants(root_pid: int) -> list[int]:
    if os.name != "nt" or type(root_pid) is not int or root_pid <= 0:
        raise RuntimeError("SUPERVISOR_PROCESS_TREE_UNAVAILABLE")

    class ProcessEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot_processes = kernel.CreateToolhelp32Snapshot
    snapshot_processes.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot_processes.restype = wintypes.HANDLE
    first = kernel.Process32FirstW
    first.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry32)]
    first.restype = wintypes.BOOL
    next_process = kernel.Process32NextW
    next_process.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry32)]
    next_process.restype = wintypes.BOOL
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL
    snapshot = snapshot_processes(0x00000002, 0)
    invalid_handle = wintypes.HANDLE(-1).value
    if snapshot == invalid_handle:
        raise ctypes.WinError(ctypes.get_last_error())
    parents: dict[int, int] = {}
    try:
        entry = ProcessEntry32()
        entry.dwSize = ctypes.sizeof(entry)
        if not first(snapshot, ctypes.byref(entry)):
            raise ctypes.WinError(ctypes.get_last_error())
        while True:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            entry.dwSize = ctypes.sizeof(entry)
            if not next_process(snapshot, ctypes.byref(entry)):
                error = ctypes.get_last_error()
                if error != 18:
                    raise ctypes.WinError(error)
                break
    finally:
        close_handle(snapshot)

    descendants: set[int] = set()
    frontier = {root_pid}
    while frontier:
        children = {pid for pid, parent in parents.items() if parent in frontier and pid not in descendants}
        descendants.update(children)
        frontier = children
    return sorted(descendants)


@dataclass(frozen=True)
class SupervisorIdentity:
    pid: int
    image: str
    created: str
    sid: str
    elevated: bool
    instance_id: str
    generation: str

    def __post_init__(self) -> None:
        if (type(self.pid) is not int or self.pid <= 0 or not os.path.isabs(self.image)
                or not self.created or not self.sid or type(self.elevated) is not bool
                or not _uuid(self.instance_id) or not _uuid(self.generation)):
            raise ValueError("SUPERVISOR_IDENTITY_INVALID")

    @property
    def pipe_name(self) -> str:
        return rf"\\.\pipe\wmtewi-gte-supervisor-{self.instance_id}"


def _verify_server(pipe, expected: SupervisorIdentity):
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32con
    import win32security

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_pid = kernel.GetNamedPipeServerProcessId
    get_pid.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    get_pid.restype = wintypes.BOOL
    pid = wintypes.ULONG()
    if not get_pid(int(pipe), ctypes.byref(pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    if pid.value != expected.pid:
        raise RuntimeError("SUPERVISOR_SERVER_PID_MISMATCH")
    process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    verified = False
    try:
        if windows_process_identity(pid.value) != (os.path.normcase(os.path.abspath(expected.image)), expected.created):
            raise RuntimeError("SUPERVISOR_SERVER_PROCESS_MISMATCH")
        token = win32security.OpenProcessToken(process, win32con.TOKEN_QUERY)
        try:
            if _token_identity(token) != (expected.sid, expected.elevated):
                raise RuntimeError("SUPERVISOR_SERVER_TOKEN_MISMATCH")
            if expected.elevated:
                from apps.local_model_worker.gpu_manager import _verify_server_token
                _verify_server_token(process, expected.sid)
        finally:
            token.Close()
        verified = True
        return process
    finally:
        if not verified:
            process.Close()


class SupervisorClient:
    def __init__(self, identity: SupervisorIdentity) -> None:
        self.identity = identity

    def request(self, operation: str, operation_id: str | None = None, *, registration: dict | None = None) -> dict:
        import pywintypes
        import win32con
        import win32file
        import win32pipe

        from apps.local_model_worker.gpu_manager import MAX_MESSAGE, PIPE_TIMEOUT

        actions = {"PAUSE_ADMISSION", "DRAIN", "RESUME_ADMISSION", "HEALTH"}
        if operation not in {"STATUS", "OWNERSHIP", "REQUEST_STOP", "STOP_STATUS", "RECONCILE_STOP",
                             "REGISTER_SERVICE", "CLOSE_FAILED_START", *actions}:
            raise ValueError("SUPERVISOR_OPERATION_INVALID")
        if (operation == "REGISTER_SERVICE") != isinstance(registration, dict):
            raise ValueError("SUPERVISOR_REGISTRATION_INVALID")
        if ((operation in {"REQUEST_STOP", "CLOSE_FAILED_START", *actions} and not _uuid(operation_id))
                or (operation == "OWNERSHIP" and operation_id is not None and not _uuid(operation_id))
                or (operation not in {"REQUEST_STOP", "CLOSE_FAILED_START", "OWNERSHIP", *actions}
                    and operation_id is not None)):
            raise ValueError("SUPERVISOR_OPERATION_ID_INVALID")
        connect_deadline = time.monotonic() + PIPE_TIMEOUT
        while True:
            remaining = connect_deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("SUPERVISOR_CONNECT_TIMEOUT")
            win32pipe.WaitNamedPipe(self.identity.pipe_name, max(1, int(remaining * 1000)))
            try:
                pipe = win32file.CreateFile(self.identity.pipe_name, 0x00120183, 0, None,
                                            win32con.OPEN_EXISTING, 0, None)
                break
            except pywintypes.error as exc:
                if exc.winerror != 231 or time.monotonic() >= connect_deadline:
                    raise
                time.sleep(min(0.02, max(0, connect_deadline - time.monotonic())))
        process = None
        try:
            process = _verify_server(pipe, self.identity)
            win32pipe.SetNamedPipeHandleState(pipe, win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_NOWAIT,
                                             None, None)
            message = {"operation": operation, "instance_id": self.identity.instance_id,
                       "generation": self.identity.generation}
            if operation_id is not None:
                message["operation_id"] = operation_id
            if registration is not None:
                message["registration"] = registration
            win32file.WriteFile(pipe, json.dumps(message).encode("utf-8"))
            deadline = time.monotonic() + PIPE_TIMEOUT
            while time.monotonic() < deadline:
                try:
                    _, data = win32file.ReadFile(pipe, MAX_MESSAGE + 1)
                    if len(data) > MAX_MESSAGE:
                        raise ValueError("SUPERVISOR_RESPONSE_TOO_LARGE")
                    result = json.loads(data)
                    if not isinstance(result, dict):
                        raise ValueError("SUPERVISOR_RESPONSE_INVALID")
                    win32file.WriteFile(pipe, b"ACK")
                    return result
                except pywintypes.error as exc:
                    if exc.winerror not in (232, 536):
                        raise
                    time.sleep(0.02)
            raise TimeoutError("SUPERVISOR_RESPONSE_TIMEOUT")
        finally:
            pipe.Close()
            if process is not None:
                process.Close()


class SupervisorControl:
    """Serve one supervisor; its worker is the sole caller of stop()."""

    def __init__(self, supervisor: EmbeddingServiceSupervisor, instance_id: str,
                 generation: str, directory: Path) -> None:
        if os.name != "nt" or not _uuid(instance_id) or not _uuid(generation):
            raise ValueError("SUPERVISOR_CONTROL_INVALID")
        _require_private_directory(directory)
        sid, elevated = current_token_identity()
        image, created = windows_process_identity(os.getpid())
        self.identity = SupervisorIdentity(os.getpid(), image, created, sid, elevated, instance_id, generation)
        self.supervisor = supervisor
        self.supervisor._managed_generation = generation
        self.supervisor._managed_instance_id = instance_id
        self.supervisor._managed_supervisor_identity = asdict(self.identity)
        self.path = directory / f"gpu-supervisor-{instance_id}.jsonl"
        self.lock = threading.RLock()
        self.stop_requested = threading.Event()
        self.work_available = threading.Event()
        self.done = threading.Event()
        self.exit_reported = threading.Event()
        self.close_failed_start_result: dict | None = None
        self.child_identity: tuple[int, str, str] | None = None
        self.child_sid: str | None = None
        self.child_process: subprocess.Popen | None = None
        self.os_identity_persisted = False
        self.owned_handle: int | None = None
        self.descendants_before_stop: list[int] | None = None
        self.service_identity: tuple[int, str, str] | None = None
        self.service_process = None
        self.supervisor._managed_service_exit = self._service_exit
        self.supervisor._managed_service_identity = lambda: self.service_identity
        self.supervisor._managed_process_created = self._capture_child
        self.stop_id: str | None = None
        self.cleanup_id: str | None = None
        self.phase = "STARTING"
        self.startup_stage = "UNKNOWN"
        self.error: str | None = None
        self.exit_code: int | None = None
        self.stop_calls = 0
        self.stop_result_persisted = False
        self.admission_state = "PAUSED"
        self.actions: dict[str, dict] = {}
        self.pending_action: str | None = None
        self.last_action: str | None = None
        self.action_executing = False
        self.last_health: dict | None = None
        supervisor_module = sys.modules.get("apps.local_model_worker.r12c_embedding_supervisor")
        runtime_module_paths = {
            "gpu_supervisor_control": os.path.abspath(__file__),
            "r12c_embedding_supervisor": os.path.abspath(supervisor_module.__file__)
            if supervisor_module is not None and isinstance(getattr(supervisor_module, "__file__", None), str)
            else "UNKNOWN",
        }
        with open_private(self.path, "x", encoding="utf-8") as stream:
            stream.write(json.dumps({"event": "supervisor_created", "instance_id": instance_id,
                                     "generation": generation, "pid": os.getpid(),
                                     "image": image, "created": created, "sid": sid,
                                     "elevated": elevated, "stop_result_protocol": PROCESS_EVIDENCE_PROTOCOL,
                                     "runtime_module_paths": runtime_module_paths,
                                     "synthetic": type(supervisor) is SyntheticServiceSupervisor}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        _require_private_file(self.path)

    def _append(self, event: str, **data) -> None:
        with open_private(self.path, "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"event": event, "instance_id": self.identity.instance_id,
                                     "generation": self.identity.generation, **data}) + "\n")
            stream.flush()
            os.fsync(stream.fileno())

    def _stop_evidence(self, exit_code: int | None = None) -> dict:
        synthetic = type(self.supervisor) is SyntheticServiceSupervisor
        process = self.child_process
        child_sid = getattr(self, "child_sid", None)
        observation_error = None
        if (exit_code is None and process is not None and process is getattr(self.supervisor, "_process", None)
                and isinstance(self.child_identity, (tuple, list)) and len(self.child_identity) == 3
                and process.pid == self.child_identity[0]):
            try:
                exit_code = process.poll()
            except (OSError, ValueError) as exc:
                observation_error = f"{type(exc).__name__}: {exc}"
        same_service = (synthetic and self.child_process is not None
                        and self.supervisor._synthetic_child is self.child_process)
        service_identity = getattr(self, "service_identity", None)
        service_exit, service_code = self._service_exit()
        if same_service:
            service_identity = self.child_identity
            service_exit = "EXITED" if exit_code is not None else "UNKNOWN"
            service_code = exit_code if exit_code is not None else "UNKNOWN"
        evidence = {"child_identity": self.child_identity or "NOT_RECORDED",
                "child_sid": child_sid or "NOT_RECORDED",
                "service_identity": service_identity or "NOT_RECORDED",
                "launcher_exit": "EXITED" if exit_code is not None else "UNKNOWN",
                "launcher_exit_code": exit_code if exit_code is not None else "UNKNOWN",
                "service_exit": service_exit, "service_exit_code": service_code,
                "descendants": "UNKNOWN", "descendant_pids": "UNKNOWN",
                "descendants_source": "UNKNOWN",
                "gpu_release": "NOT_APPLICABLE" if synthetic else "UNCONFIRMED",
                "process_evidence_protocol": PROCESS_EVIDENCE_PROTOCOL,
                "exit_observed": "UNCONFIRMED", "os_identity_verified": "UNCONFIRMED",
                "process_release": "UNCONFIRMED", "stop_status": "UNCONFIRMED"}
        evidence["process_creation_state"] = getattr(self.supervisor, "_managed_creation_state", "UNKNOWN")
        evidence["os_identity_persisted"] = getattr(self, "os_identity_persisted", False)
        evidence["process_exit"] = "UNCONFIRMED"
        evidence["service_identity_status"] = "CONFIRMED" if service_identity else "UNCONFIRMED"
        current_process = getattr(self.supervisor, "_process", None)
        identity_verified = False
        if (process is not None and process is current_process and process is self.child_process
                and isinstance(self.child_identity, (tuple, list)) and len(self.child_identity) == 3
                and process.pid == self.child_identity[0] and isinstance(child_sid, str)
                and bool(child_sid) and getattr(self, "os_identity_persisted", False)):
            try:
                if (int(process._handle) != self.owned_handle
                        or not _owned_handle_matches(process, tuple(self.child_identity))):
                    raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_IDENTITY_MISMATCH")
                identity_verified = True
            except (AttributeError, OSError, RuntimeError, ValueError) as exc:
                evidence["process_observation_error"] = str(exc)
        if identity_verified:
            evidence["os_identity_verified"] = "CONFIRMED"
        service_code_known = type(service_code) is int
        if (exit_code is not None and process is not None and callable(getattr(process, "poll", None))
                and process.poll() == exit_code
                and service_exit == "EXITED" and service_code_known):
            evidence["exit_observed"] = "CONFIRMED"
            if identity_verified:
                evidence["process_exit"] = "CONFIRMED"
        if synthetic and process is not None and callable(getattr(process, "poll", None)) and process.poll() is not None:
            try:
                descendants_after = _windows_process_descendants(process.pid)
                before = getattr(self, "descendants_before_stop", None)
                evidence["descendant_pids"] = descendants_after
                evidence["descendants_source"] = "WINDOWS_TOOLHELP_SNAPSHOT"
                if before == [] and descendants_after == []:
                    evidence["descendants"] = "VERIFIED_NONE"
                elif descendants_after:
                    evidence["descendants"] = "RETAINED"
            except (OSError, RuntimeError, ValueError) as exc:
                evidence["descendants_error"] = type(exc).__name__
        if observation_error is not None:
            evidence["launcher_observation_error"] = observation_error
        return evidence

    def _service_exit(self) -> tuple[str, int | str]:
        process = getattr(self, "service_process", None)
        if process is None:
            return "UNKNOWN", "UNKNOWN"
        import pywintypes
        import win32event
        import win32process

        try:
            status = win32event.WaitForSingleObject(process, 0)
            if status == win32event.WAIT_TIMEOUT:
                return "RUNNING", "UNKNOWN"
            if status == win32event.WAIT_OBJECT_0:
                return "EXITED", win32process.GetExitCodeProcess(process)
        except (OSError, pywintypes.error):
            pass
        return "UNKNOWN", "UNKNOWN"

    def _snapshot(self) -> dict:
        return {"instance_id": self.identity.instance_id, "generation": self.identity.generation,
                "supervisor_pid": self.identity.pid, "model_instance_id": self.supervisor._instance_id,
                "child_identity": self.child_identity,
                "child_sid": getattr(self, "child_sid", None) or "NOT_RECORDED",
                "process_creation_state": getattr(self.supervisor, "_managed_creation_state", "UNKNOWN"),
                "os_identity_persisted": getattr(self, "os_identity_persisted", False),
                "phase": self.phase, "startup_stage": self.startup_stage if self.phase in {"STARTING", "WARMING"} else "UNKNOWN",
                "operation_id": self.stop_id,
                "stop_calls": self.stop_calls, "exit_code": self.exit_code, "error": self.error,
                "stop_result_persisted": getattr(self, "stop_result_persisted", False),
                "admission_state": self.admission_state,
                "last_health": dict(self.last_health) if self.last_health is not None else None,
                "lifecycle_action": dict(self.actions[self.last_action]) if self.last_action else None}

    def _reported_service_registration(self) -> tuple[str, dict | None]:
        model_instance = self.supervisor._instance_id
        if not _uuid(model_instance):
            return "NOT_REGISTERED", None
        path = self.supervisor.config.identity_directory / f"r12c21-embedding-service-{model_instance}.json"
        try:
            try:
                path.lstat()
            except FileNotFoundError:
                return "NOT_REGISTERED", None
            if path.is_symlink():
                return "INVALID", None
            _require_private_file(path)
            with path.open("rb") as source:
                data = source.read(8193)
            if len(data) > 8192:
                return "INVALID", None
            if not data.endswith(b"\n"):
                return "INCOMPLETE", None
            record = json.loads(data)
            if (not isinstance(record, dict) or set(record) != {
                    "model_instance_id", "supervisor_instance_id", "generation", "pid", "image", "created",
                    "launcher_pid", "registered_utc"}
                    or record["model_instance_id"] != model_instance
                    or record["supervisor_instance_id"] != self.identity.instance_id
                    or record["generation"] != self.identity.generation
                    or type(record["pid"]) is not int or not 0 < record["pid"] <= 0xFFFFFFFF
                    or type(record["launcher_pid"]) is not int or record["launcher_pid"] != record["pid"]
                    or not isinstance(record["image"], str) or not os.path.isabs(record["image"])
                    or not isinstance(record["created"], str) or not record["created"]
                    or not isinstance(record["registered_utc"], str)
                    or datetime.fromisoformat(record["registered_utc"]).utcoffset() is None):
                return "INVALID", None
            try:
                actual = windows_process_identity(record["pid"])
            except (OSError, RuntimeError):
                return "UNVERIFIED", record
            if actual != (record["image"], record["created"]):
                return "IDENTITY_MISMATCH", record
            return "LIVE_UNVERIFIED_LINEAGE", record
        except (OSError, ValueError, TypeError):
            return "INVALID", None

    def _clear_failed_start_service_registration(self, child: tuple[int, str, str]) -> str:
        registration, reported = self._reported_service_registration()
        service_identity = self.service_identity
        service_process = self.service_process
        if service_identity is None and service_process is None:
            if registration != "NOT_REGISTERED" or reported is not None:
                raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_PRESENT")
            return "NOT_REGISTERED"
        if service_identity != child or service_process is None:
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_IDENTITY_UNCONFIRMED")
        service_state, service_exit_code = self._service_exit()
        if service_state != "EXITED" or type(service_exit_code) is not int:
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_EXIT_UNCONFIRMED")
        if registration == "NOT_REGISTERED" and reported is None:
            return "NOT_REGISTERED"
        if registration != "UNVERIFIED" or not isinstance(reported, dict):
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_UNCONFIRMED")
        expected = {
            "model_instance_id": self.supervisor._instance_id,
            "supervisor_instance_id": self.identity.instance_id,
            "generation": self.identity.generation,
            "pid": child[0],
            "image": child[1],
            "created": child[2],
            "launcher_pid": child[0],
        }
        if any(reported.get(key) != value for key, value in expected.items()):
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_IDENTITY_MISMATCH")
        path = (self.supervisor.config.identity_directory /
                f"r12c21-embedding-service-{self.supervisor._instance_id}.json")
        if path.is_symlink():
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_INVALID")
        _require_private_file(path)
        with path.open("rb") as source:
            data = source.read(8193)
        if len(data) > 8192 or not data.endswith(b"\n"):
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_INVALID")
        try:
            current = json.loads(data)
        except (UnicodeDecodeError, ValueError) as exc:
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_INVALID") from exc
        if current != reported:
            raise RuntimeError("FAILED_START_CLOSE_SERVICE_REGISTRATION_CHANGED")
        path.unlink()
        return "CLEARED"

    def _register_service(self, record: object, client_pid: int | None) -> dict:
        import win32api
        import win32con
        import win32event

        if type(self.supervisor) is not EmbeddingServiceSupervisor or not isinstance(record, dict):
            return {"ok": False, "error": "SERVICE_REGISTRATION_INVALID"}
        if self.stop_requested.is_set():
            return {"ok": False, "error": "SUPERVISOR_STOP_REQUESTED"}
        if self.child_identity is None or self.child_process is None:
            return {"ok": False, "error": "REGISTRATION_PENDING"}
        if not getattr(self, "os_identity_persisted", False):
            return {"ok": False, "error": "OS_IDENTITY_UNCONFIRMED"}
        status, reported = self._reported_service_registration()
        if (status != "LIVE_UNVERIFIED_LINEAGE" or reported != record
                or type(client_pid) is not int or client_pid != record.get("pid")):
            return {"ok": False, "error": "SERVICE_IDENTITY_UNCONFIRMED"}
        identity = (client_pid, record["image"], record["created"])
        if identity != self.child_identity:
            return {"ok": False, "error": "SERVICE_IDENTITY_CONFLICT"}
        if self.service_identity is not None:
            return ({"ok": True} if self.service_identity == identity
                    else {"ok": False, "error": "SERVICE_IDENTITY_CONFLICT"})
        launcher = self.child_process
        if (launcher is not self.supervisor._process or launcher.pid != self.child_identity[0]
                or launcher.poll() is not None or windows_process_identity(launcher.pid) != self.child_identity[1:]):
            return {"ok": False, "error": "LAUNCHER_IDENTITY_UNCONFIRMED"}
        try:
            if int(launcher._handle) != self.owned_handle or _popen_identity(launcher) != self.child_identity:
                return {"ok": False, "error": "LAUNCHER_IDENTITY_UNCONFIRMED"}
        except (AttributeError, OSError, RuntimeError, ValueError):
            return {"ok": False, "error": "LAUNCHER_IDENTITY_UNCONFIRMED"}
        # A Windows parent PID alone does not prove that a launcher created a process.
        if client_pid != launcher.pid or record.get("launcher_pid") != launcher.pid:
            return {"ok": False, "error": "SERVICE_LINEAGE_UNCONFIRMED"}
        process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.SYNCHRONIZE,
                                      False, client_pid)
        try:
            if (win32event.WaitForSingleObject(process, 0) != win32event.WAIT_TIMEOUT
                    or windows_process_identity(client_pid) != identity[1:]
                    or launcher.poll() is not None
                    or windows_process_identity(launcher.pid) != self.child_identity[1:]
                    or win32event.WaitForSingleObject(process, 0) != win32event.WAIT_TIMEOUT):
                return {"ok": False, "error": "SERVICE_LINEAGE_UNCONFIRMED"}
            self._append("service_identity_confirmed", model_instance_id=self.supervisor._instance_id,
                         child_identity=self.child_identity, service_identity=identity,
                         lineage="SAME_PROCESS_AS_LAUNCHER", registered_utc=record["registered_utc"])
            self.service_identity = identity
            self.service_process = process
            self.supervisor._managed_creation_state = "SERVICE_IDENTITY_CONFIRMED"
            process = None
            return {"ok": True}
        finally:
            if process is not None:
                process.Close()

    def _reconcile_stop(self) -> dict:
        """Observe stop evidence without changing lifecycle state.

        The recorded child and exit code describe the launcher. A registered
        service has a separately held process handle.
        """
        child = self.child_identity
        child_sid = getattr(self, "child_sid", None)
        result = {"instance_id": self.identity.instance_id, "generation": self.identity.generation,
                  "operation_id": self.stop_id if self.stop_id is not None else "NOT_RECORDED",
                  "supervisor_identity": asdict(self.identity), "child_identity": child or "NOT_RECORDED",
                  "child_sid": child_sid or "NOT_RECORDED",
                  "child_identity_role": "LAUNCHER", "service_identity": "NOT_RECORDED",
                  "identity_status": "UNKNOWN", "launcher_exit": "UNKNOWN", "service_exit": "UNKNOWN",
                  "exit_code": "UNKNOWN", "exit_code_scope": "LAUNCHER", "stop_calls": self.stop_calls,
                  "descendants": "UNKNOWN", "descendant_pids": "UNKNOWN", "descendants_source": "UNKNOWN",
                  "gpu_release": "NOT_APPLICABLE"
                  if type(self.supervisor) is SyntheticServiceSupervisor else "UNCONFIRMED",
                  "process_evidence_protocol": PROCESS_EVIDENCE_PROTOCOL,
                  "exit_observed": "UNCONFIRMED", "os_identity_verified": "UNCONFIRMED",
                  "process_release": "UNCONFIRMED", "stop_status": "UNCONFIRMED",
                  "evidence_status": "INSUFFICIENT_EVIDENCE", "missing_evidence": []}
        result["process_creation_state"] = getattr(self.supervisor, "_managed_creation_state", "UNKNOWN")
        result["os_identity_persisted"] = getattr(self, "os_identity_persisted", False)
        result["process_exit"] = "UNCONFIRMED"
        result["service_identity_status"] = "CONFIRMED" if getattr(self, "service_identity", None) else "UNCONFIRMED"
        missing = result["missing_evidence"]
        if type(self.supervisor) is EmbeddingServiceSupervisor:
            registration, reported = self._reported_service_registration()
            result["service_registration_status"] = registration
            if reported is not None:
                result["reported_service_identity"] = reported
            service_identity = getattr(self, "service_identity", None)
            if service_identity is not None:
                result["service_identity"] = service_identity
                result["service_exit"], result["service_exit_code"] = self._service_exit()
            else:
                missing.append("verified_service_lineage_and_exit")
            if registration == "IDENTITY_MISMATCH" and service_identity is None:
                result["evidence_status"] = "IDENTITY_MISMATCH"
                missing.extend(["launcher_exit", "service_exit", "exit_code"])
                return result
        if not _uuid(self.stop_id):
            missing.append("stop_operation_id")
        if (not isinstance(child, (tuple, list)) or len(child) != 3
                or type(child[0]) is not int or not 0 < child[0] <= 0xFFFFFFFF
                or not isinstance(child[1], str) or not child[1]
                or not isinstance(child[2], str) or not child[2]):
            missing.extend(["child_identity", "launcher_exit", "service_exit", "exit_code"])
            return result

        process = self.child_process
        synthetic_child = (getattr(self.supervisor, "_synthetic_child", None)
                           if type(self.supervisor) is SyntheticServiceSupervisor else None)
        current_process = self.supervisor._process
        if process is not None and current_process is not None and current_process is not process:
            result["identity_status"] = "MISMATCH"
            result["evidence_status"] = "IDENTITY_MISMATCH"
            missing.extend(["launcher_exit", "service_exit", "exit_code"])
            return result
        if process is not None and process.pid != child[0]:
            result["identity_status"] = "MISMATCH"
            result["evidence_status"] = "IDENTITY_MISMATCH"
            missing.extend(["launcher_exit", "service_exit", "exit_code"])
            return result

        if (type(self.supervisor) in {EmbeddingServiceSupervisor, SyntheticServiceSupervisor}
                and getattr(self, "os_identity_persisted", False)):
            try:
                if (process is None or int(process._handle) != self.owned_handle
                        or not _owned_handle_matches(process, tuple(child))
                        or not isinstance(child_sid, str) or not child_sid):
                    raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_IDENTITY_MISMATCH")
                result["identity_status"] = "CONFIRMED"
                result["os_identity_verified"] = "CONFIRMED"
            except (AttributeError, OSError, RuntimeError, ValueError):
                result["identity_status"] = "MISMATCH"
                result["evidence_status"] = "IDENTITY_MISMATCH"
                missing.append("owned_process_handle_identity")
                return result

        try:
            identity = windows_process_identity(child[0])
        except (OSError, RuntimeError):
            identity = None
        if identity is not None:
            if identity != tuple(child[1:]):
                result["identity_status"] = "MISMATCH"
                result["evidence_status"] = "IDENTITY_MISMATCH"
                missing.extend(["launcher_exit", "service_exit", "exit_code"])
                return result
            if result["identity_status"] != "CONFIRMED":
                result["identity_status"] = "MATCH"

        if process is not None:
            try:
                code = process.poll()
            except (OSError, ValueError):
                missing.append("launcher_handle_status")
            else:
                result["launcher_exit"] = "RUNNING" if code is None else "EXITED"
                if code is not None:
                    result["exit_code"] = code
                    if result["os_identity_verified"] == "CONFIRMED":
                        result["process_exit"] = "CONFIRMED"
                if synthetic_child is process:
                    result["service_identity"] = child
                    result["service_exit"] = result["launcher_exit"]
                    result["service_exit_code"] = code if code is not None else "UNKNOWN"
        elif self.phase == "PROCESS_EXITED" and type(self.exit_code) is int:
            result["launcher_exit"] = "EXITED"
            result["exit_code"] = self.exit_code
        else:
            try:
                running = _process_exists(child[0])
            except OSError:
                missing.append("launcher_process_status")
            else:
                if not running:
                    result["launcher_exit"] = "NOT_RUNNING_OBSERVED"
                elif result["identity_status"] == "MATCH":
                    result["launcher_exit"] = "RUNNING"

        if result["identity_status"] == "UNKNOWN" and result["launcher_exit"] == "RUNNING":
            missing.append("live_child_identity_verification")
        if result["launcher_exit"] == "UNKNOWN":
            missing.append("launcher_exit")
        if result["service_exit"] == "UNKNOWN":
            missing.append("service_identity_and_exit")
        elif result["service_exit"] == "RUNNING":
            missing.append("service_exit")
        elif (type(self.supervisor) is EmbeddingServiceSupervisor
              and result.get("service_exit_code", "UNKNOWN") == "UNKNOWN"):
            missing.append("service_exit_code")
        if result["exit_code"] == "UNKNOWN":
            missing.append("exit_code")
        result["child_sid"] = child_sid or "NOT_RECORDED"
        if (result["launcher_exit"] == result["service_exit"] == "EXITED"
                and type(result["exit_code"]) is int and type(result.get("service_exit_code")) is int):
            result["exit_observed"] = "CONFIRMED"
        if result["os_identity_verified"] != "CONFIRMED":
            missing.append("os_process_identity")
        if (type(self.supervisor) is SyntheticServiceSupervisor and process is not None
                and callable(getattr(process, "poll", None)) and process.poll() is not None):
            try:
                descendants_after = _windows_process_descendants(process.pid)
                result["descendant_pids"] = descendants_after
                result["descendants_source"] = "WINDOWS_TOOLHELP_SNAPSHOT"
                if getattr(self, "descendants_before_stop", None) == [] and descendants_after == []:
                    result["descendants"] = "VERIFIED_NONE"
                elif descendants_after:
                    result["descendants"] = "RETAINED"
            except (OSError, RuntimeError, ValueError) as exc:
                result["descendants_error"] = type(exc).__name__
        if result["descendants"] != "VERIFIED_NONE":
            missing.append("descendant_exit_evidence")
        if (result["exit_observed"] == "CONFIRMED" and result["process_exit"] == "CONFIRMED"
                and self.exit_code == 0 and self.stop_calls == 1
                and self.admission_state in {"PAUSED", "DRAINED"}):
            result["stop_status"] = "SUCCEEDED"
            if result["descendants"] == "VERIFIED_NONE":
                result["process_release"] = "VERIFIED"
        if result["launcher_exit"] == "RUNNING" and result["identity_status"] == "MATCH":
            result["evidence_status"] = "RUNNING"
        elif result["launcher_exit"] == "NOT_RUNNING_OBSERVED":
            result["evidence_status"] = "EXIT_CODE_UNKNOWN"
        elif result["exit_observed"] == "CONFIRMED":
            result["evidence_status"] = "EXIT_OBSERVED"
        return result

    def _monitor_startup_progress(self) -> None:
        while not self.done.is_set():
            with self.lock:
                if self.phase not in {"STARTING", "WARMING"}:
                    return
            progress = self.supervisor._progress_record()
            with self.lock:
                self.startup_stage = progress.get("event", "UNKNOWN") if progress else "UNKNOWN"
            self.done.wait(0.25)

    def _capture_child(self) -> None:
        with self.lock:
            process = self.supervisor._process
            if process is not None and self.child_identity is None:
                if type(self.supervisor) in {EmbeddingServiceSupervisor, SyntheticServiceSupervisor}:
                    self.child_process = process
                    identity = _popen_identity(process)
                    expected = (self.supervisor._managed_expected_executable
                                if type(self.supervisor) is EmbeddingServiceSupervisor
                                else str(Path(sys.base_prefix) / "python.exe"))
                    if expected is None or identity[1] != os.path.normcase(os.path.abspath(expected)):
                        raise RuntimeError("SUPERVISOR_PROCESS_IMAGE_MISMATCH")
                    child_sid = _popen_token_sid(process)
                    self.child_identity = identity
                    self.child_sid = child_sid
                    self.owned_handle = int(process._handle)
                    config_sha256 = hashlib.sha256(
                        self.supervisor.config.model_dump_json().encode("utf-8")
                    ).hexdigest()
                    self._append("child_owned", child_identity=identity,
                                 child_sid=child_sid,
                                 model_instance_id=self.supervisor._instance_id,
                                 config_sha256=config_sha256, recorded_utc=datetime.now(UTC).isoformat(),
                                 identity_source="POPEN_HANDLE_AND_TOKEN")
                    self.os_identity_persisted = True
                    self.supervisor._managed_creation_state = "PROCESS_IDENTITY_RECORDED"
                else:
                    image, created = windows_process_identity(process.pid)
                    self.child_identity = (process.pid, image, created)
                    self.child_process = process
                    self._append("child_owned", child_identity=self.child_identity,
                                 model_instance_id=self.supervisor._instance_id)

    def _request_stop(self, operation_id: str, source: str) -> None:
        if self.stop_id is None:
            self._append("stop_requested", operation_id=operation_id, source=source)
            self.stop_id = operation_id
            self.supervisor.cancel_start.set()
            self.stop_requested.set()
            self.work_available.set()
            if self.pending_action is not None and not self.action_executing:
                action = self.actions[self.pending_action]
                self._append("lifecycle_finished", operation_id=self.pending_action,
                             operation=action["operation"], status="FAILED",
                             error="SUPERVISOR_STOP_REQUESTED", admission_state=self.admission_state)
                action.update({"status": "FAILED", "error": "SUPERVISOR_STOP_REQUESTED"})
                self.pending_action = None
        elif self.stop_id != operation_id:
            self._append("stop_joined", operation_id=operation_id,
                         stop_operation_id=self.stop_id, source=source)

    def _worker(self) -> None:
        try:
            try:
                self.supervisor.start()
                with self.lock:
                    self._capture_child()
                    self.phase = "WARMING"
                self.supervisor.verify_loaded()
                with self.lock:
                    if not self.stop_requested.is_set():
                        self.phase = "READY"
                        self._append("ready")
            except (OSError, RuntimeError, ValueError) as exc:
                with self.lock:
                    self._capture_child()
                    self.phase = "FAILED"
                    self.error = type(exc).__name__
                    self._append(
                        "startup_failed",
                        error=self.error,
                        operation_id=self.identity.generation,
                        startup_stage=self.startup_stage,
                        process_creation_state=getattr(
                            self.supervisor, "_managed_creation_state", "UNKNOWN"
                        ),
                        **_exception_diagnostics(exc),
                    )
                    if self.cleanup_id is not None and self.child_identity is not None:
                        self._request_stop(self.cleanup_id, "startup_cleanup")
            while not self.stop_requested.is_set():
                self.work_available.wait()
                self.work_available.clear()
                if self.stop_requested.is_set():
                    break
                with self.lock:
                    action_id = self.pending_action
                    self.action_executing = action_id is not None
                if action_id is not None:
                    self._run_action(action_id)
            with self.lock:
                if self.admission_state == "RUNNING":
                    from apps.local_model_worker.r12c_embedding_supervisor import request_maintenance
                    request_maintenance(self.supervisor.config.identity_directory,
                                        generation=self.identity.generation)
                    self.admission_state = "PAUSED"
                process = self.supervisor._process
                if process is None or self.child_identity is None:
                    raise RuntimeError("SUPERVISOR_CHILD_OWNERSHIP_UNCONFIRMED")
                if process.pid != self.child_identity[0] or process.poll() is not None:
                    raise RuntimeError("SUPERVISOR_CHILD_NOT_RUNNING")
                if type(self.supervisor) in {EmbeddingServiceSupervisor, SyntheticServiceSupervisor}:
                    handle = getattr(process, "_handle", None)
                    if (process is not self.child_process or handle is None or int(handle) != self.owned_handle
                            or _popen_identity(process) != self.child_identity):
                        raise RuntimeError("SUPERVISOR_PROCESS_HANDLE_IDENTITY_MISMATCH")
                    if _popen_token_sid(process) != self.child_sid:
                        raise RuntimeError("SUPERVISOR_PROCESS_TOKEN_IDENTITY_MISMATCH")
                if windows_process_identity(process.pid) != self.child_identity[1:]:
                    raise RuntimeError("SUPERVISOR_CHILD_IDENTITY_MISMATCH")
                if type(self.supervisor) is SyntheticServiceSupervisor:
                    self.descendants_before_stop = _windows_process_descendants(process.pid)
                    if self.descendants_before_stop:
                        raise RuntimeError("SUPERVISOR_SYNTHETIC_DESCENDANTS_PRESENT")
                self._append("stop_executing", operation_id=self.stop_id, child_identity=self.child_identity)
                self.stop_calls += 1
                self.phase = "STOPPING"
            self.supervisor.stop()
            with self.lock:
                self.exit_code = process.poll()
                if self.exit_code is None:
                    raise RuntimeError("SUPERVISOR_CHILD_EXIT_UNCONFIRMED")
                self.phase = "PROCESS_EXITED"
                result = self._reconcile_stop()
                self._append("process_exited", **result)
                stop_status = result["stop_status"]
                self._append("stop_result_persisted", operation_id=self.stop_id, stop_status=stop_status,
                             admission_state=self.admission_state, reconciliation=result)
                self.stop_result_persisted = True
                if stop_status != "SUCCEEDED":
                    self.phase = "NEEDS_OPERATOR"
                    self.error = "STOP_RESULT_UNCONFIRMED"
        except (OSError, RuntimeError, ValueError) as exc:
            with self.lock:
                self.error = type(exc).__name__ + ":" + str(exc)
                self.phase = "NEEDS_OPERATOR"
                self._append("stop_unconfirmed", operation_id=self.stop_id, error=self.error,
                             stop_calls=self.stop_calls, **self._stop_evidence())
        finally:
            self.done.set()

    def _validate_action_child(self) -> None:
        from apps.local_model_worker.r12c_embedding_supervisor import _windows_loopback_listeners

        process = self.supervisor._process
        if (process is None or self.child_identity is None or process.pid != self.child_identity[0]
                or process.poll() is not None
                or windows_process_identity(process.pid) != self.child_identity[1:]
                or _windows_loopback_listeners(self.supervisor.config.port) != {("127.0.0.1", process.pid)}):
            raise RuntimeError("SUPERVISOR_CHILD_IDENTITY_MISMATCH")

    def _action_health(self) -> dict:
        self._validate_action_child()
        health = self.supervisor._health()
        self._validate_action_child()
        with self.lock:
            self.last_health = {"time_unix": time.time(), **health}
        return health

    def _run_action(self, operation_id: str) -> None:
        from apps.local_model_worker.r12c_embedding_supervisor import (
            _verify_maintenance_owner, request_maintenance, resume_maintenance,
        )

        action = self.actions[operation_id]
        operation = action["operation"]
        resumed = False
        try:
            self._validate_action_child()
            directory = self.supervisor.config.identity_directory
            if operation == "HEALTH":
                if self._action_health()["http"] != "PASS":
                    raise RuntimeError("SUPERVISOR_HEALTH_UNCONFIRMED")
            elif operation == "PAUSE_ADMISSION":
                with self.lock:
                    if self.stop_requested.is_set() or self.admission_state != "RUNNING":
                        raise RuntimeError("SUPERVISOR_PAUSE_NOT_ALLOWED")
                    request_maintenance(directory, generation=self.identity.generation)
                    self.admission_state = "PAUSED"
                health = self._action_health()
                if health["http"] != "PASS" or health["maintenance"] is not True:
                    raise RuntimeError("SUPERVISOR_PAUSE_UNCONFIRMED")
            elif operation == "DRAIN":
                if self.admission_state not in {"PAUSED", "DRAINED"}:
                    raise RuntimeError("SUPERVISOR_DRAIN_NOT_ALLOWED")
                _verify_maintenance_owner(directory, self.identity.generation)
                deadline = time.monotonic() + self.supervisor.config.drain_timeout_seconds
                while True:
                    if self.stop_requested.is_set():
                        raise RuntimeError("SUPERVISOR_STOP_REQUESTED")
                    health = self._action_health()
                    if (health["http"] != "PASS" or health["maintenance"] is not True
                            or type(health["active_requests"]) is not int):
                        raise RuntimeError("SUPERVISOR_DRAIN_STATUS_UNCONFIRMED")
                    if health["active_requests"] == 0:
                        self.admission_state = "DRAINED"
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("SUPERVISOR_DRAIN_TIMEOUT")
                    self.stop_requested.wait(min(self.supervisor.config.poll_interval_seconds,
                                                 max(0, deadline - time.monotonic())))
            elif operation == "RESUME_ADMISSION":
                if self.admission_state not in {"PAUSED", "DRAINED"}:
                    raise RuntimeError("SUPERVISOR_RESUME_NOT_ALLOWED")
                health = self._action_health()
                if (health["http"] != "PASS" or health["model"] != "PASS"
                        or health["maintenance"] is not True or health["warmup_pending"] is not False):
                    raise RuntimeError("SUPERVISOR_RESUME_NOT_READY")
                @contextmanager
                def commit_resume():
                    nonlocal resumed
                    with self.lock:
                        if self.stop_requested.is_set():
                            raise RuntimeError("SUPERVISOR_STOP_REQUESTED")
                        yield
                        self.admission_state = "RUNNING"
                        resumed = True

                resume_maintenance(directory, generation=self.identity.generation, commit_guard=commit_resume)
                health = self._action_health()
                if health["http"] != "PASS" or health["model"] != "PASS" or health["maintenance"] is not False:
                    raise RuntimeError("SUPERVISOR_RESUME_UNCONFIRMED")
            else:
                raise ValueError("SUPERVISOR_ACTION_INVALID")
            with self.lock:
                if self.stop_requested.is_set():
                    raise RuntimeError("SUPERVISOR_STOP_REQUESTED")
                self._append("lifecycle_finished", operation_id=operation_id, operation=operation,
                             status="SUCCEEDED", admission_state=self.admission_state)
                action["status"] = "SUCCEEDED"
        except (OSError, RuntimeError, ValueError) as exc:
            with self.lock:
                error = str(exc)
                if resumed and self.admission_state == "RUNNING":
                    try:
                        request_maintenance(directory, generation=self.identity.generation)
                        self.admission_state = "PAUSED"
                    except (OSError, RuntimeError, ValueError) as rollback_exc:
                        error += ";SUPERVISOR_RESUME_REBLOCK_UNCONFIRMED:" + str(rollback_exc)
                self._append("lifecycle_finished", operation_id=operation_id, operation=operation,
                             status="FAILED", error=error, admission_state=self.admission_state)
                action.update({"status": "FAILED", "error": error})
                if not self.stop_requested.is_set():
                    self.phase = "NEEDS_OPERATOR"
        finally:
            with self.lock:
                self.pending_action = None
                self.action_executing = False

    def _request(self, request: object, client_pid: int | None = None) -> dict:
        if not isinstance(request, dict):
            return {"ok": False, "error": "INVALID_REQUEST"}
        operation = request.get("operation")
        expected = {"operation", "instance_id", "generation"}
        if operation == "REGISTER_SERVICE":
            expected.add("registration")
        actions = {"PAUSE_ADMISSION", "DRAIN", "RESUME_ADMISSION", "HEALTH"}
        if operation in {"REQUEST_STOP", "CLOSE_FAILED_START", *actions} or (operation == "OWNERSHIP" and "operation_id" in request):
            expected.add("operation_id")
        if (set(request) != expected or request.get("instance_id") != self.identity.instance_id
                or request.get("generation") != self.identity.generation):
            return {"ok": False, "error": "INSTANCE_MISMATCH"}
        with self.lock:
            if operation == "REGISTER_SERVICE":
                return self._register_service(request.get("registration"), client_pid)
            if operation in actions:
                if type(self.supervisor) is not EmbeddingServiceSupervisor:
                    return {"ok": False, "error": "LIFECYCLE_ACTION_UNSUPPORTED"}
                operation_id = request.get("operation_id")
                if not _uuid(operation_id):
                    return {"ok": False, "error": "INVALID_OPERATION_ID"}
                previous = self.actions.get(operation_id)
                if previous is not None:
                    if previous["operation"] != operation:
                        return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                    snapshot = self._snapshot()
                    snapshot["lifecycle_action"] = dict(previous)
                    return {"ok": True, "supervisor": snapshot}
                if operation_id in {self.stop_id, self.cleanup_id}:
                    return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                if self.phase != "READY" or self.stop_requested.is_set() or self.pending_action is not None:
                    return {"ok": False, "error": "LIFECYCLE_ACTION_NOT_ALLOWED"}
                self._append("lifecycle_requested", operation_id=operation_id, operation=operation)
                self.actions[operation_id] = {"operation_id": operation_id, "operation": operation,
                                              "status": "RUNNING"}
                self.pending_action = self.last_action = operation_id
                self.work_available.set()
                return {"ok": True, "supervisor": self._snapshot()}
            if operation == "REQUEST_STOP":
                operation_id = request.get("operation_id")
                if not _uuid(operation_id):
                    return {"ok": False, "error": "INVALID_OPERATION_ID"}
                if operation_id in self.actions or operation_id == self.cleanup_id:
                    return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                self._request_stop(operation_id, "manager")
                return {"ok": True, "supervisor": self._snapshot()}
            if operation == "CLOSE_FAILED_START":
                operation_id = request.get("operation_id")
                if not _uuid(operation_id):
                    return {"ok": False, "error": "INVALID_OPERATION_ID"}
                if self.close_failed_start_result is not None:
                    if self.close_failed_start_result.get("operation_id") != operation_id:
                        return {"ok": False, "error": "FAILED_START_ALREADY_CLOSED"}
                    return {"ok": True, "failed_start_close": dict(self.close_failed_start_result)}
                if self.phase != "NEEDS_OPERATOR":
                    return {"ok": False, "error": "FAILED_START_CLOSE_REQUIRES_NEEDS_OPERATOR"}
                if (self.stop_calls != 0 or self.stop_id is None or self.stop_id != self.cleanup_id
                        or not self.stop_requested.is_set() or not self.done.is_set()
                        or self.pending_action is not None or self.action_executing
                        or any(item.get("status") == "RUNNING" for item in self.actions.values())):
                    return {"ok": False, "error": "FAILED_START_CLOSE_LIFECYCLE_BUSY"}
                if (type(self.supervisor) is not EmbeddingServiceSupervisor
                        or self.admission_state not in {"PAUSED", "DRAINED"}):
                    return {"ok": False, "error": "FAILED_START_CLOSE_ADMISSION_NOT_PAUSED"}
                process = self.child_process
                child = self.child_identity
                if (process is None or child is None or process is not self.supervisor._process
                        or process.pid != child[0] or not getattr(self, "os_identity_persisted", False)
                        or not isinstance(getattr(self, "child_sid", None), str)
                        or not self.child_sid or not _owned_handle_matches(process, tuple(child))):
                    return {"ok": False, "error": "FAILED_START_CLOSE_CHILD_IDENTITY_UNCONFIRMED"}
                exit_code = process.poll()
                if type(exit_code) is not int:
                    return {"ok": False, "error": "FAILED_START_CLOSE_CHILD_STILL_RUNNING"}
                try:
                    current_child_identity = windows_process_identity(child[0])
                except (OSError, RuntimeError):
                    current_child_identity = None
                if current_child_identity == tuple(child[1:]):
                    return {"ok": False, "error": "FAILED_START_CLOSE_CHILD_STILL_RUNNING"}
                if _windows_process_descendants(self.identity.pid):
                    return {"ok": False, "error": "FAILED_START_CLOSE_DESCENDANTS_PRESENT"}
                from apps.local_model_worker.r12c_embedding_supervisor import _windows_loopback_listeners
                if _windows_loopback_listeners(self.supervisor.config.port):
                    return {"ok": False, "error": "FAILED_START_CLOSE_PORT_STILL_LISTENING"}
                worker_id = getattr(self.supervisor.config, "worker_id", None)
                claim_admission_file = getattr(self.supervisor.config, "claim_admission_file", None)
                if not worker_id or claim_admission_file is None:
                    return {"ok": False, "error": "FAILED_START_CLOSE_CLAIM_ADMISSION_CONFIG_UNCONFIRMED"}
                try:
                    from apps.local_model_worker.r12c_claim_admission import ClaimAdmissionFile
                    ClaimAdmissionFile(claim_admission_file, worker_id).require_closed_and_idle()
                except (OSError, RuntimeError, ValueError) as exc:
                    return {"ok": False,
                            "error": f"FAILED_START_CLOSE_CLAIM_ADMISSION_UNCONFIRMED:{exc}"}
                try:
                    registration_cleared = self._clear_failed_start_service_registration(tuple(child))
                except (OSError, RuntimeError, ValueError) as exc:
                    return {"ok": False, "error": str(exc)}
                try:
                    self.supervisor._clear_failed_start_ownership(
                        self.identity.generation, tuple(child))
                except (OSError, RuntimeError, ValueError) as exc:
                    return {"ok": False, "error": f"FAILED_START_CLOSE_OWNERSHIP_CLEAR_FAILED:{type(exc).__name__}"}
                result = {"operation_id": operation_id, "instance_id": self.identity.instance_id,
                          "generation": self.identity.generation, "supervisor_identity": asdict(self.identity),
                          "child_identity": list(child), "child_sid": self.child_sid,
                          "child_exit_observed": "CONFIRMED", "child_exit_code": exit_code,
                          "admission_state": self.admission_state, "stop_status": "NOT_EXECUTED",
                          "stop_calls": 0, "gpu_release": "UNCONFIRMED",
                          "service_registration": registration_cleared,
                          "ownership_marker": "CLEARED"}
                self._append("failed_start_closed", **result)
                self.phase = "FAILED_START_CLOSED"
                self.close_failed_start_result = result
                self.exit_reported.set()
                return {"ok": True, "failed_start_close": dict(result)}
            if operation == "OWNERSHIP" and "operation_id" in request:
                operation_id = request["operation_id"]
                if not _uuid(operation_id):
                    return {"ok": False, "error": "INVALID_OPERATION_ID"}
                if operation_id in self.actions or (operation_id == self.stop_id and operation_id != self.cleanup_id):
                    return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                if self.cleanup_id is not None and self.cleanup_id != operation_id:
                    return {"ok": False, "error": "CLEANUP_OPERATION_MISMATCH"}
                if self.cleanup_id is None:
                    self._append("cleanup_armed", operation_id=operation_id)
                    self.cleanup_id = operation_id
                if self.phase == "FAILED" and self.child_identity is not None:
                    self._request_stop(operation_id, "startup_cleanup")
                return {"ok": True, "supervisor": self._snapshot()}
            if operation == "RECONCILE_STOP":
                return {"ok": True, "reconciliation": self._reconcile_stop()}
            if operation in {"STATUS", "OWNERSHIP", "STOP_STATUS"}:
                return {"ok": True, "supervisor": self._snapshot()}
            return {"ok": False, "error": "UNKNOWN_OPERATION"}

    def _should_exit_after_response(self, operation: str, response: dict) -> bool:
        failed_start_close = response.get("failed_start_close")
        if (operation == "CLOSE_FAILED_START" and response.get("ok") is True
                and isinstance(failed_start_close, dict)
                and failed_start_close.get("stop_status") == "NOT_EXECUTED"
                and failed_start_close.get("gpu_release") == "UNCONFIRMED"):
            with self.lock:
                return (self.phase == "FAILED_START_CLOSED"
                        and self.close_failed_start_result == failed_start_close)
        reconciliation = response.get("reconciliation")
        if (operation != "RECONCILE_STOP" or response.get("ok") is not True
                or not isinstance(reconciliation, dict)
                or reconciliation.get("stop_status") != "SUCCEEDED"):
            return False
        with self.lock:
            return self.phase == "PROCESS_EXITED" and self.stop_result_persisted is True

    def serve(self, ready_event=None, stop_event=None) -> None:
        import pywintypes
        import win32api
        import win32con
        import win32file
        import win32pipe
        import win32security

        from apps.local_model_worker.gpu_manager import MAX_MESSAGE, _authorized_client, _pipe_security, _read_request

        pipe = win32pipe.CreateNamedPipe(
            self.identity.pipe_name, win32pipe.PIPE_ACCESS_DUPLEX | 0x00080000,
            win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_NOWAIT | 0x8,
            1, MAX_MESSAGE, MAX_MESSAGE, 2000, _pipe_security(self.identity.sid),
        )
        worker = threading.Thread(target=self._worker, daemon=False)
        progress_monitor = threading.Thread(target=self._monitor_startup_progress, daemon=True)
        try:
            worker.start()
            progress_monitor.start()
            if ready_event is not None:
                ready_event.set()
            while (stop_event is None or not stop_event.is_set()) and not self.exit_reported.is_set():
                connected = False
                try:
                    try:
                        win32pipe.ConnectNamedPipe(pipe, None)
                    except pywintypes.error as exc:
                        if exc.winerror == 536:
                            time.sleep(0.05)
                            continue
                        if exc.winerror == 232:
                            win32pipe.DisconnectNamedPipe(pipe)
                            continue
                        if exc.winerror != 535:
                            raise
                    connected = True
                    data = _read_request(pipe)
                    win32security.ImpersonateNamedPipeClient(pipe)
                    try:
                        token = win32security.OpenThreadToken(win32api.GetCurrentThread(), win32con.TOKEN_QUERY, True)
                        try:
                            token_matches = _token_identity(token) == (self.identity.sid, self.identity.elevated)
                        finally:
                            token.Close()
                    finally:
                        win32security.RevertToSelf()
                    if not token_matches or not _authorized_client(pipe, self.identity.sid, self.identity.elevated):
                        response = {"ok": False, "error": "FORBIDDEN"}
                    else:
                        request = json.loads(data)
                        client_pid = None
                        if isinstance(request, dict) and request.get("operation") == "REGISTER_SERVICE":
                            client_pid = _pipe_client_pid(pipe)
                        response = self._request(request, client_pid)
                    encoded = json.dumps(response).encode("utf-8")
                    if len(encoded) > MAX_MESSAGE:
                        raise ValueError("SUPERVISOR_RESPONSE_TOO_LARGE")
                    win32file.WriteFile(pipe, encoded)
                    if _read_request(pipe) != b"ACK":
                        raise ValueError("SUPERVISOR_RESPONSE_NOT_ACKNOWLEDGED")
                    if self._should_exit_after_response(json.loads(data).get("operation"), response):
                        self.exit_reported.set()
                except (OSError, ValueError, TimeoutError, pywintypes.error) as exc:
                    print(json.dumps({"event": "supervisor_control_error", "error": type(exc).__name__}), flush=True)
                finally:
                    if connected:
                        try:
                            win32pipe.DisconnectNamedPipe(pipe)
                        except pywintypes.error as exc:
                            if exc.winerror != 233:
                                raise
        finally:
            pipe.Close()
            if self.service_process is not None:
                self.service_process.Close()
