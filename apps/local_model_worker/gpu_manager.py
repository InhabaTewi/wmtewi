"""Local, administrator-only GPU manager endpoint."""

import argparse
import csv
import io
import json
import os
import subprocess
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

from apps.local_model_worker.config import _require_private_directory, _require_private_file
from apps.local_model_worker.gpu_gte_adapter import AdapterError, GTEAdapter, windows_process_identity
from apps.local_model_worker.gpu_manager_operations import (
    CANCEL_START,
    OPERATIONS,
    STOP,
    LifecycleOperations,
)
from apps.local_model_worker.private_file import PrivateSingleInstanceLock, open_private
from apps.local_model_worker.r12c_embedding_supervisor import load_config

PIPE_NAME = r"\\.\pipe\wmtewi-gpu-manager-v1"
MAX_MESSAGE = 4096
MANAGER_MAX_RESPONSE = 16 * 1024
PIPE_TIMEOUT = 2.0
FAILED_START_CLOSE = "failed_start_close"
MUTATIONS = {*OPERATIONS, CANCEL_START, STOP, FAILED_START_CLOSE}


def _canonical_operation_id(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return uuid.UUID(value).hex == value
    except ValueError:
        return False


def _release_is_accepted(response: dict) -> bool:
    operation = response.get("operation")
    return (response.get("ok") is True and isinstance(operation, dict)
            and operation.get("phase") == "STOP_ACCEPTED")


class ManagerConfig(BaseModel):
    identity_directory: Path
    gte_config: Path
    authorized_sid: str
    gte_minimum_free_mib: int | None = Field(default=None, gt=0)
    isolated_synthetic_test: bool = False
    synthetic_fail_start: bool = False
    isolated_real_managed: bool = False

    @field_validator("identity_directory", "gte_config")
    @classmethod
    def absolute(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError("MANAGER_ABSOLUTE_PATH_REQUIRED")
        return value


class ServerIdentity(BaseModel):
    pid: int = Field(gt=0)
    image: str = Field(min_length=1)
    created: str = Field(min_length=1)
    sid: str = Field(min_length=1)

    @field_validator("image")
    @classmethod
    def absolute_image(cls, value: str) -> str:
        if not os.path.isabs(value):
            raise ValueError("MANAGER_SERVER_IMAGE_ABSOLUTE_REQUIRED")
        return value


def _query_smi(fields: str) -> list[list[str]]:
    try:
        result = subprocess.run(
            ["nvidia-smi", fields, "--format=csv,noheader,nounits"],
            capture_output=True, text=True, encoding="utf-8", errors="strict", timeout=5, check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("MANAGER_GPU_TELEMETRY_EXECUTABLE_NOT_FOUND") from exc
    return [[item.strip() for item in row] for row in csv.reader(io.StringIO(result.stdout)) if row]


def _memory(value: str) -> int | None:
    if value in {"[N/A]", "N/A", "[Not Supported]"}:
        return None
    amount = int(value)
    if amount < 0:
        raise ValueError("MANAGER_GPU_MEMORY_INVALID")
    return amount


def _observe_process_identity(pid: int) -> dict:
    try:
        image, created = windows_process_identity(pid)
    except (OSError, RuntimeError) as exc:
        return {"status": "UNAVAILABLE", "error": str(exc)}
    return {"status": "OBSERVED", "image": image, "created": created}


def gpu_status() -> dict:
    devices = _query_smi("--query-gpu=uuid,name,memory.total,memory.used,memory.free")
    processes = _query_smi("--query-compute-apps=gpu_uuid,pid,used_gpu_memory")
    if not devices or any(len(row) != 5 for row in devices) or any(len(row) != 3 for row in processes):
        raise ValueError("MANAGER_GPU_RESPONSE_INVALID")
    gpu = [{"uuid": row[0], "name": row[1], "total_mib": _memory(row[2]),
            "used_mib": _memory(row[3]), "free_mib": _memory(row[4])} for row in devices]
    allocations = []
    for row in processes:
        pid = int(row[1])
        if pid <= 0:
            raise ValueError("MANAGER_GPU_PROCESS_INVALID")
        allocations.append({"gpu_uuid": row[0], "pid": pid, "used_mib": _memory(row[2]),
                            "ownership": "UNKNOWN", "process_identity": _observe_process_identity(pid)})
    return {"devices": gpu, "processes": allocations}


def _ensure_private_lock_file(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("MANAGER_LOCK_INVALID")
    with open_private(path, "a+b"):
        pass
    _require_private_file(path)


class Manager:
    def __init__(self, config: ManagerConfig, *,
                 process_test_budget_provider: Callable[[str, str, str], dict] | None = None,
                 process_test_run_id: str | None = None,
                 machine_protected_gte_config: bool = False) -> None:
        self.config = config
        if machine_protected_gte_config and not config.isolated_real_managed:
            raise ValueError("MANAGER_PROTECTED_GTE_CONFIG_REQUIRES_REAL_MANAGED_MODE")
        self.machine_protected_gte_config = machine_protected_gte_config
        if process_test_budget_provider is not None:
            if not callable(process_test_budget_provider):
                raise ValueError("MANAGER_PROCESS_TEST_BUDGET_PROVIDER_INVALID")
            try:
                run_id = uuid.UUID(process_test_run_id).hex
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("MANAGER_PROCESS_TEST_ATTESTATION_REQUIRED") from exc
            if not config.isolated_real_managed:
                raise ValueError("MANAGER_PROCESS_TEST_BUDGET_REQUIRES_ISOLATED_REAL_MODE")
            self.process_test_budget_provider = process_test_budget_provider
            self.process_test_run_id = run_id
        else:
            if process_test_run_id is not None:
                raise ValueError("MANAGER_PROCESS_TEST_BUDGET_PROVIDER_REQUIRED")
            self.process_test_budget_provider = None
            self.process_test_run_id = None
        _require_private_directory(config.identity_directory)
        self.gte = load_config(
            config.gte_config,
            machine_protected=machine_protected_gte_config,
            authorized_sid=config.authorized_sid if machine_protected_gte_config else None,
        )
        _require_private_directory(self.gte.identity_directory)
        if config.isolated_synthetic_test and (
                self.gte.identity_directory == config.identity_directory
                or self.gte.model_directory != self.gte.identity_directory):
            raise ValueError("MANAGER_SYNTHETIC_ISOLATION_REQUIRED")
        if config.synthetic_fail_start and not config.isolated_synthetic_test:
            raise ValueError("MANAGER_SYNTHETIC_FAILURE_REQUIRES_ISOLATION")
        if config.isolated_real_managed and (config.isolated_synthetic_test
                                             or self.gte.identity_directory == config.identity_directory):
            raise ValueError("MANAGER_REAL_ISOLATION_REQUIRED")
        lock_path = config.identity_directory / "gpu-manager.lock"
        _ensure_private_lock_file(lock_path)
        self.lock = PrivateSingleInstanceLock(lock_path)
        self.lifecycle: LifecycleOperations | None = None

    def activate(self) -> None:
        if self.config.gte_minimum_free_mib is not None:
            adapter = GTEAdapter(self.gte, gpu_status, self.config.gte_minimum_free_mib,
                                 synthetic_config=self.config.gte_config if self.config.isolated_synthetic_test else None,
                                 synthetic_fail_start=self.config.synthetic_fail_start,
                                 real_managed_config=self.config.gte_config
                                 if self.config.isolated_real_managed else None,
                                 machine_protected_config=self.machine_protected_gte_config,
                                 authorized_sid=self.config.authorized_sid
                                 if self.machine_protected_gte_config else None,
                                 process_test_budget_provider=getattr(self, "process_test_budget_provider", None),
                                 process_test_run_id=getattr(self, "process_test_run_id", None))
            self.lifecycle = LifecycleOperations(
                self.config.identity_directory, self.config.gte_config, adapter,
                machine_protected_config=self.machine_protected_gte_config)

    def status(self) -> dict:
        if self.lifecycle is not None:
            return self.lifecycle.status()
        owner = self.gte.identity_directory / "r12c21-embedding-child-owned.json"
        if not owner.exists() and not owner.is_symlink():
            return {"model": "gte", "state": "UNKNOWN", "ownership": "UNCONFIRMED",
                    "reason": "MANAGER_HAS_NOT_ESTABLISHED_OWNERSHIP"}
        _require_private_file(owner)
        with owner.open("rb") as stream:
            data = stream.read(8193)
        if len(data) > 8192:
            raise ValueError("MANAGER_OWNERSHIP_RECORD_INVALID")
        records = [json.loads(line) for line in data.splitlines()]
        if not records or any(not isinstance(record, dict) for record in records):
            raise ValueError("MANAGER_OWNERSHIP_RECORD_INVALID")
        return {"model": "gte", "state": "NEEDS_OPERATOR", "ownership": "UNCONFIRMED",
                "reason": "MANAGER_CANNOT_RECONCILE_EXISTING_OWNER"}

    def request(self, request: object, *, diagnostic_started: float | None = None) -> dict:
        if not isinstance(request, dict) or not isinstance(request.get("operation"), str):
            return {"ok": False, "error": "INVALID_REQUEST"}
        operation = request["operation"]
        release_operation_id = request.get("operation_id") if operation == "release" else None
        if (_canonical_operation_id(release_operation_id) and diagnostic_started is not None
                and self.lifecycle is not None):
            self.lifecycle.record_release_stage(release_operation_id, "dispatcher_entered",
                                                diagnostic_started, "completed")
        if operation in MUTATIONS or operation == "operation":
            fields = ({"operation", "operation_id", "generation"}
                      if operation in {CANCEL_START, STOP, FAILED_START_CLOSE}
                      else {"operation", "operation_id"})
            if (set(request) != fields or not isinstance(request["operation_id"], str)
                    or (operation in {CANCEL_START, STOP, FAILED_START_CLOSE}
                        and not isinstance(request["generation"], str))):
                return {"ok": False, "error": "INVALID_REQUEST"}
            if self.lifecycle is None:
                return {"ok": False, "error": "GTE_LIFECYCLE_NOT_CONFIGURED"}
            if operation == "operation":
                return self.lifecycle.query(request["operation_id"])
            return self.lifecycle.submit(operation, request["operation_id"], request.get("generation"),
                                         diagnostic_started=diagnostic_started)
        if set(request) != {"operation"}:
            return {"ok": False, "error": "INVALID_REQUEST"}
        try:
            if operation == "reconcile_stop":
                if self.lifecycle is None or not isinstance(self.lifecycle.adapter, GTEAdapter):
                    return {"ok": False, "error": "GTE_LIFECYCLE_NOT_CONFIGURED"}
                return {"ok": True, "reconciliation": self.lifecycle.adapter.reconcile_stop()}
            if operation == "gpu":
                return {"ok": True, "gpu": gpu_status()}
            if operation in {"models", "status"}:
                return {"ok": True, "models": [self.status()]}
        except AdapterError as exc:
            return {"ok": False, "error": str(exc)}
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return {"ok": False, "error": "STATUS_UNAVAILABLE", "cause": type(exc).__name__}
        return {"ok": False, "error": "UNKNOWN_OPERATION"}


def _authorized_client(pipe, authorized_sid: str, require_admin: bool) -> bool:
    import win32api
    import win32con
    import win32security

    win32security.ImpersonateNamedPipeClient(pipe)
    try:
        token = win32security.OpenThreadToken(win32api.GetCurrentThread(), win32con.TOKEN_QUERY, True)
        try:
            sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
            groups = win32security.GetTokenInformation(token, win32security.TokenGroups)
            admins = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
            return (win32security.ConvertSidToStringSid(sid) == authorized_sid
                    and (not require_admin or (win32security.GetTokenInformation(token, win32security.TokenElevation)
                         and any(group == admins and attributes & win32con.SE_GROUP_ENABLED
                                 for group, attributes in groups))))
        finally:
            token.Close()
    finally:
        win32security.RevertToSelf()


def _pipe_security(sid_text: str):
    import pywintypes
    import win32security

    sid = win32security.ConvertStringSidToSid(sid_text)
    if win32security.ConvertSidToStringSid(sid) != sid_text:
        raise ValueError("MANAGER_SID_INVALID")
    acl = win32security.ACL()
    # Read/write data and attributes, READ_CONTROL and SYNCHRONIZE; no create-instance right.
    acl.AddAccessAllowedAce(win32security.ACL_REVISION, 0x00120183, sid)
    descriptor = win32security.SECURITY_DESCRIPTOR()
    descriptor.SetSecurityDescriptorDacl(1, acl, 0)
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    return attributes


def _read_request(pipe) -> bytes:
    import pywintypes
    import win32file

    deadline = time.monotonic() + PIPE_TIMEOUT
    while time.monotonic() < deadline:
        try:
            _, data = win32file.ReadFile(pipe, MAX_MESSAGE + 1)
            if len(data) > MAX_MESSAGE:
                raise ValueError("MANAGER_REQUEST_TOO_LARGE")
            return data
        except pywintypes.error as exc:
            if exc.winerror not in (232, 536):
                raise
            time.sleep(0.02)
    raise TimeoutError("MANAGER_REQUEST_TIMEOUT")


def serve(manager: Manager, stop_event=None, ready_event=None,
          startup_callback: Callable[[str], None] | None = None) -> None:
    if os.name != "nt":
        raise RuntimeError("MANAGER_REQUIRES_WINDOWS")
    import pywintypes
    import win32file
    import win32pipe

    if not manager.lock.acquire():
        raise RuntimeError("MANAGER_ALREADY_RUNNING")
    try:
        if startup_callback is not None:
            startup_callback("lock_acquired")
        _require_private_file(manager.config.identity_directory / "gpu-manager.lock")
        manager.activate()
        if startup_callback is not None:
            startup_callback("manager_activated")
        security = _pipe_security(manager.config.authorized_sid)
        if startup_callback is not None:
            startup_callback("pipe_security_ready")
        pipe = win32pipe.CreateNamedPipe(
            PIPE_NAME, win32pipe.PIPE_ACCESS_DUPLEX | 0x00080000,
            win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_NOWAIT | 0x8,
            1, MANAGER_MAX_RESPONSE, MAX_MESSAGE, 2000, security,
        )
        try:
            if startup_callback is not None:
                startup_callback("pipe_created")
            if ready_event is not None:
                ready_event.set()
            while stop_event is None or not stop_event.is_set():
                connected = False
                release_operation_id = None
                release_started = None
                release_stage = None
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
                    request_data = json.loads(data)
                    operation = request_data.get("operation") if isinstance(request_data, dict) else None
                    if operation == "release" and _canonical_operation_id(request_data.get("operation_id")):
                        release_operation_id = request_data["operation_id"]
                        release_started = time.monotonic()
                        if manager.lifecycle is not None:
                            manager.lifecycle.record_release_stage(
                                release_operation_id, "request_received", release_started, "completed")
                    mutation = isinstance(operation, str) and operation in MUTATIONS
                    if not _authorized_client(pipe, manager.config.authorized_sid, mutation):
                        response = {"ok": False, "error": "FORBIDDEN"}
                    else:
                        response = manager.request(request_data, diagnostic_started=release_started)
                    accepted_release = _release_is_accepted(response)
                    if (accepted_release and release_operation_id is not None
                            and manager.lifecycle is not None):
                        release_stage = "accepted_response_serialization"
                        manager.lifecycle.record_release_stage(
                            release_operation_id, release_stage, release_started, "started")
                    encoded = json.dumps(response).encode("utf-8")
                    if len(encoded) > MANAGER_MAX_RESPONSE:
                        encoded = b'{"ok":false,"error":"RESPONSE_TOO_LARGE"}'
                    if (accepted_release and release_operation_id is not None
                            and manager.lifecycle is not None):
                        manager.lifecycle.record_release_stage(
                            release_operation_id, release_stage, release_started, "completed")
                        release_stage = "accepted_response_send"
                        manager.lifecycle.record_release_stage(
                            release_operation_id, release_stage, release_started, "started")
                    win32file.WriteFile(pipe, encoded)
                    if (accepted_release and release_operation_id is not None
                            and manager.lifecycle is not None):
                        manager.lifecycle.record_release_stage(
                            release_operation_id, release_stage, release_started, "completed")
                        release_stage = None
                    if _read_request(pipe) != b"ACK":
                        raise ValueError("MANAGER_RESPONSE_NOT_ACKNOWLEDGED")
                except (OSError, ValueError, UnicodeError, TimeoutError, pywintypes.error) as exc:
                    if (release_operation_id is not None and release_stage is not None
                            and manager.lifecycle is not None):
                        manager.lifecycle.record_release_stage(
                            release_operation_id, release_stage, release_started, "failed", exc)
                    print(json.dumps({"event": "manager_request_error", "error": type(exc).__name__,
                                      "winerror": getattr(exc, "winerror", None)}), flush=True)
                finally:
                    if connected:
                        try:
                            win32pipe.DisconnectNamedPipe(pipe)
                        except pywintypes.error as exc:
                            if exc.winerror != 233:
                                raise
        finally:
            pipe.Close()
    finally:
        manager.lock.release()


def _verify_server_token(process, expected_sid: str) -> None:
    import win32con
    import win32security

    token = win32security.OpenProcessToken(process, win32con.TOKEN_QUERY)
    try:
        sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        groups = win32security.GetTokenInformation(token, win32security.TokenGroups)
        admins = win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None)
        if (win32security.ConvertSidToStringSid(sid) != expected_sid
                or not win32security.GetTokenInformation(token, win32security.TokenElevation)
                or not any(group == admins and attributes & win32con.SE_GROUP_ENABLED
                           for group, attributes in groups)):
            raise RuntimeError("MANAGER_SERVER_IDENTITY_MISMATCH")
    finally:
        token.Close()


def _server_process(pipe, expected: ServerIdentity):
    import ctypes
    from ctypes import wintypes

    import win32api
    import win32con

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_pid = kernel.GetNamedPipeServerProcessId
    get_pid.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    get_pid.restype = wintypes.BOOL
    actual_pid = wintypes.ULONG()
    if not get_pid(int(pipe), ctypes.byref(actual_pid)):
        raise ctypes.WinError(ctypes.get_last_error())
    if actual_pid.value != expected.pid:
        raise RuntimeError("MANAGER_SERVER_PID_MISMATCH")
    process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, actual_pid.value)
    verified = False
    try:
        image, created = windows_process_identity(actual_pid.value)
        if image != os.path.normcase(os.path.abspath(expected.image)) or created != expected.created:
            raise RuntimeError("MANAGER_SERVER_PROCESS_MISMATCH")
        _verify_server_token(process, expected.sid)
        verified = True
        return process
    finally:
        if not verified:
            process.Close()


def request(operation: str, operation_id: str | None = None, *, server: ServerIdentity,
            generation: str | None = None) -> dict:
    if os.name != "nt":
        raise RuntimeError("MANAGER_REQUIRES_WINDOWS")
    import pywintypes
    import win32con
    import win32file
    import win32pipe
    import win32security

    win32pipe.WaitNamedPipe(PIPE_NAME, int(PIPE_TIMEOUT * 1000))
    impersonation_flags = win32con.SECURITY_SQOS_PRESENT | (win32security.SecurityImpersonation << 16)
    handle = win32file.CreateFile(PIPE_NAME, 0x00120183, 0, None, win32con.OPEN_EXISTING,
                                  impersonation_flags, None)
    process = None
    try:
        process = _server_process(handle, server)
        win32pipe.SetNamedPipeHandleState(handle, win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_NOWAIT,
                                         None, None)
        payload = {"operation": operation}
        if operation_id is not None:
            payload["operation_id"] = operation_id
        if generation is not None:
            payload["generation"] = generation
        win32file.WriteFile(handle, json.dumps(payload).encode("utf-8"))
        deadline = time.monotonic() + PIPE_TIMEOUT
        while time.monotonic() < deadline:
            try:
                _, data = win32file.ReadFile(handle, MANAGER_MAX_RESPONSE + 1)
                if len(data) > MANAGER_MAX_RESPONSE:
                    raise ValueError("MANAGER_RESPONSE_TOO_LARGE")
                result = json.loads(data)
                if not isinstance(result, dict):
                    raise ValueError("MANAGER_RESPONSE_INVALID")
                win32file.WriteFile(handle, b"ACK")
                return result
            except pywintypes.error as exc:
                if exc.winerror not in (232, 536):
                    raise
                time.sleep(0.02)
        raise TimeoutError("MANAGER_RESPONSE_TIMEOUT")
    finally:
        handle.Close()
        if process is not None:
            process.Close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--config", type=Path)
    action.add_argument("--request", choices=["gpu", "models", "status", "operation", "reconcile_stop", *sorted(MUTATIONS)])
    parser.add_argument("--operation-id", help="client-generated UUID in 32-character lowercase hexadecimal")
    parser.add_argument("--generation", help="resume operation ID whose startup is to be cancelled")
    parser.add_argument("--server-identity", type=Path, help="private, independently verified server identity JSON")
    args = parser.parse_args()
    if args.request is not None:
        if (args.request in MUTATIONS or args.request == "operation") != (args.operation_id is not None):
            parser.error("--operation-id is required only for lifecycle operations and operation queries")
        if (args.request in {CANCEL_START, STOP}) != (args.generation is not None):
            parser.error("--generation is required only for cancel_start and stop")
        if args.server_identity is None:
            parser.error("--server-identity is required for requests")
        _require_private_file(args.server_identity)
        server = ServerIdentity.model_validate_json(args.server_identity.read_text(encoding="utf-8"))
        response = request(args.request, args.operation_id, server=server, generation=args.generation)
        print(json.dumps(response), flush=True)
        if response.get("ok") is not True:
            raise SystemExit(1)
        return
    _require_private_file(args.config)
    config = ManagerConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
    serve(Manager(config))


if __name__ == "__main__":
    main()
