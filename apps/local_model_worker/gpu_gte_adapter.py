"""GTE lifecycle operations for a child owned by this manager process only."""

import os
import subprocess
import sys
import sysconfig
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from functools import wraps
from pathlib import Path
from typing import Concatenate, Protocol

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from apps.local_model_worker.private_file import open_private
from apps.local_model_worker.r12c_embedding_supervisor import (
    EmbeddingServiceSupervisor,
    EmbeddingSupervisorConfig,
    EmbeddingSupervisorError,
    request_maintenance,
    require_real_managed_admission,
    resume_maintenance,
    transfer_maintenance,
)

_ERROR_SEM_TIMEOUT = 121


class AdapterError(RuntimeError):
    pass


def _serialized[**P, R](method: Callable[Concatenate["GTEAdapter", P], R]) -> Callable[Concatenate["GTEAdapter", P], R]:
    @wraps(method)
    def run(self: "GTEAdapter", *args: P.args, **kwargs: P.kwargs) -> R:
        if not self._operation_lock.acquire(blocking=False):
            raise AdapterError("GTE_OPERATION_IN_PROGRESS")
        try:
            return method(self, *args, **kwargs)
        finally:
            self._operation_lock.release()
    return run


class ModelAdapter(Protocol):
    def start(self) -> None: ...
    def health(self) -> dict: ...
    def pause_admission(self) -> None: ...
    def drain(self) -> None: ...
    def release(self) -> dict: ...
    def resume(self) -> None: ...
    def status(self) -> dict: ...


def windows_process_identity(pid: int) -> tuple[str, str]:
    if os.name != "nt":
        raise AdapterError("GTE_WINDOWS_PROCESS_IDENTITY_REQUIRED")
    import ctypes
    from ctypes import wintypes

    import pywintypes
    import win32api
    import win32con
    import win32process

    try:
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            created = win32process.GetProcessTimes(handle)["CreationTime"].isoformat()
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            query = kernel.QueryFullProcessImageNameW
            query.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            query.restype = wintypes.BOOL
            size = wintypes.DWORD(32768)
            image = ctypes.create_unicode_buffer(size.value)
            if not query(int(handle), 0, image, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            return os.path.normcase(os.path.abspath(image.value)), created
        finally:
            handle.Close()
    except pywintypes.error as exc:
        raise AdapterError("GTE_PROCESS_IDENTITY_UNAVAILABLE") from exc


class GTEAdapter:
    """A supervisor-owned GTE, never an arbitrary or previously running PID.

    Its caller must persist operation state and outcomes.
    """

    def __init__(self, config: EmbeddingSupervisorConfig, gpu_status: Callable[[], dict],
                 minimum_free_mib: int, *, synthetic_config: Path | None = None,
                 synthetic_fail_start: bool = False, real_managed_config: Path | None = None,
                 machine_protected_config: bool = False, authorized_sid: str | None = None,
                 process_test_budget_provider: Callable[[str, str, str], dict] | None = None,
                 process_test_run_id: str | None = None) -> None:
        if not config.start_in_maintenance or config.max_restarts != 0 or config.probe_key_file is None:
            raise AdapterError("GTE_MAINTENANCE_START_REQUIRED")
        if minimum_free_mib <= 0:
            raise AdapterError("GTE_GPU_BUDGET_REQUIRED")
        self.config = config
        self.gpu_status = gpu_status
        self.minimum_free_mib = minimum_free_mib
        self.synthetic_config = synthetic_config
        self.synthetic_fail_start = synthetic_fail_start
        if synthetic_config is not None and real_managed_config is not None:
            raise AdapterError("GTE_MANAGED_MODE_CONFLICT")
        if machine_protected_config and (real_managed_config is None or not authorized_sid):
            raise AdapterError("GTE_MACHINE_PROTECTED_CONFIG_REQUIRES_AUTHORIZATION")
        if (process_test_budget_provider is None) != (process_test_run_id is None):
            raise AdapterError("GTE_PROCESS_TEST_BUDGET_SCOPE_REQUIRED")
        if process_test_budget_provider is not None and real_managed_config is None:
            raise AdapterError("GTE_PROCESS_TEST_BUDGET_REQUIRES_REAL_MANAGED_MODE")
        if process_test_budget_provider is not None:
            if not callable(process_test_budget_provider):
                raise AdapterError("GTE_PROCESS_TEST_BUDGET_PROVIDER_INVALID")
            try:
                if uuid.UUID(process_test_run_id).hex != process_test_run_id:
                    raise ValueError("GTE_PROCESS_TEST_RUN_ID_INVALID")
            except (AttributeError, TypeError, ValueError) as exc:
                raise AdapterError("GTE_PROCESS_TEST_RUN_ID_INVALID") from exc
        self.real_managed_config = real_managed_config
        self.machine_protected_config = machine_protected_config
        self.authorized_sid = authorized_sid
        self.process_test_budget_provider = process_test_budget_provider
        self.process_test_run_id = process_test_run_id
        self.manager_instance_id: str | None = None
        self.admission_evidence: dict[str, str] | None = None
        self.supervisor: EmbeddingServiceSupervisor | None = None
        self.process_identity: tuple[int, str, str] | None = None
        self.state = "UNKNOWN"
        self.last_error: str | None = None
        self.last_health: dict | None = None
        self.maintenance_owned = False
        self.on_ownership: Callable[[dict], None] | None = None
        self.on_supervisor: Callable[[dict], None] | None = None
        self._operation_lock = threading.RLock()
        self.generation: str | None = None
        self.maintenance_generation: str | None = None
        self.cancel_lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.start_committed = False
        self.cancel_result: dict | None = None
        self.on_cancel_phase: Callable[[str], None] | None = None
        self.remote_supervisor = None
        self.remote_identity = None
        self.remote_snapshot: dict | None = None
        self.cleanup_operation_id: str | None = None
        self.terminal_status: dict | None = None
        self.terminal_reconciliation: dict | None = None
        self.remote_lock = threading.RLock()

    def begin_generation(self, generation: str) -> None:
        with self.cancel_lock:
            self.generation = generation
            self.terminal_reconciliation = None
            self.cancel_event = threading.Event()
            self.start_committed = False
            self.cancel_result = None
            self.cleanup_operation_id = None

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise AdapterError("GTE_START_CANCELLED")

    def _cancel_started(self, supervisor: EmbeddingServiceSupervisor) -> None:
        try:
            if self._owned() is not supervisor:
                raise AdapterError("GTE_OWNERSHIP_UNCONFIRMED")
            progress = supervisor._progress_record()
            service_pid = progress.get("pid") if isinstance(progress, dict) else None
            service_identity = self.process_identity
            try:
                before = self.gpu_status()
            except (OSError, ValueError, subprocess.SubprocessError):
                before = None
            supervisor.stop()
            progress_after = supervisor._progress_record()
            if self.on_cancel_phase is not None:
                if isinstance(progress_after, dict) and progress_after.get("event") == "CHILD_STOP_REQUESTED":
                    self.on_cancel_phase("STOP_ACKNOWLEDGED")
                self.on_cancel_phase("PROCESS_EXITED")
            try:
                after = self.gpu_status()
            except (OSError, ValueError, subprocess.SubprocessError):
                after = None
            self.cancel_result = {"process_exit": "CONFIRMED", "gpu_release": "UNCONFIRMED"}
            if (before is not None and after is not None and type(service_pid) is int and service_pid > 0
                    and isinstance(service_identity, tuple) and len(service_identity) == 3
                    and service_identity[0] == service_pid):
                self.cancel_result = self._release_evidence(
                    before, after, service_identity, process_exit_confirmed=True)
            self.supervisor = None
            self.process_identity = None
            self.last_health = None
            self.state = ("SUSPENDED" if self.cancel_result["gpu_release"] == "CONSISTENT"
                          else "NEEDS_OPERATOR")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            self.state = "NEEDS_OPERATOR"
            self.last_error = type(exc).__name__
            raise AdapterError("GTE_CANCEL_CLEANUP_UNCONFIRMED") from exc

    def _owned(self) -> EmbeddingServiceSupervisor:
        supervisor = self.supervisor
        identity = self.process_identity
        if supervisor is None or identity is None or supervisor._process is None:
            self.state = "NEEDS_OPERATOR"
            raise AdapterError("GTE_OWNERSHIP_UNCONFIRMED")
        process = supervisor._process
        if process.pid != identity[0] or process.poll() is not None:
            self.state = "NEEDS_OPERATOR"
            raise AdapterError("GTE_OWNED_PROCESS_NOT_RUNNING")
        try:
            current = windows_process_identity(process.pid)
        except (OSError, RuntimeError):
            self.state = "NEEDS_OPERATOR"
            raise
        if current != identity[1:]:
            self.state = "NEEDS_OPERATOR"
            raise AdapterError("GTE_PROCESS_IDENTITY_MISMATCH")
        return supervisor

    def _check_budget(self) -> None:
        if self.process_test_budget_provider is None:
            status = self.gpu_status()
        else:
            if (self.manager_instance_id is None or self.generation is None
                    or self.process_test_run_id is None):
                raise AdapterError("GTE_PROCESS_TEST_BUDGET_SCOPE_UNAVAILABLE")
            status = self.process_test_budget_provider(
                self.process_test_run_id, self.manager_instance_id, self.generation)
            if (not isinstance(status, dict)
                    or status.get("source") != "SYNTHETIC_PROCESS_TEST_ONLY"):
                raise AdapterError("GTE_PROCESS_TEST_BUDGET_SOURCE_INVALID")
        if not isinstance(status, dict):
            raise AdapterError("GTE_GPU_INVENTORY_UNCONFIRMED")
        devices = status.get("devices")
        if not isinstance(devices, list) or len(devices) != 1:
            raise AdapterError("GTE_GPU_INVENTORY_UNCONFIRMED")
        processes = status.get("processes")
        if (not isinstance(processes, list)
                or any(not isinstance(process, dict)
                       or type(process.get("pid")) is not int or process["pid"] <= 0
                       or not isinstance(process.get("gpu_uuid"), str)
                       or not process["gpu_uuid"]
                       for process in processes)):
            raise AdapterError("GTE_GPU_PROCESS_INVENTORY_UNCONFIRMED")
        device = devices[0]
        free = device.get("free_mib") if isinstance(device, dict) else None
        if type(free) is not int or free < self.minimum_free_mib:
            raise AdapterError("GTE_GPU_BUDGET_INSUFFICIENT")

    def inspect_supervisor_reconnection(self, service: dict) -> dict:
        """Verify a recorded supervisor without acquiring control over it."""
        from apps.local_model_worker.gpu_supervisor_control import (
            SupervisorClient, SupervisorIdentity, current_token_identity,
        )
        from apps.local_model_worker.r12c_embedding_supervisor import MAINTENANCE_FILE, _verify_maintenance_owner
        import pywintypes

        identity_data = service.get("supervisor_identity")
        child = service.get("process_identity")
        generation = service.get("generation")
        model_instance = service.get("instance_id")
        if (not isinstance(identity_data, dict) or not isinstance(child, (list, tuple))
                or len(child) != 3 or type(child[0]) is not int or child[0] <= 0
                or not isinstance(child[1], str) or not os.path.isabs(child[1])
                or not isinstance(child[2], str) or not child[2]
                or not isinstance(model_instance, str) or not isinstance(generation, str)):
            raise AdapterError("GTE_RECONNECT_RECORD_INVALID")
        try:
            identity = SupervisorIdentity(**identity_data)
            if uuid.UUID(model_instance).hex != model_instance:
                raise ValueError("GTE_RECONNECT_MODEL_INSTANCE_INVALID")
        except (TypeError, ValueError) as exc:
            raise AdapterError("GTE_RECONNECT_IDENTITY_INVALID") from exc
        if (identity.generation != generation or identity.pid != service.get("supervisor_pid")
                or (identity.sid, identity.elevated) != current_token_identity()
                or service.get("supervisor_pipe", identity.pipe_name) != identity.pipe_name):
            raise AdapterError("GTE_RECONNECT_IDENTITY_MISMATCH")
        try:
            response = SupervisorClient(identity).request("OWNERSHIP")
        except pywintypes.error as exc:
            raise AdapterError("GTE_RECONNECT_CHANNEL_UNAVAILABLE") from exc
        snapshot = response.get("supervisor") if response.get("ok") is True else None
        if (not isinstance(snapshot, dict) or snapshot.get("instance_id") != identity.instance_id
                or snapshot.get("generation") != generation or snapshot.get("supervisor_pid") != identity.pid
                or snapshot.get("model_instance_id") != model_instance
                or snapshot.get("child_identity") != list(child)
                or snapshot.get("phase") not in {
                    "STARTING", "WARMING", "READY", "FAILED", "NEEDS_OPERATOR", "STOPPING", "PROCESS_EXITED"
                }):
            raise AdapterError("GTE_RECONNECT_OWNERSHIP_MISMATCH")
        action = snapshot.get("lifecycle_action")
        if isinstance(action, dict) and action.get("status") == "RUNNING":
            raise AdapterError("GTE_RECONNECT_LIFECYCLE_IN_PROGRESS")
        if snapshot.get("admission_state") == "RUNNING" and snapshot["phase"] == "READY":
            _require_private_directory(self.config.identity_directory)
            for name in (MAINTENANCE_FILE, "r12c21-embedding-supervisor.stop"):
                try:
                    (self.config.identity_directory / name).lstat()
                except FileNotFoundError:
                    continue
                raise AdapterError("GTE_RECONNECT_MAINTENANCE_MISMATCH")
        else:
            _verify_maintenance_owner(self.config.identity_directory, generation)
        if snapshot["phase"] == "PROCESS_EXITED":
            from apps.local_model_worker.r12c_embedding_supervisor import _process_exists
            if _process_exists(child[0]):
                raise AdapterError("GTE_RECONNECT_CHILD_EXIT_UNCONFIRMED")
        # For failed states, the Supervisor's held child handle is authoritative;
        # the recorded child PID may already be gone or reused.
        elif (snapshot["phase"] not in {"FAILED", "NEEDS_OPERATOR"}
              and windows_process_identity(child[0]) != tuple(child[1:])):
            raise AdapterError("GTE_RECONNECT_CHILD_IDENTITY_MISMATCH")
        return snapshot

    def attach_supervisor(self, service: dict, snapshot: dict) -> None:
        from apps.local_model_worker.gpu_supervisor_control import SupervisorClient, SupervisorIdentity

        if self.supervisor is not None or self.remote_supervisor is not None:
            raise AdapterError("GTE_SUPERVISOR_ALREADY_ATTACHED")
        identity = SupervisorIdentity(**service["supervisor_identity"])
        self.remote_identity = identity
        self.remote_supervisor = SupervisorClient(identity)
        self.remote_snapshot = dict(snapshot)
        self.cleanup_operation_id = service.get("cleanup_operation_id")
        self.generation = identity.generation
        self.process_identity = tuple(service["process_identity"])
        self._update_remote_state(snapshot)

    def _update_remote_state(self, snapshot: dict) -> None:
        admission = snapshot.get("admission_state")
        self.maintenance_owned = admission != "RUNNING"
        self.maintenance_generation = self.generation if self.maintenance_owned else None
        if snapshot.get("phase") == "READY" and admission == "RUNNING":
            self.state = "RUNNING"
        elif (snapshot.get("phase") == "READY" and (admission == "DRAINED"
              or (admission == "PAUSED" and self.real_managed_config is not None))):
            self.state = "DRAINING"
        elif snapshot.get("phase") in {"STARTING", "WARMING", "READY"}:
            self.state = "WARMING"
        else:
            self.state = "NEEDS_OPERATOR"

    def _wait_for_remote_ready(self, snapshot: dict) -> dict:
        deadline = time.monotonic() + self.config.startup_timeout_seconds
        while snapshot.get("phase") in {"STARTING", "WARMING"}:
            self._check_cancel()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.state = "NEEDS_OPERATOR"
                raise AdapterError("GTE_STARTUP_TIMEOUT")
            time.sleep(min(self.config.poll_interval_seconds, remaining))
            snapshot = self.remote_request("STATUS")
        if snapshot.get("phase") != "READY":
            self.state = "NEEDS_OPERATOR"
            raise AdapterError("GTE_STARTUP_FAILED")
        self._update_remote_state(snapshot)
        return snapshot

    def remote_request(self, operation: str, operation_id: str | None = None) -> dict:
        import pywintypes

        with self.remote_lock:
            client = self.remote_supervisor
            identity = self.remote_identity
            previous = self.remote_snapshot
            if client is None or identity is None or previous is None:
                raise AdapterError("GTE_REMOTE_SUPERVISOR_UNAVAILABLE")
            try:
                response = client.request(operation, operation_id)
            except (OSError, pywintypes.error) as exc:
                raise AdapterError("GTE_REMOTE_CHANNEL_UNAVAILABLE") from exc
            if (self.remote_supervisor is not client or self.remote_identity is not identity
                    or self.generation != identity.generation):
                raise AdapterError("GTE_REMOTE_OWNERSHIP_CHANGED")
            if response.get("ok") is not True:
                raise AdapterError(f"GTE_REMOTE_REQUEST_REJECTED:{response.get('error', 'UNKNOWN')}")
            snapshot = response.get("supervisor")
            if (not isinstance(snapshot, dict) or snapshot.get("instance_id") != identity.instance_id
                    or snapshot.get("generation") != identity.generation or snapshot.get("supervisor_pid") != identity.pid
                    or snapshot.get("model_instance_id") != previous.get("model_instance_id")
                    or snapshot.get("child_identity") != previous.get("child_identity")):
                raise AdapterError("GTE_REMOTE_OWNERSHIP_MISMATCH")
            self.remote_snapshot = snapshot
            if isinstance(snapshot.get("last_health"), dict):
                self.last_health = dict(snapshot["last_health"])
            return snapshot

    def reconcile_stop(self) -> dict:
        import pywintypes

        with self.remote_lock:
            if self.remote_supervisor is None and self.terminal_reconciliation is not None:
                return dict(self.terminal_reconciliation)
            identity = self.remote_identity
            client = self.remote_supervisor
            child = self.process_identity
            if client is None or identity is None or child is None or self.generation != identity.generation:
                raise AdapterError("GTE_RECONCILIATION_OWNERSHIP_UNCONFIRMED")
            try:
                response = client.request("RECONCILE_STOP")
            except (OSError, pywintypes.error) as exc:
                raise AdapterError("GTE_REMOTE_CHANNEL_UNAVAILABLE") from exc
            if response.get("ok") is not True:
                raise AdapterError(f"GTE_REMOTE_REQUEST_REJECTED:{response.get('error', 'UNKNOWN')}")
            result = response.get("reconciliation")
            recorded_child = result.get("child_identity") if isinstance(result, dict) else None
            if (not isinstance(result, dict) or result.get("supervisor_identity") != asdict(identity)
                    or result.get("instance_id") != identity.instance_id
                    or result.get("generation") != identity.generation
                    or not isinstance(recorded_child, (list, tuple)) or tuple(recorded_child) != child):
                raise AdapterError("GTE_RECONCILIATION_OWNERSHIP_MISMATCH")
            return result

    def close_failed_start(self, operation_id: str, generation: str) -> dict:
        import pywintypes

        with self.remote_lock:
            identity = self.remote_identity
            client = self.remote_supervisor
            snapshot = self.remote_snapshot
            if (identity is None or client is None or snapshot is None
                    or generation != identity.generation or self.generation != generation
                    or snapshot.get("phase") != "NEEDS_OPERATOR"):
                raise AdapterError("GTE_FAILED_START_CLOSE_OWNERSHIP_UNCONFIRMED")
            if (snapshot.get("instance_id") != identity.instance_id
                    or snapshot.get("supervisor_pid") != identity.pid):
                raise AdapterError("GTE_FAILED_START_CLOSE_OWNERSHIP_MISMATCH")
            try:
                response = client.request("CLOSE_FAILED_START", operation_id)
            except (OSError, pywintypes.error, TimeoutError) as exc:
                raise AdapterError("GTE_FAILED_START_CLOSE_CHANNEL_UNAVAILABLE") from exc
            result = response.get("failed_start_close") if response.get("ok") is True else None
            if (not isinstance(result, dict) or result.get("operation_id") != operation_id
                    or result.get("instance_id") != identity.instance_id
                    or result.get("generation") != generation
                    or result.get("supervisor_identity") != asdict(identity)
                    or result.get("child_exit_observed") != "CONFIRMED"
                    or type(result.get("child_exit_code")) is not int
                    or result.get("stop_status") != "NOT_EXECUTED"
                    or result.get("stop_calls") != 0
                    or result.get("gpu_release") != "UNCONFIRMED"):
                error = response.get("error", "GTE_FAILED_START_CLOSE_RESULT_INVALID")
                raise AdapterError(f"GTE_FAILED_START_CLOSE_REJECTED:{error}")

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                current = windows_process_identity(identity.pid)
            except (OSError, RuntimeError):
                current = None
            if current != (identity.image, identity.created):
                return dict(result)
            time.sleep(0.05)
        raise AdapterError("GTE_FAILED_START_CLOSE_SUPERVISOR_EXIT_UNCONFIRMED")

    def _remote_action(self, operation: str, operation_id: str | None) -> None:
        if self.real_managed_config is None or operation_id is None:
            raise AdapterError("GTE_REMOTE_ACTION_NOT_ALLOWED")
        try:
            snapshot = self.remote_request(operation, operation_id)
            deadline = time.monotonic() + self.config.drain_timeout_seconds + 45
            while True:
                action = snapshot.get("lifecycle_action")
                if not isinstance(action, dict) or action.get("operation_id") != operation_id:
                    raise AdapterError("GTE_REMOTE_ACTION_ID_MISMATCH")
                if action.get("status") == "SUCCEEDED":
                    self._update_remote_state(snapshot)
                    return
                if action.get("status") != "RUNNING":
                    raise AdapterError(f"GTE_REMOTE_ACTION_FAILED:{action.get('error', 'UNKNOWN')}")
                if time.monotonic() >= deadline:
                    raise AdapterError("GTE_REMOTE_ACTION_TIMEOUT")
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                try:
                    snapshot = self.remote_request("STATUS")
                except AdapterError as exc:
                    cause = exc.__cause__
                    if not isinstance(cause, TimeoutError) and getattr(cause, "winerror", None) != _ERROR_SEM_TIMEOUT:
                        raise
                    if time.monotonic() >= deadline:
                        raise AdapterError("GTE_REMOTE_ACTION_TIMEOUT") from exc
        except (OSError, RuntimeError, ValueError):
            self.state = "NEEDS_OPERATOR"
            raise

    def _observe_health(self, supervisor: EmbeddingServiceSupervisor) -> dict:
        health = supervisor._health()
        self.last_health = {"time_unix": time.time(), **{key: health.get(key) for key in (
            "http", "model", "inference", "maintenance", "warmup_pending", "active_requests")}}
        return health

    @_serialized
    def start(self) -> None:
        self._check_cancel()
        if self.synthetic_config is None and self.real_managed_config is None:
            raise AdapterError("GTE_REAL_START_DISABLED_DURING_MIGRATION")
        synthetic = self.synthetic_config is not None
        if not synthetic:
            try:
                self.admission_evidence = require_real_managed_admission(self.config)
            except EmbeddingSupervisorError as exc:
                raise AdapterError("GTE_REAL_MANAGED_ADMISSION_UNCONFIRMED") from exc
            self._check_budget()
        if os.name != "nt" or (synthetic and self.config.model_directory != self.config.identity_directory):
            raise AdapterError("GTE_SYNTHETIC_ISOLATION_REQUIRED")
        from apps.local_model_worker.gpu_supervisor_control import (
            SupervisorClient, SupervisorIdentity, current_token_identity,
        )
        import pywintypes

        if self.generation is None:
            self.begin_generation(uuid.uuid4().hex)
        generation = self.generation
        assert generation is not None
        self._check_cancel()
        if (self.state not in {"UNKNOWN", "STOPPED", "SUSPENDED"} or self.supervisor is not None
                or self.remote_supervisor is not None):
            raise AdapterError("GTE_START_NOT_ALLOWED")
        _require_private_directory(self.config.identity_directory)
        config_path = self.synthetic_config if synthetic else self.real_managed_config
        assert config_path is not None
        if self.machine_protected_config and not synthetic:
            from apps.local_model_worker.config import require_machine_protected_file
            assert self.authorized_sid is not None
            require_machine_protected_file(config_path, self.authorized_sid)
        else:
            _require_private_file(config_path)
        for name in ("r12c21-embedding-child-owned.json", "r12c21-embedding-supervisor.stop"):
            path = self.config.identity_directory / name
            if path.exists() or path.is_symlink():
                raise AdapterError("GTE_IDENTITY_DIRECTORY_NOT_FRESH")
        if self.maintenance_owned and self.maintenance_generation is not None:
            transfer_maintenance(self.config.identity_directory, self.maintenance_generation, generation)
        else:
            request_maintenance(self.config.identity_directory, generation=generation)
        self.maintenance_owned = True
        self.maintenance_generation = generation
        self.state = "STARTING"
        instance = uuid.uuid4().hex
        journal = self.config.identity_directory / f"gpu-supervisor-{instance}.jsonl"
        executable = Path(sys.base_prefix) / "python.exe"
        env = os.environ.copy()
        project_root = Path(__file__).resolve().parents[2]
        project_root_path = os.path.normcase(os.path.abspath(project_root))
        module_paths = [str(project_root)]
        module_paths.extend(path for path in sys.path if path and os.path.isabs(path)
                            and os.path.normcase(os.path.abspath(path)) != project_root_path)
        env["PYTHONPATH"] = os.pathsep.join(module_paths)
        managed_config_args = []
        if self.machine_protected_config:
            assert self.authorized_sid is not None
            managed_config_args = ["--machine-protected-config", "--authorized-sid", self.authorized_sid]
        try:
            with open_private(self.config.identity_directory / f"gpu-supervisor-{instance}.log", "x") as log:
                process = subprocess.Popen(
                    [str(executable), "-u", "-c",
                     "import importlib,site,sys; site.addsitedir(sys.argv.pop(1)); "
                     "importlib.import_module('apps.local_model_worker.r12c_embedding_supervisor').main()",
                     sysconfig.get_paths()["purelib"],
                     "--config", str(config_path), "--manager-controlled",
                     *managed_config_args,
                     "--isolated-synthetic-test" if synthetic else "--isolated-real-managed",
                     "--instance-id", instance, "--generation", generation,
                     *(["--synthetic-fail-start"] if self.synthetic_fail_start else [])],
                    cwd=str(project_root), env=env,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                )
            image, created = windows_process_identity(process.pid)
            if image != os.path.normcase(os.path.abspath(executable)):
                raise AdapterError("GTE_SUPERVISOR_IMAGE_MISMATCH")
            sid, elevated = current_token_identity()
            identity = SupervisorIdentity(process.pid, image, created, sid, elevated, instance, generation)
            if self.on_supervisor is not None:
                self.on_supervisor({"supervisor_identity": asdict(identity),
                                    "supervisor_pid": identity.pid, "supervisor_pipe": identity.pipe_name,
                                    "generation": generation})
            client = SupervisorClient(identity)
            deadline = time.monotonic() + min(self.config.startup_timeout_seconds, 30)
            snapshot = None
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise AdapterError("GTE_SUPERVISOR_EXITED_DURING_START")
                if journal.exists():
                    _require_private_file(journal)
                    try:
                        response = client.request("STATUS")
                    except TimeoutError:
                        pass
                    except pywintypes.error as exc:
                        if exc.winerror not in (2, 231, _ERROR_SEM_TIMEOUT):
                            raise
                    else:
                        snapshot = response.get("supervisor") if response.get("ok") is True else None
                        # The child callback publishes identity before start() finishes writing ownership.
                        if (isinstance(snapshot, dict) and snapshot.get("child_identity") is not None
                                and snapshot.get("phase") != "STARTING"):
                            break
                time.sleep(0.05)
            if (not isinstance(snapshot, dict) or snapshot.get("instance_id") != instance
                    or snapshot.get("generation") != generation or snapshot.get("supervisor_pid") != process.pid
                    or snapshot.get("phase") not in {"WARMING", "READY", "FAILED"}):
                raise AdapterError("GTE_SYNTHETIC_START_UNCONFIRMED")
            child = snapshot.get("child_identity")
            if (not isinstance(child, list) or len(child) != 3 or type(child[0]) is not int
                    or windows_process_identity(child[0]) != tuple(child[1:])):
                raise AdapterError("GTE_SYNTHETIC_CHILD_IDENTITY_UNCONFIRMED")
            self.remote_identity = identity
            self.remote_supervisor = client
            self.remote_snapshot = snapshot
            self.process_identity = tuple(child)
            self.state = "WARMING"
            if self.on_ownership is not None:
                self.cleanup_operation_id = uuid.uuid4().hex
                self.on_ownership(self.status())
                while True:
                    try:
                        response = client.request("OWNERSHIP", self.cleanup_operation_id)
                        break
                    except TimeoutError:
                        if time.monotonic() >= deadline:
                            raise
                    except pywintypes.error as exc:
                        if exc.winerror not in (2, 231, _ERROR_SEM_TIMEOUT) or time.monotonic() >= deadline:
                            raise
                    time.sleep(0.05)
                armed = response.get("supervisor") if response.get("ok") is True else None
                if (not isinstance(armed, dict) or armed.get("instance_id") != instance
                        or armed.get("generation") != generation or armed.get("supervisor_pid") != process.pid
                        or armed.get("child_identity") != child
                        or armed.get("model_instance_id") != snapshot.get("model_instance_id")):
                    raise AdapterError("GTE_CLEANUP_ARM_UNCONFIRMED")
                self.remote_snapshot = armed
                snapshot = armed
            if snapshot["phase"] in {"FAILED", "STOPPING", "PROCESS_EXITED", "NEEDS_OPERATOR"}:
                raise AdapterError("GTE_SYNTHETIC_STARTUP_FAILED_WITH_OWNED_CHILD")
            if self.real_managed_config is not None:
                snapshot = self._wait_for_remote_ready(snapshot)
            self.terminal_status = None
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, pywintypes.error) as exc:
            self.state = "NEEDS_OPERATOR"
            self.last_error = type(exc).__name__
            raise AdapterError(f"GTE_SYNTHETIC_START_FAILED:{type(exc).__name__}:{exc}") from exc

    @_serialized
    def health(self) -> dict:
        if self.remote_supervisor is not None:
            self._remote_action("HEALTH", uuid.uuid4().hex)
            if self.last_health is None:
                raise AdapterError("GTE_REMOTE_HEALTH_UNCONFIRMED")
            return self.last_health
        return self._observe_health(self._owned())

    @_serialized
    def pause_admission(self, operation_id: str | None = None) -> None:
        if self.remote_supervisor is not None:
            self._remote_action("PAUSE_ADMISSION", operation_id)
            return
        if self.state != "RUNNING":
            raise AdapterError("GTE_PAUSE_NOT_ALLOWED")
        supervisor = self._owned()
        try:
            request_maintenance(self.config.identity_directory, generation=self.generation)
        except (OSError, RuntimeError, ValueError):
            self.state = "NEEDS_OPERATOR"
            raise
        self.maintenance_owned = True
        self.maintenance_generation = self.generation
        self.state = "DRAINING"
        health = self._observe_health(supervisor)
        if health["http"] != "PASS" or health["maintenance"] is not True:
            self.state = "NEEDS_OPERATOR"
            raise AdapterError("GTE_PAUSE_UNCONFIRMED")

    @_serialized
    def drain(self, operation_id: str | None = None) -> None:
        if self.remote_supervisor is not None:
            self._remote_action("DRAIN", operation_id)
            return
        if self.state != "DRAINING" or not self.maintenance_owned:
            raise AdapterError("GTE_DRAIN_NOT_ALLOWED")
        deadline = time.monotonic() + self.config.drain_timeout_seconds
        while time.monotonic() < deadline:
            health = self.health()
            active = health["active_requests"]
            if health["http"] != "PASS" or health["maintenance"] is not True or type(active) is not int:
                self.state = "NEEDS_OPERATOR"
                raise AdapterError("GTE_DRAIN_STATUS_UNCONFIRMED")
            if active == 0:
                return
            time.sleep(min(self.config.poll_interval_seconds, max(0, deadline - time.monotonic())))
        self.state = "NEEDS_OPERATOR"
        raise AdapterError("GTE_DRAIN_TIMEOUT")

    @_serialized
    def release(self) -> dict:
        if self.remote_supervisor is not None:
            raise AdapterError("GTE_REMOTE_RELEASE_NOT_IMPLEMENTED")
        if self.state != "DRAINING" or not self.maintenance_owned:
            raise AdapterError("GTE_RELEASE_NOT_ALLOWED")
        supervisor = self._owned()
        health = self._observe_health(supervisor)
        active = health["active_requests"]
        if (health["http"] != "PASS" or health["maintenance"] is not True or
                type(active) is not int or active != 0):
            raise AdapterError("GTE_RELEASE_NOT_DRAINED")
        before = self.gpu_status()
        progress = supervisor._progress_record()
        service_pid = progress.get("pid") if isinstance(progress, dict) else None
        if type(service_pid) is not int or service_pid <= 0:
            raise AdapterError("GTE_SERVICE_PROCESS_ID_UNKNOWN")
        service_identity = self.process_identity
        self.state = "UNLOADING"
        try:
            supervisor.stop()
            after = self.gpu_status()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            self.state = "NEEDS_OPERATOR"
            self.last_error = type(exc).__name__
            raise
        result = self._release_evidence(
            before, after, service_identity if service_identity and service_identity[0] == service_pid else None,
            process_exit_confirmed=True)
        self.supervisor = None
        self.process_identity = None
        self.last_health = None
        self.state = "SUSPENDED" if result["gpu_release"] == "CONSISTENT" else "NEEDS_OPERATOR"
        return result

    @staticmethod
    def _release_evidence(before: dict, after: dict, service_identity: tuple | None, *,
                          process_exit_confirmed: bool = False) -> dict:
        service_pid = service_identity[0] if isinstance(service_identity, tuple) and len(service_identity) == 3 else None
        evidence = {"process_exit": "CONFIRMED" if process_exit_confirmed else "UNCONFIRMED",
                    "gpu_release": "UNCONFIRMED", "before": before, "after": after,
                    "service_pid": service_pid, "uncertainty": "OTHER_PROCESS_MEMORY_UNKNOWN"}
        if (type(service_pid) is not int or service_pid <= 0
                or not isinstance(service_identity[1], str) or not isinstance(service_identity[2], str)):
            return evidence
        old_devices, new_devices = before.get("devices"), after.get("devices")
        old_processes, new_processes = before.get("processes"), after.get("processes")
        if (not isinstance(old_devices, list) or len(old_devices) != 1 or
                not isinstance(new_devices, list) or len(new_devices) != 1 or
                not isinstance(old_processes, list) or not isinstance(new_processes, list)):
            return evidence
        old, new = old_devices[0], new_devices[0]
        if not isinstance(old, dict) or not isinstance(new, dict):
            return evidence
        used_before, used_after = old.get("used_mib"), new.get("used_mib")
        if (not isinstance(old.get("uuid"), str) or old.get("uuid") != new.get("uuid") or
                type(used_before) is not int or type(used_after) is not int):
            return evidence
        def identities(processes: list) -> dict | None:
            result = {}
            for process in processes:
                if not isinstance(process, dict) or type(process.get("pid")) is not int or not isinstance(
                        process.get("gpu_uuid"), str):
                    return None
                identity = process.get("process_identity")
                if (not isinstance(identity, dict) or identity.get("status") != "OBSERVED"
                        or not isinstance(identity.get("image"), str)
                        or not isinstance(identity.get("created"), str)):
                    return None
                key = (process["gpu_uuid"], process["pid"])
                if key in result:
                    return None
                result[key] = (identity["image"], identity["created"])
            return result

        old_identities, new_identities = identities(old_processes), identities(new_processes)
        if old_identities is None or new_identities is None:
            return evidence
        own = (old["uuid"], service_pid)
        if old_identities.get(own) != service_identity[1:]:
            return evidence
        evidence["total_used_change_mib"] = used_before - used_after
        if (process_exit_confirmed and own not in new_identities
                and {key: value for key, value in old_identities.items() if key != own} == new_identities
                and used_after < used_before):
            evidence["gpu_release"] = "CONSISTENT"
        return evidence

    @_serialized
    def resume(self, operation_id: str | None = None) -> None:
        if self.remote_supervisor is not None:
            if (self.real_managed_config is not None and isinstance(self.remote_snapshot, dict)
                    and self.remote_snapshot.get("phase") in {"STARTING", "WARMING"}):
                self.remote_snapshot = self._wait_for_remote_ready(self.remote_snapshot)
            self._remote_action("RESUME_ADMISSION", operation_id)
            return
        if self.synthetic_config is not None:
            if self.state not in {"UNKNOWN", "STOPPED", "SUSPENDED"}:
                raise AdapterError("GTE_SYNTHETIC_RESUME_NOT_ALLOWED")
            self.start()
            return
        if self.real_managed_config is not None:
            if self.state in {"UNKNOWN", "STOPPED", "SUSPENDED"}:
                self.start()
            if self.remote_supervisor is None:
                raise AdapterError("GTE_REMOTE_SUPERVISOR_UNAVAILABLE")
            self._remote_action("RESUME_ADMISSION", operation_id)
            return
        if self.state in {"UNKNOWN", "STOPPED", "SUSPENDED"}:
            if self.start_committed:
                self.begin_generation(uuid.uuid4().hex)
            self.start()
        if self.state != "WARMING" or not self.maintenance_owned:
            raise AdapterError("GTE_RESUME_NOT_ALLOWED")
        supervisor = self._owned()
        try:
            with self.cancel_lock:
                self._check_cancel()
                self.start_committed = True
                resume_maintenance(self.config.identity_directory, generation=self.generation)
        except (OSError, RuntimeError, ValueError):
            if self.cancel_event.is_set() and not self.start_committed:
                self._cancel_started(supervisor)
                raise AdapterError("GTE_START_CANCELLED")
            self.state = "NEEDS_OPERATOR"
            raise
        self.maintenance_owned = False
        self.maintenance_generation = None
        try:
            health = self._observe_health(supervisor)
            if health["http"] != "PASS" or health["model"] != "PASS" or health["maintenance"] is not False:
                raise AdapterError("GTE_RESUME_UNCONFIRMED")
        except (OSError, RuntimeError, ValueError):
            self.state = "NEEDS_OPERATOR"
            try:
                request_maintenance(self.config.identity_directory, generation=self.generation)
                self.maintenance_owned = True
                self.maintenance_generation = self.generation
            except (OSError, RuntimeError, ValueError) as marker_error:
                raise AdapterError("GTE_RESUME_AND_REPAUSE_UNCONFIRMED") from marker_error
            raise
        self.state = "RUNNING"

    def status(self) -> dict:
        if self.remote_supervisor is not None and self.remote_identity is not None and self.remote_snapshot is not None:
            return {"state": self.state, "process_identity": self.process_identity, "last_error": self.last_error,
                    "last_health": self.last_health, "generation": self.generation,
                    "instance_id": self.remote_snapshot.get("model_instance_id"),
                    "supervisor_pid": self.remote_identity.pid,
                    "supervisor_instance_id": self.remote_identity.instance_id,
                    "supervisor_identity": asdict(self.remote_identity),
                    "supervisor_pipe": self.remote_identity.pipe_name,
                    "cleanup_operation_id": self.cleanup_operation_id,
                    "supervisor_phase": self.remote_snapshot.get("phase"),
                    "admission_state": self.remote_snapshot.get("admission_state"),
                    "lifecycle_action": self.remote_snapshot.get("lifecycle_action"),
                    "startup_stage": self.remote_snapshot.get("startup_stage"),
                    "synthetic": self.synthetic_config is not None,
                    "mode": "SYNTHETIC" if self.synthetic_config is not None else "REAL_MANAGED",
                    "admission": self.admission_evidence,
                    "stop_calls": self.remote_snapshot.get("stop_calls"),
                    "exit_code": self.remote_snapshot.get("exit_code")}
        if self.terminal_status is not None:
            return {**self.terminal_status, "state": self.state}
        state = self.state
        if state == "RUNNING" and (self.supervisor is None or self.supervisor._process is None
                                   or self.supervisor._process.poll() is not None):
            state = "NEEDS_OPERATOR"
        return {"state": state, "process_identity": self.process_identity, "last_error": self.last_error,
                "last_health": self.last_health,
                "admission": self.admission_evidence,
                "generation": self.generation,
                "instance_id": getattr(self.supervisor, "_instance_id", None),
                "supervisor_pid": os.getpid() if self.supervisor is not None else None}
