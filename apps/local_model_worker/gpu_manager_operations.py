"""Durable, serialized operations for the manager's one registered adapter."""

import hashlib
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from apps.local_model_worker.config import _require_private_file
from apps.local_model_worker.gpu_gte_adapter import (
    AdapterError,
    GTEAdapter,
    windows_process_identity,
)
from apps.local_model_worker.gpu_supervisor_control import _exception_diagnostics
from apps.local_model_worker.private_file import PrivateSingleInstanceLock, open_private
from apps.local_model_worker.r12c_claim_admission import ClaimAdmissionError
from apps.local_model_worker.r12c_embedding_service import MAINTENANCE_FILE

OPERATIONS = {"pause": "pause_admission", "drain": "drain", "release": "release", "resume": "resume"}
CANCEL_START = "cancel_start"
STOP = "stop"
FAILED_START_CLOSE = "failed_start_close"
CANCEL_CONTROL_OVERHEAD_SECONDS = 35
_RELEASE_DIAGNOSTICS_QUEUE: queue.Queue[tuple[Path, dict]] = queue.Queue(maxsize=4096)
_RELEASE_DIAGNOSTICS_START_LOCK = threading.Lock()
_RELEASE_DIAGNOSTICS_THREAD: threading.Thread | None = None
_ABSOLUTE_PATH = re.compile(r"(?i)(?:[a-z]:[\\/]|\\\\[^\\/\s]+[\\/]|/(?:[^/\s]+/)+)[^\s\"']*")


def _owned_process_is_live(identity: tuple[int, str, str]) -> bool:
    from apps.local_model_worker.r12c_embedding_supervisor import _process_exists

    pid, image, created = identity
    if not _process_exists(pid):
        return False
    return windows_process_identity(pid) == (image, created)


def _sanitize_operation_diagnostics(diagnostics: dict) -> None:
    def sanitize(value) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "file" and isinstance(item, str):
                    value[key] = item.replace("\\", "/").rsplit("/", 1)[-1]
                elif key in {"error", "message", "error_message"} and isinstance(item, str):
                    value[key] = _ABSOLUTE_PATH.sub("<path>", item)[:2048]
                else:
                    sanitize(item)
        elif isinstance(value, list):
            for item in value:
                sanitize(item)

    sanitize(diagnostics)


class _LifecycleRLock:
    _POLL_SECONDS = 0.05
    _DIAGNOSTIC_THRESHOLD_SECONDS = 0.25

    def __init__(self, report) -> None:
        self._lock = threading.RLock()
        self._metadata_lock = threading.Lock()
        self._local = threading.local()
        self._report = report
        self._owner: dict | None = None
        self._depth = 0
        self._acquired_at: float | None = None

    @staticmethod
    def _caller() -> tuple[str, int, str, str | None, str | None]:
        frame = sys._getframe(1)
        while frame is not None and frame.f_code.co_name in {"acquire", "__enter__"}:
            frame = frame.f_back
        function = frame.f_code.co_name if frame is not None else "UNKNOWN"
        line = frame.f_lineno if frame is not None else 0
        operation_id = None
        stage = None
        current = frame
        for _ in range(4):
            if current is None:
                break
            if operation_id is None:
                candidate = current.f_locals.get("operation_id")
                if isinstance(candidate, str):
                    operation_id = candidate
            candidate_stage = current.f_locals.get("phase", current.f_locals.get("operation"))
            if stage is None and isinstance(candidate_stage, str):
                stage = candidate_stage
            current = current.f_back
        return function, line, threading.current_thread().name, operation_id, stage

    def _emit(self, operation_id: str | None, stage: str, started: float,
              details: dict, *, outcome: str = "completed") -> None:
        if operation_id is None:
            return
        try:
            self._report(operation_id, stage, started, outcome, details=details)
        except (OSError, RuntimeError, TypeError, ValueError):
            return

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if timeout < -1 or (not blocking and timeout != -1):
            raise ValueError("can't specify a timeout for a non-blocking call")
        function, line, thread_name, operation_id, stage = self._caller()
        thread_id = threading.get_ident()
        wait_started = time.monotonic()
        caller = {"thread_id": thread_id, "thread_name": thread_name,
                  "lifecycle_stage": stage or function, "callsite": f"{function}:{line}"}
        with self._metadata_lock:
            wait_owner = dict(self._owner) if self._owner is not None else None
        self._emit(operation_id, "lifecycle_lock_wait_started", wait_started,
                   {**caller, "owner_at_wait_start": wait_owner}, outcome="started")
        if not blocking:
            acquired = self._lock.acquire(False)
        else:
            deadline = None if timeout < 0 else wait_started + timeout
            acquired = False
            threshold_reported = False
            while not acquired:
                remaining = self._POLL_SECONDS
                if deadline is not None:
                    remaining = min(remaining, max(0.0, deadline - time.monotonic()))
                acquired = self._lock.acquire(timeout=remaining)
                if (not acquired and not threshold_reported
                        and time.monotonic() - wait_started >= self._DIAGNOSTIC_THRESHOLD_SECONDS):
                    with self._metadata_lock:
                        owner = dict(self._owner) if self._owner is not None else None
                        depth = self._depth
                        held_ms = (round((time.monotonic() - self._acquired_at) * 1000, 3)
                                   if self._acquired_at is not None else None)
                    self._emit(operation_id, "lifecycle_lock_wait_snapshot", wait_started,
                               {**caller, "wait_ms": round((time.monotonic() - wait_started) * 1000, 3),
                                "owner": owner, "owner_depth": depth, "owner_held_ms": held_ms})
                    threshold_reported = True
                if deadline is not None and time.monotonic() >= deadline and not acquired:
                    break
        if not acquired:
            self._emit(operation_id, "lifecycle_lock_acquire_failed", wait_started,
                       {**caller, "wait_ms": round((time.monotonic() - wait_started) * 1000, 3),
                        "owner_at_wait_start": wait_owner}, outcome="failed")
            return False
        acquired_at = time.monotonic()
        with self._metadata_lock:
            if self._owner is not None and self._owner.get("thread_id") == thread_id:
                self._depth += 1
            else:
                self._owner = {**caller, "operation_id": operation_id}
                self._depth = 1
                self._acquired_at = acquired_at
            depth = self._depth
            owner_before = dict(self._owner)
        stack = getattr(self._local, "stack", None)
        if stack is None:
            stack = self._local.stack = []
        stack.append((operation_id, wait_started, acquired_at, caller, owner_before))
        self._emit(operation_id, "lifecycle_lock_acquired", wait_started,
                   {**caller, "wait_ms": round((acquired_at - wait_started) * 1000, 3),
                    "owner_at_wait_start": wait_owner, "owner": owner_before,
                    "owner_depth": depth})
        return True

    def release(self) -> None:
        stack = getattr(self._local, "stack", [])
        entry = stack[-1] if stack else None
        with self._metadata_lock:
            self._lock.release()
            if self._depth > 1:
                self._depth -= 1
                outermost = False
                held_ms = 0.0
            else:
                held_ms = (round((time.monotonic() - self._acquired_at) * 1000, 3)
                           if self._acquired_at is not None else 0.0)
                self._depth = 0
                self._owner = None
                self._acquired_at = None
                outermost = True
        if entry is not None:
            stack.pop()
            operation_id, _, acquired_at, caller, _ = entry
            if outermost:
                self._emit(operation_id, "lifecycle_lock_released", acquired_at,
                           {**caller, "held_ms": held_ms})

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.release()


def _write_release_diagnostics() -> None:
    while True:
        path, event = _RELEASE_DIAGNOSTICS_QUEUE.get()
        try:
            if path.is_symlink():
                raise ValueError("MANAGER_DIAGNOSTICS_INVALID")
            with open_private(path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(event, separators=(",", ":"), ensure_ascii=True) + "\n")
                stream.flush()
        except (OSError, ValueError, RuntimeError) as diagnostic_error:
            print(json.dumps({"event": "release_stage_diagnostic_write_failed",
                              "operation_id": event["operation_id"],
                              "error_type": type(diagnostic_error).__name__}), flush=True)
        finally:
            _RELEASE_DIAGNOSTICS_QUEUE.task_done()


class LifecycleOperations:
    def __init__(self, directory: Path, config_reference: Path, adapter: GTEAdapter, *,
                 machine_protected_config: bool = False) -> None:
        self.path = directory / "gpu-manager-operations.jsonl"
        self.release_diagnostics_path = directory / "gpu-manager-release-stages.jsonl"
        self.config_reference = str(config_reference)
        if machine_protected_config:
            if (not isinstance(adapter, GTEAdapter) or not adapter.machine_protected_config
                    or adapter.real_managed_config != config_reference):
                raise ValueError("MANAGER_MACHINE_PROTECTED_CONFIG_NOT_VERIFIED")
        else:
            _require_private_file(config_reference)
        self.config_sha256 = hashlib.sha256(config_reference.read_bytes()).hexdigest()
        self.adapter = adapter
        self.manager_instance_id = uuid.uuid4().hex
        if isinstance(self.adapter, GTEAdapter):
            self.adapter.manager_instance_id = self.manager_instance_id
        self.lock = _LifecycleRLock(self.record_release_stage)
        self._stage_local = threading.local()
        self.operations: dict[str, dict] = {}
        self.operation_aliases: dict[str, str] = {}
        self.busy = False
        self.blocked = False
        self.current_id: str | None = None
        self._finalizing: set[str] = set()
        self.cancel_id: str | None = None
        self.stop_id: str | None = None
        self.stop_reservation: str | None = None
        self.recovery: dict | None = None
        self._offline_failed_start_service: dict | None = None
        self._load()
        if (not self.blocked and getattr(self.adapter, "remote_supervisor", None) is None
                and getattr(self.adapter, "terminal_status", None) is None):
            self._check_unowned()
        self.adapter.on_ownership = self._ownership
        if isinstance(self.adapter, GTEAdapter):
            self.adapter.on_cancel_phase = self._cancel_phase
            self.adapter.on_supervisor = self._supervisor_created

    def _check_unowned(self) -> None:
        directory = self.adapter.config.identity_directory
        for name in ("r12c21-embedding-child-owned.json", "r12c21-embedding-supervisor.stop"):
            path = directory / name
            if path.exists() or path.is_symlink():
                self.blocked = True
                self.recovery = {"reason": "UNOWNED_GTE_MARKER"}
                return
        maintenance = directory / MAINTENANCE_FILE
        if maintenance.exists() or maintenance.is_symlink():
            if not self.adapter.maintenance_owned or self.adapter.maintenance_generation is None:
                self.blocked = True
                self.recovery = {"reason": "UNOWNED_GTE_MARKER"}
                return
            try:
                from apps.local_model_worker.r12c_embedding_supervisor import _verify_maintenance_owner
                _verify_maintenance_owner(directory, self.adapter.maintenance_generation)
            except (OSError, RuntimeError, ValueError):
                self.blocked = True
                self.recovery = {"reason": "UNOWNED_GTE_MARKER"}
                return
        for name in ("r12c21-embedding-supervisor.lock", "embedding-service.lock"):
            path = directory / name
            if path.is_symlink():
                raise ValueError("MANAGER_GTE_LOCK_INVALID")
            if path.exists():
                _require_private_file(path)
                lock = PrivateSingleInstanceLock(path)
                if not lock.acquire():
                    self.blocked = True
                    self.recovery = {"reason": "UNOWNED_GTE_LOCK_HELD"}
                    return
                lock.release()

    def _append(self, record: dict) -> None:
        stage_context = getattr(self._stage_local, "context", None)
        if self.path.is_symlink():
            raise ValueError("MANAGER_JOURNAL_INVALID")
        if self.path.exists():
            _require_private_file(self.path)
        record = {"time_unix": time.time(), "manager_instance_id": self.manager_instance_id,
                  "config_reference": self.config_reference, "config_sha256": self.config_sha256, **record}
        with open_private(self.path, "a", encoding="utf-8") as stream:
            _require_private_file(self.path)
            stream.write(json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n")
            if stage_context is not None:
                operation_id, started = stage_context
                self.record_release_stage(operation_id, "accepted_audit_flush", started, "started")
            stream.flush()
            if stage_context is not None:
                operation_id, started = stage_context
                self.record_release_stage(operation_id, "accepted_audit_flush", started, "completed")
                self.record_release_stage(operation_id, "accepted_audit_fsync", started, "started")
            os.fsync(stream.fileno())
            if stage_context is not None:
                operation_id, started = stage_context
                self.record_release_stage(operation_id, "accepted_audit_fsync", started, "completed")

    def record_release_stage(self, operation_id: str, stage: str, started: float,
                             outcome: str, exc: BaseException | None = None,
                             *, details: dict | None = None) -> None:
        if not isinstance(operation_id, str):
            return
        adapter = self.adapter
        snapshot = getattr(adapter, "remote_snapshot", None)
        identity = getattr(adapter, "remote_identity", None)
        instance_id = (snapshot.get("instance_id") if isinstance(snapshot, dict) else None)
        if not isinstance(instance_id, str) and identity is not None:
            instance_id = getattr(identity, "instance_id", None)
        generation = getattr(adapter, "generation", None)
        if not isinstance(generation, str):
            generation = "UNKNOWN"
        event = {
            "operation_id": operation_id,
            "instance_id": instance_id if isinstance(instance_id, str) else "UNKNOWN",
            "generation": generation,
            "stage": stage,
            "elapsed_ms": round(max(0.0, time.monotonic() - started) * 1000, 3),
            "outcome": outcome,
            "error_type": type(exc).__name__ if exc is not None else None,
            "error_summary": "details redacted" if exc is not None else None,
        }
        if details:
            event.update(details)
        global _RELEASE_DIAGNOSTICS_THREAD
        try:
            with _RELEASE_DIAGNOSTICS_START_LOCK:
                if _RELEASE_DIAGNOSTICS_THREAD is None or not _RELEASE_DIAGNOSTICS_THREAD.is_alive():
                    _RELEASE_DIAGNOSTICS_THREAD = threading.Thread(
                        target=_write_release_diagnostics, name="gpu-manager-release-diagnostics", daemon=True)
                    _RELEASE_DIAGNOSTICS_THREAD.start()
            _RELEASE_DIAGNOSTICS_QUEUE.put_nowait((self.release_diagnostics_path, event))
        except (RuntimeError, queue.Full) as diagnostic_error:
            print(json.dumps({"event": "release_stage_diagnostic_queue_failed",
                              "operation_id": operation_id,
                              "error_type": type(diagnostic_error).__name__}), flush=True)

    @staticmethod
    def flush_release_diagnostics() -> None:
        _RELEASE_DIAGNOSTICS_QUEUE.join()

    def _load(self) -> None:
        if self.path.is_symlink():
            raise ValueError("MANAGER_JOURNAL_INVALID")
        if not self.path.exists():
            return
        _require_private_file(self.path)
        latest = None
        last_owned_service = None
        last_supervisor_service = None
        created_supervisors: dict[str, dict] = {}
        latest_start_generation = None
        pending_preparation: str | None = None
        with self.path.open("r", encoding="utf-8") as stream:
            for line in stream:
                if not line.endswith("\n"):
                    raise ValueError("MANAGER_JOURNAL_INCOMPLETE")
                record = json.loads(line)
                if (not isinstance(record, dict) or record.get("config_reference") != self.config_reference
                        or record.get("config_sha256") != self.config_sha256):
                    raise ValueError("MANAGER_JOURNAL_CONFIG_MISMATCH")
                operation_id = record.get("operation_id")
                event = record.get("event")
                if not isinstance(operation_id, str) or event not in {
                        "accepted", "supervisor", "owned", "progress", "finished", "preparing",
                        "preparation_rejected", "operation_joined"}:
                    raise ValueError("MANAGER_JOURNAL_INVALID")
                if event == "preparing":
                    if (operation_id in self.operations or record.get("operation") not in {STOP, "release"}
                            or not isinstance(record.get("generation"), str)):
                        raise ValueError("MANAGER_JOURNAL_INVALID")
                    self.operations[operation_id] = {
                        "operation_id": operation_id, "operation": record["operation"],
                        "generation": record["generation"], "status": "INTERRUPTED",
                        "phase": "STOP_PREPARATION_INTERRUPTED", "accepted_at": None,
                        "result": {"error": "OPERATION_ACCEPTANCE_UNCONFIRMED"},
                    }
                    pending_preparation = operation_id
                    continue
                latest = record
                service = record.get("service")
                if isinstance(service, dict) and service.get("process_identity"):
                    last_owned_service = service
                if event == "preparation_rejected":
                    previous = self.operations.get(operation_id)
                    if (previous is None or previous.get("phase") != "STOP_PREPARATION_INTERRUPTED"
                            or previous.get("operation") != record.get("operation")
                            or previous.get("generation") != record.get("generation")
                            or not isinstance(record.get("error"), str)):
                        raise ValueError("MANAGER_JOURNAL_INVALID")
                    previous.update({"status": "REJECTED", "phase": "STOP_NOT_ACCEPTED",
                                     "result": {"error": record["error"]}})
                    if pending_preparation == operation_id:
                        pending_preparation = None
                    continue
                if record["event"] == "accepted":
                    previous = self.operations.get(operation_id)
                    if (record.get("operation") not in {*OPERATIONS, CANCEL_START, STOP, FAILED_START_CLOSE}
                            or (previous is not None and (
                                previous.get("phase") != "STOP_PREPARATION_INTERRUPTED"
                                or previous.get("operation") != record.get("operation")
                                or previous.get("generation") != record.get("generation")))):
                        raise ValueError("MANAGER_JOURNAL_INVALID")
                    if pending_preparation == operation_id:
                        pending_preparation = None
                    startup_generation = record.get("startup_generation")
                    if (startup_generation is not None and
                            (record["operation"] != "resume" or startup_generation != operation_id)):
                        raise ValueError("MANAGER_JOURNAL_START_GENERATION_INVALID")
                    if startup_generation is not None:
                        latest_start_generation = startup_generation
                    self.operations[operation_id] = {"operation_id": operation_id,
                                                     "operation": record["operation"], "status": "INTERRUPTED",
                                                     "accepted_at": record.get("time_unix"),
                                                     **({"generation": record.get("generation")}
                                                        if record["operation"] in {
                                                            CANCEL_START, STOP, "release", FAILED_START_CLOSE
                                                        } else {})}
                    if record["operation"] == CANCEL_START:
                        self.operations[operation_id]["phase"] = "CANCEL_ACCEPTED"
                    elif record["operation"] in {STOP, "release"}:
                        self.operations[operation_id]["phase"] = "STOP_ACCEPTED"
                elif event == "operation_joined":
                    joined_operation_id = record.get("joined_operation_id")
                    operation = self.operations.get(operation_id)
                    if (operation is None or operation.get("operation") != STOP
                            or operation.get("status") not in {"RUNNING", "INTERRUPTED"}
                            or operation.get("phase") not in {"STOP_ACCEPTED", "STOP_DELIVERED", "PROCESS_EXITED"}
                            or not isinstance(operation.get("generation"), str)
                            or record.get("generation") != operation.get("generation")
                            or not isinstance(joined_operation_id, str)
                            or joined_operation_id == operation_id
                            or joined_operation_id in self.operations
                            or joined_operation_id in self.operation_aliases):
                        raise ValueError("MANAGER_JOURNAL_OPERATION_JOIN_INVALID")
                    self.operation_aliases[joined_operation_id] = operation_id
                elif operation_id not in self.operations:
                    raise ValueError("MANAGER_JOURNAL_INVALID")
                elif record["event"] == "supervisor":
                    if (self.operations[operation_id]["operation"] != "resume" or not isinstance(service, dict)
                            or service.get("generation") != operation_id
                            or (record.get("stop_result_protocol") is not None
                                and (type(record["stop_result_protocol"]) is not int
                                     or record["stop_result_protocol"] not in {1, 2}))):
                        raise ValueError("MANAGER_JOURNAL_SUPERVISOR_INVALID")
                    created_supervisors[operation_id] = {**service, "stop_result_protocol": record.get("stop_result_protocol")}
                elif record["event"] == "progress":
                    operation = self.operations[operation_id]["operation"]
                    allowed = ({"CANCEL_DELIVERED", "STOP_ACKNOWLEDGED", "PROCESS_EXITED", "GPU_RELEASE_CONFIRMED"}
                               if operation == CANCEL_START else {"STOP_DELIVERED", "PROCESS_EXITED"}
                               if operation in {STOP, "release"} else set())
                    if record.get("phase") not in allowed:
                        raise ValueError("MANAGER_JOURNAL_INVALID")
                    self.operations[operation_id]["phase"] = record["phase"]
                elif record["event"] == "finished":
                    result = record.get("result")
                    finished_status = record["status"]
                    if (self.operations[operation_id]["operation"] in {STOP, CANCEL_START, "release"} and isinstance(result, dict)
                            and result.get("process_exit") == "CONFIRMED"):
                        if type(result.get("stop_calls")) is not int or result["stop_calls"] != 1 or type(result.get("exit_code")) is not int:
                            raise ValueError("MANAGER_JOURNAL_STOP_RESULT_INVALID")
                        evidence = result.get("process_evidence")
                        supervisor_record = created_supervisors.get(self.operations[operation_id].get("generation"))
                        synthetic = isinstance(supervisor_record, dict) and supervisor_record.get("synthetic") is True
                        expected_gpu = "NOT_APPLICABLE" if synthetic else "UNCONFIRMED"
                        expected_result_gpu = expected_gpu
                        if (not synthetic and self.operations[operation_id]["operation"] == "release"
                                and self._gpu_release_confirmed(result)):
                            expected_result_gpu = "CONSISTENT"
                        evidence_confirmed = (
                            isinstance(supervisor_record, dict)
                            and type(supervisor_record.get("stop_result_protocol")) is int
                            and supervisor_record["stop_result_protocol"] == 2
                            and type(supervisor_record.get("synthetic")) is bool
                            and type(result.get("process_evidence_protocol")) is int
                            and result.get("process_evidence_protocol") == 2 and isinstance(evidence, dict)
                            and type(evidence.get("process_evidence_protocol")) is int
                            and evidence.get("process_evidence_protocol") == 2
                            and evidence.get("exit_observed") == "CONFIRMED"
                            and evidence.get("os_identity_verified") == "CONFIRMED"
                            and evidence.get("os_identity_persisted") is True
                            and evidence.get("process_exit") == "CONFIRMED"
                            and evidence.get("stop_status") == "SUCCEEDED"
                            and evidence.get("gpu_release") == expected_gpu
                            and result.get("gpu_release") == expected_result_gpu
                            and type(evidence.get("stop_calls")) is int and evidence["stop_calls"] == 1
                            and type(evidence.get("exit_code")) is int and evidence["exit_code"] == result["exit_code"]
                            and isinstance(evidence.get("child_identity"), list)
                            and len(evidence["child_identity"]) == 3
                            and isinstance(evidence.get("child_sid"), str)
                            and bool(evidence["child_sid"])
                            and (not synthetic
                                 or (evidence.get("process_release") == "VERIFIED"
                                     and evidence.get("descendants") == "VERIFIED_NONE"
                                     and evidence.get("descendants_source") == "WINDOWS_TOOLHELP_SNAPSHOT"
                                     and evidence.get("descendant_pids") == []
                                     and evidence.get("missing_evidence") == []))
                        )
                        if evidence_confirmed:
                            self.operations[operation_id]["phase"] = "PROCESS_EXITED"
                        else:
                            result = {**result, "process_exit": "UNCONFIRMED",
                                      "process_release": "UNCONFIRMED",
                                      "error": "STOP_PROCESS_EVIDENCE_UNCONFIRMED"}
                            finished_status = "INTERRUPTED"
                    self.operations[operation_id].update({"status": record["status"],
                                                           "result": self._public_result(result),
                                                           "finished_at": record.get("time_unix")})
                    self.operations[operation_id]["status"] = finished_status
                if (record["event"] == "owned" and isinstance(service, dict)
                        and isinstance(service.get("supervisor_identity"), dict)
                        and self.operations[operation_id]["operation"] == "resume"
                        and service.get("generation") == operation_id):
                    last_supervisor_service = service
        if latest is not None:
            latest_operation = self.operations.get(latest.get("operation_id"), {})
            latest_result = latest_operation.get("result")
            if (latest.get("event") == "finished"
                    and latest_operation.get("operation") == FAILED_START_CLOSE
                    and latest_operation.get("status") == "SUCCEEDED"
                    and isinstance(latest_result, dict)
                    and latest_result.get("state") == "FAILED_START_CLOSED"):
                self.adapter.state = "STOPPED"
                self.adapter.generation = latest_operation.get("generation")
                self.adapter.maintenance_owned = True
                self.adapter.maintenance_generation = latest_operation.get("generation")
                self.blocked = False
                self.recovery = {"reason": "FAILED_START_CLOSED",
                                 "generation": latest_operation.get("generation")}
                latest = None
        if latest is not None:
            self.blocked = True
            latest_operation = self.operations[latest["operation_id"]]
            matching_owner = (last_supervisor_service is not None and last_owned_service is not None
                              and (latest_start_generation is None
                                   or last_supervisor_service.get("generation") == latest_start_generation)
                              and (latest_start_generation not in created_supervisors or
                                   all(created_supervisors[latest_start_generation].get(key) == last_supervisor_service.get(key)
                                       for key in ("supervisor_identity", "supervisor_pid", "supervisor_pipe", "generation")))
                              and all(last_supervisor_service.get(key) == last_owned_service.get(key)
                                      for key in ("supervisor_identity", "supervisor_pid", "process_identity",
                                                  "generation", "instance_id")))
            failed_start = self.operations.get(latest_start_generation) if latest_start_generation else None
            if (matching_owner and failed_start is not None
                    and failed_start.get("operation") == "resume"
                    and failed_start.get("status") == "FAILED"
                    and failed_start.get("operation_id") == latest_start_generation
                    and last_supervisor_service.get("synthetic") is False):
                self._offline_failed_start_service = dict(last_supervisor_service)
                self.adapter.generation = latest_start_generation
                self.adapter.state = "NEEDS_OPERATOR"
                self.adapter.maintenance_owned = True
                self.adapter.maintenance_generation = latest_start_generation
            stop_operations = [item for item in self.operations.values()
                               if item["operation"] in {STOP, CANCEL_START, "release"}
                               and item.get("phase") in {"STOP_ACCEPTED", "STOP_DELIVERED", "PROCESS_EXITED"}
                               and item.get("generation") == latest_start_generation]
            candidate = stop_operations[0] if len(stop_operations) == 1 else None
            if (isinstance(self.adapter, GTEAdapter) and matching_owner and candidate is not None
                    and (latest_operation is candidate or
                         (latest_operation["operation"] == "resume" and latest["operation_id"] == latest_start_generation))):
                supervisor_identity = last_supervisor_service.get("supervisor_identity", {})
                supervisor_pid = supervisor_identity.get("pid") if isinstance(supervisor_identity, dict) else None
                try:
                    supervisor_image = supervisor_identity.get("image") if isinstance(supervisor_identity, dict) else None
                    supervisor_created = supervisor_identity.get("created") if isinstance(supervisor_identity, dict) else None
                    if (type(supervisor_pid) is not int or supervisor_pid <= 0
                            or not isinstance(supervisor_image, str) or not supervisor_image
                            or not isinstance(supervisor_created, str) or not supervisor_created):
                        raise ValueError("STOP_SUPERVISOR_IDENTITY_INVALID")
                    offline = not _owned_process_is_live((supervisor_pid, supervisor_image, supervisor_created))
                    if not offline:
                        self.recovery = self._reconcile(last_supervisor_service, allow_reconnection=True)
                        if self.recovery.get("reason") != "SUPERVISOR_RECONNECTED":
                            candidate.update({"status": "INTERRUPTED", "result": {"error": "STOP_RECONCILIATION_UNCONFIRMED"}})
                    else:
                        synthetic = last_supervisor_service.get("synthetic") is True
                        result = candidate.get("result")
                        if (candidate["status"] == "INTERRUPTED"
                                and (candidate.get("phase") != "PROCESS_EXITED" or not isinstance(result, dict)
                                     or result.get("process_evidence_protocol") != 2)):
                            raise ValueError("STOP_DURABILITY_ACK_UNAVAILABLE")
                        self._restore_stopped(last_supervisor_service, result, candidate,
                                              require_terminal=(candidate["status"] == "INTERRUPTED" or
                                                                created_supervisors.get(latest_start_generation, {}).get("stop_result_protocol") == 2),
                                              manager_registered=latest_start_generation in created_supervisors)
                        if candidate["status"] == "INTERRUPTED":
                            if not synthetic and candidate["operation"] != CANCEL_START:
                                result["error"] = "GTE_GPU_RELEASE_UNCONFIRMED"
                            candidate.update({"status": "SUCCEEDED" if synthetic or candidate["operation"] == CANCEL_START else "FAILED",
                                              "result": result, "phase": "PROCESS_EXITED"})
                        if candidate["operation"] == CANCEL_START:
                            self.cancel_id = candidate["operation_id"]
                        else:
                            self.stop_id = candidate["operation_id"]
                        self.blocked = self.adapter.state == "NEEDS_OPERATOR"
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    self.recovery = {"reason": "STOP_RECONCILIATION_UNCONFIRMED", "error": str(exc)}
                    candidate.update({"status": "INTERRUPTED", "result": {"error": "STOP_RECONCILIATION_UNCONFIRMED"}})
            elif matching_owner:
                self.recovery = self._reconcile(last_supervisor_service, allow_reconnection=True)
                if candidate is not None and self.recovery.get("reason") != "SUPERVISOR_RECONNECTED":
                    candidate.update({"status": "INTERRUPTED", "result": {"error": "STOP_RECONCILIATION_UNCONFIRMED"}})
            else:
                self.recovery = self._reconcile(last_owned_service)
                if candidate is not None:
                    candidate.update({"status": "INTERRUPTED", "result": {"error": "STOP_RECONCILIATION_UNCONFIRMED"}})
            if self.recovery.get("reason") == "SUPERVISOR_RECONNECTED":
                self.blocked = False
                for item in self.operations.values():
                    if item["operation"] == CANCEL_START and item.get("generation") == self.adapter.generation:
                        self.cancel_id = item["operation_id"]
                    if (item["operation"] in {STOP, "release"}
                            and item.get("phase") in {"STOP_ACCEPTED", "STOP_DELIVERED", "PROCESS_EXITED"}
                            and item.get("generation") == self.adapter.generation):
                        self.stop_id = item["operation_id"]
                if any(item["status"] == "INTERRUPTED" and item["operation"] in {"pause", "drain", "resume"}
                       and item["operation_id"] != self.adapter.generation for item in self.operations.values()):
                    self.blocked = True
                    self.recovery["reason"] = "LIFECYCLE_RECONCILIATION_UNCONFIRMED"
            self.recovery["interrupted_operations"] = [
                {"operation_id": item["operation_id"], "operation": item["operation"]}
                for item in self.operations.values() if item["status"] == "INTERRUPTED"
            ]
        if pending_preparation is not None:
            self.blocked = True
            self.recovery = {"reason": "STOP_PREPARATION_INTERRUPTED",
                             "operation_id": pending_preparation}

    def _restore_stopped(self, service: object, result: object, operation: dict, *, require_terminal: bool = False,
                         manager_registered: bool = True) -> None:
        restored = self._validate_stopped(service, result, operation, require_terminal=require_terminal,
                                           manager_registered=manager_registered)
        self._apply_stopped(restored)

    @staticmethod
    def _gpu_release_confirmed(result: object) -> bool:
        if not isinstance(result, dict) or result.get("gpu_release") != "CONSISTENT":
            return False
        process_evidence = result.get("process_evidence")
        release_evidence = result.get("gpu_release_evidence")
        child_identity = process_evidence.get("child_identity") if isinstance(process_evidence, dict) else None
        if (not isinstance(process_evidence, dict) or process_evidence.get("process_exit") != "CONFIRMED"
                or not isinstance(child_identity, list) or len(child_identity) != 3
                or type(child_identity[0]) is not int or not all(isinstance(value, str) for value in child_identity[1:])
                or not isinstance(release_evidence, dict)
                or not isinstance(release_evidence.get("before"), dict)
                or not isinstance(release_evidence.get("after"), dict)):
            return False
        verified = GTEAdapter._release_evidence(
            release_evidence["before"], release_evidence["after"], tuple(child_identity),
            process_exit_confirmed=True)
        return verified["gpu_release"] == "CONSISTENT" and verified == release_evidence

    def _validate_stopped(self, service: object, result: object, operation: dict, *, require_terminal: bool = False,
                          manager_registered: bool = True) -> dict:
        from apps.local_model_worker.gpu_supervisor_control import SupervisorIdentity, _uuid
        from apps.local_model_worker.r12c_embedding_supervisor import _verify_maintenance_owner

        synthetic = isinstance(service, dict) and service.get("synthetic") is True
        expected_gpu = "NOT_APPLICABLE" if synthetic else "UNCONFIRMED"
        expected_result_gpu = expected_gpu
        is_release = isinstance(operation, dict) and operation.get("operation") == "release"
        if not synthetic and is_release and self._gpu_release_confirmed(result):
            expected_result_gpu = "CONSISTENT"
        process_evidence = result.get("process_evidence") if isinstance(result, dict) else None
        if (not isinstance(service, dict) or not isinstance(result, dict)
                or result.get("process_exit") != "CONFIRMED" or result.get("gpu_release") != expected_result_gpu
                or type(result.get("exit_code")) is not int or result["exit_code"] != 0
                or type(result.get("stop_calls")) is not int or result["stop_calls"] != 1
                or type(result.get("process_evidence_protocol")) is not int
                or result.get("process_evidence_protocol") != 2
                or not isinstance(process_evidence, dict)
                or process_evidence.get("os_identity_persisted") is not True
                or type(process_evidence.get("process_evidence_protocol")) is not int
                or process_evidence.get("process_evidence_protocol") != 2
                or process_evidence.get("exit_observed") != "CONFIRMED"
                or process_evidence.get("os_identity_verified") != "CONFIRMED"
                or process_evidence.get("process_exit") != "CONFIRMED"
                or process_evidence.get("stop_status") != "SUCCEEDED"
                or (synthetic and (process_evidence.get("process_release") != "VERIFIED"
                                   or process_evidence.get("descendants") != "VERIFIED_NONE"
                                   or process_evidence.get("descendants_source") != "WINDOWS_TOOLHELP_SNAPSHOT"
                                   or process_evidence.get("descendant_pids") != []
                                   or process_evidence.get("missing_evidence") != []))
                or (not synthetic and (service.get("synthetic") is not False
                                       or self.adapter.real_managed_config is None))
                or service.get("generation") != operation.get("generation")):
            raise ValueError("STOP_EVIDENCE_INVALID")
        identity_data = service.get("supervisor_identity")
        if not isinstance(identity_data, dict):
            raise ValueError("STOP_SUPERVISOR_IDENTITY_INVALID")
        identity = SupervisorIdentity(**identity_data)
        child = service.get("process_identity")
        if (identity.generation != operation["generation"] or identity.pid != service.get("supervisor_pid")
                or identity.pipe_name != service.get("supervisor_pipe")
                or not isinstance(child, (list, tuple)) or len(child) != 3 or type(child[0]) is not int
                or child[0] <= 0 or not all(isinstance(value, str) and value for value in child[1:])
                or process_evidence.get("child_identity") != list(child)
                or process_evidence.get("child_sid") in {None, "", "NOT_RECORDED"}):
            raise ValueError("STOP_PROCESSES_UNCONFIRMED")
        if (_owned_process_is_live((identity.pid, identity.image, identity.created))
                or _owned_process_is_live(tuple(child))):
            raise ValueError("STOP_PROCESSES_UNCONFIRMED")
        directory = self.adapter.config.identity_directory
        _verify_maintenance_owner(directory, identity.generation)
        owner = directory / "r12c21-embedding-child-owned.json"
        if owner.exists() or owner.is_symlink():
            raise ValueError("STOP_OWNERSHIP_RETAINED")
        for name in ("r12c21-embedding-supervisor.lock", "embedding-service.lock"):
            path = directory / name
            if path.is_symlink():
                raise ValueError("STOP_LOCK_INVALID")
            if path.exists():
                _require_private_file(path)
                lock = PrivateSingleInstanceLock(path)
                if not lock.acquire():
                    raise ValueError("STOP_LOCK_HELD")
                lock.release()
        audit = directory / f"gpu-supervisor-{identity.instance_id}.jsonl"
        _require_private_file(audit)
        with audit.open("r", encoding="utf-8") as stream:
            lines = list(stream)
        if any(not line.endswith("\n") for line in lines):
            raise ValueError("STOP_SUPERVISOR_AUDIT_INCOMPLETE")
        records = [json.loads(line) for line in lines]
        if (not records or any(not isinstance(item, dict) or item.get("instance_id") != identity.instance_id
                               or item.get("generation") != identity.generation for item in records)):
            raise ValueError("STOP_SUPERVISOR_AUDIT_INVALID")
        created = [item for item in records if item.get("event") == "supervisor_created"]
        owned = [item for item in records if item.get("event") == "child_owned"]
        requested = [item for item in records if item.get("event") == "stop_requested"]
        executed = [item for item in records if item.get("event") == "stop_executing"]
        exited = [item for item in records if item.get("event") == "process_exited"]
        joined = [item for item in records if item.get("event") == "stop_joined"
                  and item.get("operation_id") == operation["operation_id"]
                  and item.get("source") == "manager"]
        armed = [item for item in records if item.get("event") == "cleanup_armed"]
        failed = [item for item in records if item.get("event") == "startup_failed"]
        cleanup = service.get("cleanup_operation_id")
        stop_operation = requested[0].get("operation_id") if len(requested) == 1 else None
        cleanup_alias = (_uuid(cleanup) and stop_operation == cleanup
                         and requested[0].get("source") == "startup_cleanup"
                         and len(joined) >= 1
                         and all(item.get("stop_operation_id") == cleanup
                                 and records.index(item) > records.index(requested[0]) for item in joined)
                         and len(armed) == 1 and armed[0].get("operation_id") == cleanup
                         and len(failed) == 1
                         and records.index(armed[0]) < records.index(requested[0])
                         and records.index(failed[0]) < records.index(requested[0]))
        if (len(created) != 1 or any(created[0].get(key) != value for key, value in {
                "pid": identity.pid, "image": identity.image, "created": identity.created,
                "sid": identity.sid, "elevated": identity.elevated}.items())
                or len(owned) != 1 or owned[0].get("child_identity") != list(child)
                or owned[0].get("child_sid") != process_evidence.get("child_sid")
                or owned[0].get("identity_source") != "POPEN_HANDLE_AND_TOKEN"
                or not isinstance(owned[0].get("recorded_utc"), str) or not owned[0]["recorded_utc"]
                or owned[0].get("model_instance_id") != service.get("instance_id")
                or len(requested) != 1 or (stop_operation != operation["operation_id"] and not cleanup_alias)
                or (stop_operation == operation["operation_id"] and requested[0].get("source") != "manager")
                or len(executed) != 1 or executed[0].get("operation_id") != stop_operation
                or executed[0].get("child_identity") != list(child)
                or len(exited) != 1 or exited[0].get("operation_id") != stop_operation
                or type(exited[0].get("exit_code")) is not int or exited[0]["exit_code"] != 0
                or type(exited[0].get("stop_calls")) is not int or exited[0]["stop_calls"] != 1
                or not (records.index(created[0]) < records.index(owned[0]) < records.index(requested[0])
                        < records.index(executed[0]) < records.index(exited[0]))):
            raise ValueError("STOP_SUPERVISOR_AUDIT_MISMATCH")
        persisted = [item for item in records if item.get("event") == "stop_result_persisted"]
        protocol = created[0].get("stop_result_protocol")
        if protocol is not None and (type(protocol) is not int or protocol != 2):
            raise ValueError("STOP_RESULT_PROTOCOL_INVALID")
        if protocol != 2:
            raise ValueError("STOP_RESULT_UNAVAILABLE")
        terminal_reconciliation = None
        set_terminal_reconciliation = False
        if protocol == 2:
            if (not manager_registered or created[0].get("synthetic") is not synthetic
                    or (synthetic and self.adapter.synthetic_config is None)
                    or (not synthetic and self.adapter.synthetic_config is not None)):
                raise ValueError("STOP_INSTANCE_MODE_MISMATCH")
            if len(persisted) != 1 or any(item.get("event") == "stop_unconfirmed" for item in records):
                raise ValueError("STOP_RESULT_UNAVAILABLE")
            terminal = persisted[0]
            evidence = terminal.get("reconciliation")
            if (not isinstance(evidence, dict) or terminal.get("operation_id") != stop_operation
                    or terminal.get("stop_status") != "SUCCEEDED"
                    or terminal.get("admission_state") not in {"PAUSED", "DRAINED"}
                    or records.index(terminal) <= records.index(exited[0])
                    or evidence.get("instance_id") != identity.instance_id
                    or evidence.get("generation") != identity.generation
                    or evidence.get("supervisor_identity") != identity_data
                    or evidence.get("operation_id") != stop_operation
                    or evidence.get("child_identity") != list(child)
                    or evidence.get("service_identity") != list(child)
                    or evidence.get("launcher_exit") != "EXITED" or evidence.get("service_exit") != "EXITED"
                    or type(evidence.get("exit_code")) is not int or evidence["exit_code"] != 0
                    or type(evidence.get("service_exit_code")) is not int or evidence["service_exit_code"] != 0
                    or type(evidence.get("stop_calls")) is not int or evidence["stop_calls"] != 1
                    or evidence.get("process_evidence_protocol") != 2
                    or evidence.get("os_identity_persisted") is not True
                    or evidence.get("child_sid") != process_evidence.get("child_sid")
                    or owned[0].get("child_sid") != process_evidence.get("child_sid")
                    or evidence.get("exit_observed") != "CONFIRMED"
                    or evidence.get("os_identity_verified") != "CONFIRMED"
                    or evidence.get("process_exit") != "CONFIRMED"
                    or evidence.get("stop_status") != "SUCCEEDED"
                    or evidence.get("gpu_release") != expected_gpu
                    or evidence.get("evidence_status") != "EXIT_OBSERVED"
                    or (synthetic and evidence.get("missing_evidence") != [])
                    or (synthetic and (evidence.get("process_release") != "VERIFIED"
                                       or evidence.get("descendants") != "VERIFIED_NONE"
                                       or evidence.get("descendants_source") != "WINDOWS_TOOLHELP_SNAPSHOT"
                                       or evidence.get("descendant_pids") != []))
                    or exited[0].get("child_identity") != list(child)
                    or exited[0].get("child_sid") != process_evidence.get("child_sid")
                    or exited[0].get("service_identity") != list(child)
                    or exited[0].get("launcher_exit") != "EXITED"
                    or exited[0].get("service_exit") != "EXITED"
                    or type(exited[0].get("service_exit_code")) is not int or exited[0]["service_exit_code"] != 0
                    or exited[0].get("process_exit") != "CONFIRMED"
                    or exited[0].get("os_identity_verified") != "CONFIRMED"
                    or exited[0].get("exit_observed") != "CONFIRMED"
                    or exited[0].get("stop_status") != "SUCCEEDED"
                    or (synthetic and (exited[0].get("process_release") != "VERIFIED"
                                       or exited[0].get("descendants") != "VERIFIED_NONE"
                                       or exited[0].get("descendant_pids") != []))
                    or exited[0].get("gpu_release") != expected_gpu):
                raise ValueError("STOP_RESULT_INVALID")
            if not synthetic:
                registered = [item for item in records if item.get("event") == "service_identity_confirmed"]
                if (len(registered) != 1 or registered[0].get("lineage") != "SAME_PROCESS_AS_LAUNCHER"
                        or registered[0].get("model_instance_id") != service.get("instance_id")
                        or registered[0].get("child_identity") != list(child)
                        or registered[0].get("service_identity") != list(child)
                        or records.index(registered[0]) >= records.index(exited[0])):
                    raise ValueError("STOP_SERVICE_EXIT_UNCONFIRMED")
            terminal_reconciliation = dict(evidence)
            set_terminal_reconciliation = True
        elif persisted:
            raise ValueError("STOP_RESULT_PROTOCOL_INVALID")

        release_verified = not synthetic and is_release and expected_result_gpu == "CONSISTENT"
        state = "SUSPENDED" if synthetic or release_verified else "NEEDS_OPERATOR"
        return {
            "terminal_reconciliation": terminal_reconciliation,
            "set_terminal_reconciliation": set_terminal_reconciliation,
            "child": tuple(child),
            "generation": identity.generation,
            "state": state,
            "terminal_status": {**service, "state": state,
                                "instance_stopped": "CONFIRMED" if synthetic else "UNCONFIRMED",
                                "process_exit": "CONFIRMED", "service_exit": "CONFIRMED",
                                "process_release": process_evidence.get("process_release", "UNCONFIRMED"),
                                "os_identity_verified": process_evidence.get("os_identity_verified", "UNCONFIRMED"),
                                "descendants": process_evidence.get("descendants", "UNKNOWN"),
                                "gpu_release": expected_result_gpu, "restart_allowed": synthetic or release_verified},
            "stop_operation": operation["operation_id"] if operation["operation"] in {STOP, "release"} else None,
            "cancel_operation": operation["operation_id"] if operation["operation"] not in {STOP, "release"} else None,
            "recovery_reason": ("SYNTHETIC_STOP_CONFIRMED" if synthetic else
                                "GTE_GPU_RELEASE_CONFIRMED" if release_verified else "GPU_RELEASE_UNCONFIRMED"),
        }

    def _apply_stopped(self, restored: dict) -> None:
        if restored["set_terminal_reconciliation"]:
            self.adapter.terminal_reconciliation = restored["terminal_reconciliation"]
        self.adapter.remote_supervisor = None
        self.adapter.remote_identity = None
        self.adapter.remote_snapshot = None
        self.adapter.process_identity = restored["child"]
        self.adapter.generation = restored["generation"]
        self.adapter.maintenance_owned = True
        self.adapter.maintenance_generation = restored["generation"]
        self.adapter.state = restored["state"]
        self.adapter.terminal_status = restored["terminal_status"]
        if restored["stop_operation"] is not None:
            self.stop_id = restored["stop_operation"]
        if restored["cancel_operation"] is not None:
            self.cancel_id = restored["cancel_operation"]
        self.recovery = {"reason": restored["recovery_reason"],
                         "maintenance_generation": restored["generation"]}

    def _verify_cleanup_exit(self, service: dict, snapshot: dict) -> None:
        from apps.local_model_worker.gpu_supervisor_control import SupervisorIdentity, _uuid

        identity = SupervisorIdentity(**service["supervisor_identity"])
        cleanup = service.get("cleanup_operation_id")
        child = service.get("process_identity")
        if (not _uuid(cleanup) or snapshot.get("operation_id") != cleanup
                or type(snapshot.get("exit_code")) is not int or snapshot["exit_code"] != 0
                or type(snapshot.get("stop_calls")) is not int or snapshot["stop_calls"] != 1):
            raise ValueError("CLEANUP_EXIT_UNCONFIRMED")
        path = self.adapter.config.identity_directory / f"gpu-supervisor-{identity.instance_id}.jsonl"
        _require_private_file(path)
        with path.open("r", encoding="utf-8") as stream:
            lines = list(stream)
        if any(not line.endswith("\n") for line in lines):
            raise ValueError("CLEANUP_AUDIT_INCOMPLETE")
        records = [json.loads(line) for line in lines]
        if any(not isinstance(item, dict) or item.get("instance_id") != identity.instance_id
               or item.get("generation") != identity.generation for item in records):
            raise ValueError("CLEANUP_AUDIT_INVALID")
        def one(event: str) -> dict:
            found = [item for item in records if item.get("event") == event]
            if len(found) != 1:
                raise ValueError("CLEANUP_AUDIT_MISMATCH")
            return found[0]
        created, owned = one("supervisor_created"), one("child_owned")
        armed, failed = one("cleanup_armed"), one("startup_failed")
        requested, executed, exited = one("stop_requested"), one("stop_executing"), one("process_exited")
        if (any(created.get(key) != value for key, value in {
                "pid": identity.pid, "image": identity.image, "created": identity.created,
                "sid": identity.sid, "elevated": identity.elevated}.items())
                or owned.get("child_identity") != list(child)
                or owned.get("model_instance_id") != service.get("instance_id")
                or armed.get("operation_id") != cleanup
                or requested.get("operation_id") != cleanup or requested.get("source") != "startup_cleanup"
                or executed.get("operation_id") != cleanup or executed.get("child_identity") != list(child)
                or exited.get("operation_id") != cleanup
                or type(exited.get("exit_code")) is not int or exited["exit_code"] != 0
                or type(exited.get("stop_calls")) is not int or exited["stop_calls"] != 1
                or not (records.index(created) < records.index(owned) < records.index(armed)
                        < records.index(requested) < records.index(executed) < records.index(exited))
                or not records.index(failed) < records.index(requested)):
            raise ValueError("CLEANUP_AUDIT_MISMATCH")

    def _reconcile(self, service: object, *, allow_reconnection: bool = False) -> dict:
        evidence = {"reason": "SUPERVISOR_CONTROL_CHANNEL_NOT_RECOVERABLE", "identity": "UNKNOWN",
                    "supervisor_identity": "UNKNOWN",
                    "ownership_record": "UNKNOWN", "supervisor_lock": "UNKNOWN", "health": "NOT_CHECKED"}
        if not isinstance(service, dict):
            return evidence
        identity = service.get("process_identity")
        if isinstance(identity, (tuple, list)) and len(identity) == 3 and type(identity[0]) is int:
            try:
                evidence["identity"] = (
                    "MATCH"
                    if windows_process_identity(identity[0]) == tuple(identity[1:])
                    else "MISMATCH"
                )
            except (OSError, RuntimeError):
                evidence["identity"] = "UNAVAILABLE"
        supervisor_identity = service.get("supervisor_identity")
        supervisor_pid = service.get("supervisor_pid")
        if (isinstance(supervisor_identity, dict) and type(supervisor_pid) is int
                and supervisor_identity.get("pid") == supervisor_pid
                and isinstance(supervisor_identity.get("image"), str)
                and isinstance(supervisor_identity.get("created"), str)):
            try:
                evidence["supervisor_identity"] = (
                    "MATCH"
                    if windows_process_identity(supervisor_pid)
                    == (supervisor_identity["image"], supervisor_identity["created"])
                    else "MISMATCH"
                )
            except (OSError, RuntimeError):
                evidence["supervisor_identity"] = "UNAVAILABLE"
        owner = self.adapter.config.identity_directory / "r12c21-embedding-child-owned.json"
        if owner.is_symlink():
            evidence["ownership_record"] = "INVALID"
        elif not owner.exists():
            evidence["ownership_record"] = "ABSENT"
        else:
            try:
                _require_private_file(owner)
                with owner.open("rb") as stream:
                    content = stream.read(8193)
                if len(content) > 8192:
                    raise ValueError("MANAGER_OWNERSHIP_RECORD_INVALID")
                records = [json.loads(line) for line in content.splitlines()]
                expected = service.get("instance_id")
                supervisor_pid = service.get("supervisor_pid")
                match = (len(records) == 2 and isinstance(records[0], dict) and isinstance(records[1], dict)
                         and expected is not None and records[0].get("instance_id") == expected
                         and records[1].get("instance_id") == expected
                         and records[0].get("supervisor_pid") == supervisor_pid
                         and isinstance(identity, (tuple, list)) and len(identity) == 3
                         and records[1].get("child_pid") == identity[0])
                evidence["ownership_record"] = "MATCH" if match else "MISMATCH"
            except (OSError, ValueError, TypeError):
                evidence["ownership_record"] = "UNAVAILABLE"
        path = self.adapter.config.identity_directory / "r12c21-embedding-supervisor.lock"
        if path.is_symlink():
            evidence["supervisor_lock"] = "INVALID"
        elif not path.exists():
            evidence["supervisor_lock"] = "ABSENT"
        else:
            try:
                _require_private_file(path)
                lock = PrivateSingleInstanceLock(path)
                if lock.acquire():
                    lock.release()
                    evidence["supervisor_lock"] = "FREE"
                else:
                    evidence["supervisor_lock"] = "HELD"
            except (OSError, ValueError):
                evidence["supervisor_lock"] = "UNAVAILABLE"
        live = (evidence["supervisor_identity"] == "MATCH" and evidence["ownership_record"] == "MATCH"
                and evidence["supervisor_lock"] == "HELD")
        exited = (evidence["identity"] == "UNAVAILABLE" and evidence["ownership_record"] == "ABSENT"
                  and evidence["supervisor_lock"] == "FREE")
        if (allow_reconnection and isinstance(service.get("supervisor_identity"), dict) and (live or exited)):
            try:
                snapshot = self.adapter.inspect_supervisor_reconnection(service)
                if exited:
                    if snapshot.get("phase") != "PROCESS_EXITED":
                        raise ValueError("CLEANUP_EXIT_UNCONFIRMED")
                    self._verify_cleanup_exit(service, snapshot)
                elif snapshot.get("phase") == "PROCESS_EXITED":
                    raise ValueError("CLEANUP_OWNERSHIP_CHANGED")
                self.adapter.attach_supervisor(service, snapshot)
                evidence.update({"reason": "SUPERVISOR_RECONNECTED",
                                 "supervisor_pid": snapshot["supervisor_pid"],
                                 "supervisor_instance_id": snapshot["instance_id"],
                                 "supervisor_phase": snapshot["phase"]})
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                evidence.update({"reason": "SUPERVISOR_RECONNECTION_UNCONFIRMED",
                                 "reconnect_error": type(exc).__name__})
        return evidence

    def _ownership(self, service: dict) -> None:
        with self.lock:
            if self.current_id is None:
                raise RuntimeError("MANAGER_OPERATION_MISSING")
            self._append({"event": "owned", "operation_id": self.current_id, "service": service})

    def _supervisor_created(self, service: dict) -> None:
        with self.lock:
            if self.current_id is None or service.get("generation") != self.current_id:
                raise RuntimeError("MANAGER_OPERATION_MISSING")
            service = {**service, "synthetic": self.adapter.synthetic_config is not None}
            self._append({"event": "supervisor", "operation_id": self.current_id, "service": service,
                          "stop_result_protocol": 2})

    def _cancel_phase(self, phase: str) -> bool:
        with self.lock:
            if self.cancel_id is None or self.operations[self.cancel_id]["status"] != "RUNNING":
                return False
            try:
                self._append({"event": "progress", "operation_id": self.cancel_id, "phase": phase,
                              "service": self.adapter.status()})
                self.operations[self.cancel_id]["phase"] = phase
                return True
            except (OSError, ValueError):
                self.blocked = True
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE_DURING_CANCEL"}
                return False

    @staticmethod
    def _public_result(result: object) -> object:
        if isinstance(result, dict) and "gpu_release" in result:
            return {key: value for key, value in result.items() if key not in {"before", "after"}}
        return result

    def status(self) -> dict:
        remote = None
        with self.lock:
            if (isinstance(self.adapter, GTEAdapter) and self.adapter.remote_supervisor is not None
                    and (self.adapter.remote_snapshot or {}).get("phase") != "PROCESS_EXITED"):
                remote = (self.adapter.remote_supervisor, self.adapter.remote_identity,
                          self.adapter.generation)
        if remote is not None:
            try:
                snapshot = self.adapter.remote_request("STATUS")
            except (OSError, RuntimeError, ValueError) as exc:
                with self.lock:
                    if (self.adapter.remote_supervisor is remote[0]
                            and self.adapter.remote_identity is remote[1]
                            and self.adapter.generation == remote[2]):
                        self.blocked = True
                        self.recovery = {"reason": "SUPERVISOR_STATUS_UNCONFIRMED",
                                         "error": type(exc).__name__}
            else:
                with self.lock:
                    if (self.adapter.remote_supervisor is remote[0]
                            and self.adapter.remote_identity is remote[1]
                            and self.adapter.generation == remote[2]):
                        if snapshot.get("phase") in {"FAILED", "NEEDS_OPERATOR", "PROCESS_EXITED"}:
                            self.adapter.state = "NEEDS_OPERATOR"
                        elif not isinstance(snapshot.get("lifecycle_action"), dict):
                            self.adapter._update_remote_state(snapshot)
        with self.lock:
            service = self.adapter.status()
            if self.blocked:
                service = {**service, "state": "NEEDS_OPERATOR", "recovery": self.recovery,
                           **({"restart_allowed": False} if "restart_allowed" in service else {})}
            elif self.recovery is not None:
                service = {**service, "recovery": self.recovery}
            return {"model": "gte", **service, "operation_in_progress": self.busy}

    def query(self, operation_id: str) -> dict:
        with self.lock:
            root_operation_id = self.operation_aliases.get(operation_id, operation_id)
            record = self.operations.get(root_operation_id)
            if record is None:
                return {"ok": False, "error": "OPERATION_NOT_FOUND"}
            result = {"ok": True, "operation": dict(record)}
            if root_operation_id != operation_id:
                result.update({"joined_operation_id": operation_id, "joined_to": root_operation_id})
            return result

    @staticmethod
    def _release_pending_response(record: dict) -> dict:
        return {"ok": True, "accepted": False, "pending": True, "operation": dict(record)}

    def _queue_release_preparation_locked(self, operation_id: str, generation: str, started: float,
                                          *, recovering: bool = False) -> dict:
        record = self.operations.get(operation_id)
        if recovering:
            if (record is None or record.get("operation") != "release"
                    or record.get("phase") != "STOP_PREPARATION_INTERRUPTED"
                    or record.get("generation") != generation
                    or not self.blocked or self.recovery is None
                    or self.recovery.get("reason") != "STOP_PREPARATION_INTERRUPTED"):
                return {"ok": False, "error": "STOP_PREPARATION_RECOVERY_UNAVAILABLE"}
            record.update({"status": "PREPARING", "phase": "RELEASE_PREPARING"})
            record.pop("result", None)
        else:
            record = {"operation_id": operation_id, "operation": "release", "generation": generation,
                      "status": "PREPARING", "phase": "RELEASE_PREPARING", "accepted_at": None}
            self.operations[operation_id] = record
        self.stop_reservation = operation_id
        self.busy = True
        self.current_id = operation_id
        worker = threading.Thread(
            target=self._stop,
            args=(operation_id, generation),
            kwargs={"operation": "release", "diagnostic_started": started,
                    "pre_reserved": True, "preparation_durable": recovering,
                    "recovery_retry": recovering},
            name=f"gpu-manager-release-{operation_id[:8]}", daemon=True,
        )
        try:
            worker.start()
        except RuntimeError:
            self.stop_reservation = None
            self.busy = False
            self.current_id = None
            if recovering:
                record.update({"status": "INTERRUPTED", "phase": "STOP_PREPARATION_INTERRUPTED",
                               "result": {"error": "OPERATION_ACCEPTANCE_UNCONFIRMED"}})
            else:
                self.operations.pop(operation_id, None)
            return {"ok": False, "error": "STOP_THREAD_START_FAILED"}
        return self._release_pending_response(record)

    def _remote_cancel_allowed(self) -> bool:
        return (isinstance(self.adapter, GTEAdapter) and self.adapter.remote_supervisor is not None
                and (not self.blocked or (self.recovery is not None
                                          and self.recovery.get("reason") == "OPERATION_REQUIRES_OPERATOR")))

    def _claim_admission(self):
        if not isinstance(self.adapter, GTEAdapter) or self.adapter.real_managed_config is None:
            return None
        from apps.local_model_worker.r12c_embedding_supervisor import load_config
        from apps.local_model_worker.r12c_claim_admission import ClaimAdmissionFile

        try:
            config = load_config(
                self.adapter.real_managed_config,
                machine_protected=self.adapter.machine_protected_config,
                authorized_sid=self.adapter.authorized_sid,
            )
        except (OSError, ValueError, RuntimeError) as exc:
            raise AdapterError("GTE_REAL_MANAGED_ADMISSION_UNCONFIRMED") from exc
        if not config.worker_id or config.claim_admission_file is None:
            raise AdapterError("GTE_REAL_MANAGED_ADMISSION_UNCONFIRMED")
        return ClaimAdmissionFile(config.claim_admission_file, config.worker_id)

    def _validate_offline_failed_start(self, generation: str) -> tuple[dict, Path]:
        from apps.local_model_worker.gpu_supervisor_control import SupervisorIdentity, _uuid
        from apps.local_model_worker.r12c_embedding_supervisor import (
            _process_exists, _verify_maintenance_owner, _windows_loopback_listeners,
        )

        service = self._offline_failed_start_service
        if not isinstance(service, dict) or service.get("generation") != generation:
            raise AdapterError("FAILED_START_CLOSE_OFFLINE_HISTORY_UNAVAILABLE")
        failure = self.operations.get(generation)
        if (not isinstance(failure, dict) or failure.get("operation") != "resume"
                or failure.get("status") != "FAILED" or failure.get("operation_id") != generation):
            raise AdapterError("FAILED_START_CLOSE_START_FAILURE_UNCONFIRMED")
        identity_data = service.get("supervisor_identity")
        child_data = service.get("process_identity")
        if not isinstance(identity_data, dict) or not isinstance(child_data, (list, tuple)):
            raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_UNCONFIRMED")
        try:
            identity = SupervisorIdentity(**identity_data)
        except (TypeError, ValueError) as exc:
            raise AdapterError("FAILED_START_CLOSE_SUPERVISOR_IDENTITY_INVALID") from exc
        child = tuple(child_data)
        if (identity.generation != generation or identity.pid != service.get("supervisor_pid")
                or identity.pipe_name != service.get("supervisor_pipe")
                or not _uuid(service.get("instance_id"))
                or len(child) != 3 or type(child[0]) is not int or child[0] <= 0
                or not all(isinstance(value, str) and value for value in child[1:])
                or service.get("synthetic") is not False):
            raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_MISMATCH")
        if _process_exists(identity.pid) or _process_exists(child[0]):
            raise AdapterError("FAILED_START_CLOSE_PROCESS_STILL_PRESENT")

        directory = self.adapter.config.identity_directory
        owner = directory / "r12c21-embedding-child-owned.json"
        if owner.is_symlink() or not owner.exists():
            raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_MARKER_UNCONFIRMED")
        try:
            _require_private_file(owner)
            with owner.open("rb") as stream:
                content = stream.read(8193)
            if len(content) > 8192 or any(not line.endswith(b"\n") for line in content.splitlines(keepends=True)):
                raise ValueError("ownership marker size or framing invalid")
            records = [json.loads(line) for line in content.splitlines()]
        except (OSError, ValueError, TypeError) as exc:
            raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_MARKER_INVALID") from exc
        if (len(records) != 2 or not all(isinstance(record, dict) for record in records)
                or records[0].get("instance_id") != service.get("instance_id")
                or records[0].get("supervisor_pid") != identity.pid
                or records[1].get("instance_id") != service.get("instance_id")
                or records[1].get("child_pid") != child[0]):
            raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_MARKER_MISMATCH")

        stop_marker = directory / "r12c21-embedding-supervisor.stop"
        if stop_marker.exists() or stop_marker.is_symlink():
            raise AdapterError("FAILED_START_CLOSE_STOP_MARKER_PRESENT")
        try:
            _verify_maintenance_owner(directory, generation)
        except (OSError, RuntimeError, ValueError) as exc:
            raise AdapterError("FAILED_START_CLOSE_MAINTENANCE_OWNER_MISMATCH") from exc
        for name in ("r12c21-embedding-supervisor.lock", "embedding-service.lock"):
            path = directory / name
            if path.is_symlink():
                raise AdapterError("FAILED_START_CLOSE_LOCK_INVALID")
            if path.exists():
                try:
                    _require_private_file(path)
                    lock = PrivateSingleInstanceLock(path)
                    if not lock.acquire():
                        raise AdapterError("FAILED_START_CLOSE_LOCK_HELD")
                    lock.release()
                except (OSError, ValueError, RuntimeError) as exc:
                    raise AdapterError("FAILED_START_CLOSE_LOCK_UNCONFIRMED") from exc
        audit = directory / f"gpu-supervisor-{identity.instance_id}.jsonl"
        try:
            _require_private_file(audit)
            with audit.open("rb") as stream:
                audit_content = stream.read(65537)
            if (len(audit_content) > 65536
                    or any(not line.endswith(b"\n") for line in audit_content.splitlines(keepends=True))):
                raise ValueError("supervisor audit size or framing invalid")
            lines = audit_content.decode("utf-8").splitlines()
            events = [json.loads(line) for line in lines]
        except (OSError, ValueError, TypeError) as exc:
            raise AdapterError("FAILED_START_CLOSE_SUPERVISOR_AUDIT_INVALID") from exc
        event_names = [event.get("event") for event in events if isinstance(event, dict)]
        cleanup_id = service.get("cleanup_operation_id")
        created_events = [event for event in events if isinstance(event, dict)
                          and event.get("event") == "supervisor_created"]
        child_events = [event for event in events if isinstance(event, dict)
                        and event.get("event") == "child_owned"]
        failed_events = [event for event in events if isinstance(event, dict)
                         and event.get("event") == "startup_failed"]
        unconfirmed_events = [event for event in events if isinstance(event, dict)
                              and event.get("event") == "stop_unconfirmed"]
        if (len(events) != len(event_names)
                or any(event.get("generation") != generation or event.get("instance_id") != identity.instance_id
                       for event in events)
                or len(created_events) != 1
                or any(created_events[0].get(key) != value for key, value in {
                    "pid": identity.pid, "image": identity.image, "created": identity.created,
                    "sid": identity.sid, "elevated": identity.elevated}.items())
                or len(child_events) != 1
                or child_events[0].get("child_identity") != list(child)
                or child_events[0].get("model_instance_id") != service.get("instance_id")
                or len(failed_events) != 1 or failed_events[0].get("operation_id") != generation
                or len(unconfirmed_events) != 1
                or unconfirmed_events[0].get("operation_id") != cleanup_id
                or unconfirmed_events[0].get("stop_calls") != 0
                or event_names[-1] != "stop_unconfirmed"):
            raise AdapterError("FAILED_START_CLOSE_SUPERVISOR_AUDIT_MISMATCH")
        try:
            listeners = _windows_loopback_listeners(self.adapter.config.port)
        except (OSError, RuntimeError) as exc:
            raise AdapterError("FAILED_START_CLOSE_PORT_STATE_UNCONFIRMED") from exc
        if listeners:
            raise AdapterError("FAILED_START_CLOSE_PORT_STILL_LISTENING")
        return {"identity": identity, "child": child, "service": service}, owner

    def _close_failed_start_locked(self, operation_id: str, generation: str | None) -> dict:
        adapter = self.adapter
        if not isinstance(adapter, GTEAdapter) or adapter.real_managed_config is None:
            return {"ok": False, "error": "GTE_LIFECYCLE_NOT_CONFIGURED"}
        if generation is None or generation != adapter.generation:
            return {"ok": False, "error": "GENERATION_MISMATCH"}
        offline_service = None
        offline_owner = None
        if adapter.remote_supervisor is None:
            if adapter.state != "NEEDS_OPERATOR":
                return {"ok": False, "error": "FAILED_START_CLOSE_SUPERVISOR_UNAVAILABLE"}
            try:
                offline_service, offline_owner = self._validate_offline_failed_start(generation)
            except AdapterError as exc:
                return {"ok": False, "error": str(exc)}
        elif (adapter.state != "NEEDS_OPERATOR" or adapter.remote_identity is None
              or adapter.remote_snapshot is None):
            return {"ok": False, "error": "FAILED_START_CLOSE_SUPERVISOR_UNAVAILABLE"}
        if (offline_service is None and
                (adapter.remote_identity.generation != generation
                 or adapter.remote_snapshot.get("generation") != generation
                 or adapter.remote_snapshot.get("instance_id") != adapter.remote_identity.instance_id
                 or adapter.remote_snapshot.get("phase") != "NEEDS_OPERATOR")):
            return {"ok": False, "error": "FAILED_START_CLOSE_OWNERSHIP_MISMATCH"}
        if (self.busy or self.current_id is not None or self.stop_reservation is not None
                or self._finalizing or any(
                    item.get("status") == "RUNNING" and item.get("generation") == generation
                    for item in self.operations.values())):
            return {"ok": False, "error": "FAILED_START_CLOSE_OPERATION_IN_PROGRESS"}
        try:
            claim_state = self._claim_admission().require_closed_and_idle()
        except (AdapterError, ClaimAdmissionError, OSError, ValueError) as exc:
            return {"ok": False, "error": "FAILED_START_CLOSE_ADMISSION_NOT_CLOSED_OR_IDLE",
                    "cause": type(exc).__name__}
        if claim_state.get("admission") != "CLOSED" or claim_state.get("claim") is not None:
            return {"ok": False, "error": "FAILED_START_CLOSE_ADMISSION_NOT_CLOSED_OR_IDLE"}

        accepted_at = time.time()
        operation = {"operation_id": operation_id, "operation": FAILED_START_CLOSE,
                     "generation": generation, "status": "RUNNING", "accepted_at": accepted_at}
        try:
            self._append({"event": "accepted", **operation, "time_unix": accepted_at})
        except (OSError, ValueError) as exc:
            self.blocked = True
            self.recovery = {"reason": "FAILED_START_CLOSE_JOURNAL_UNAVAILABLE"}
            return {"ok": False, "error": "FAILED_START_CLOSE_JOURNAL_UNAVAILABLE",
                    "cause": type(exc).__name__}
        self.operations[operation_id] = operation
        try:
            if offline_service is not None and offline_owner is not None:
                identity = offline_service["identity"]
                child = offline_service["child"]
                offline_owner.unlink()
                if offline_owner.exists() or offline_owner.is_symlink():
                    raise AdapterError("FAILED_START_CLOSE_OWNERSHIP_CLEAR_UNCONFIRMED")
                result = {"operation_id": operation_id, "instance_id": identity.instance_id,
                          "generation": generation, "supervisor_identity": asdict(identity),
                          "child_identity": list(child), "supervisor_exit_observed": "CONFIRMED_ABSENT",
                          "child_exit_observed": "CONFIRMED_ABSENT", "child_exit_code": None,
                          "stop_status": "NOT_EXECUTED", "stop_calls": 0,
                          "gpu_release": "UNCONFIRMED", "ownership_marker": "CLEARED",
                          "maintenance_marker": "RETAINED_FOR_RESTART",
                          "closure_mode": "OFFLINE_AFTER_AUTHORIZED_SUPERVISOR_EXIT"}
            else:
                result = adapter.close_failed_start(operation_id, generation)
                if (not isinstance(result, dict) or result.get("operation_id") != operation_id
                        or result.get("generation") != generation
                        or result.get("instance_id") != adapter.remote_identity.instance_id
                        or result.get("child_exit_observed") != "CONFIRMED"
                        or type(result.get("child_exit_code")) is not int
                        or result.get("stop_status") != "NOT_EXECUTED"
                        or result.get("stop_calls") != 0
                        or result.get("gpu_release") != "UNCONFIRMED"
                        or result.get("ownership_marker") != "CLEARED"):
                    raise AdapterError("FAILED_START_CLOSE_RESULT_UNCONFIRMED")
            result = {**result, "state": "FAILED_START_CLOSED"}
            finished_at = time.time()
            self._append({"event": "finished", "operation_id": operation_id,
                          "status": "SUCCEEDED", "result": result, "time_unix": finished_at})
            operation.update({"status": "SUCCEEDED", "result": result, "finished_at": finished_at})
            adapter.state = "STOPPED"
            adapter.remote_supervisor = None
            adapter.remote_identity = None
            adapter.remote_snapshot = None
            adapter.process_identity = None
            adapter.generation = generation
            adapter.maintenance_owned = True
            adapter.maintenance_generation = generation
            self._offline_failed_start_service = None
            self.blocked = False
            self.recovery = {"reason": "FAILED_START_CLOSED", "generation": generation}
            return {"ok": True, "operation": dict(operation)}
        except (AdapterError, OSError, RuntimeError, TypeError, ValueError) as exc:
            result = {"error": "FAILED_START_CLOSE_UNCONFIRMED", "cause": type(exc).__name__,
                      "stop_status": "NOT_EXECUTED", "stop_calls": 0,
                      "gpu_release": "UNCONFIRMED"}
            try:
                self._append({"event": "finished", "operation_id": operation_id,
                              "status": "FAILED", "result": result, "time_unix": time.time()})
            except (OSError, ValueError):
                self.blocked = True
                self.recovery = {"reason": "FAILED_START_CLOSE_RESULT_JOURNAL_UNAVAILABLE"}
            operation.update({"status": "FAILED", "result": result, "finished_at": time.time()})
            return {"ok": False, "error": result["error"], "cause": result["cause"]}

    def submit(self, operation: str, operation_id: str, generation: str | None = None,
               *, diagnostic_started: float | None = None) -> dict:
        try:
            if uuid.UUID(operation_id).hex != operation_id:
                raise ValueError("invalid operation id")
        except (ValueError, AttributeError):
            return {"ok": False, "error": "INVALID_OPERATION_ID"}
        started = diagnostic_started if diagnostic_started is not None else time.monotonic()
        stop_request: tuple[str, str | None] | None = None
        with self.lock:
            joined_to = self.operation_aliases.get(operation_id)
            if joined_to is not None:
                existing = self.operations.get(joined_to)
                if (operation != STOP or existing is None
                        or existing.get("generation") != generation):
                    return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                return {"ok": True, "operation": dict(existing), "joined": True,
                        "joined_operation_id": operation_id, "joined_to": joined_to}
            existing = self.operations.get(operation_id)
            if existing is not None:
                if (existing["operation"] != operation or
                        (operation in {CANCEL_START, STOP, "release", FAILED_START_CLOSE}
                         and existing.get("generation") != generation
                         and not (operation == "release" and generation is None
                                  and existing.get("generation") == self.adapter.generation))):
                    return {"ok": False, "error": "OPERATION_ID_CONFLICT"}
                if existing["status"] == "PREPARING":
                    if operation == "release":
                        return self._release_pending_response(existing)
                    return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
                if existing["status"] == "REJECTED":
                    return {"ok": False, "error": existing.get("result", {}).get("error", "OPERATION_REJECTED")}
                if operation == FAILED_START_CLOSE and existing["status"] == "FAILED":
                    return {"ok": False, "error": existing.get("result", {}).get(
                        "error", "FAILED_START_CLOSE_UNCONFIRMED"),
                            "operation": dict(existing)}
                if (operation == "release" and existing["status"] == "INTERRUPTED"
                        and existing.get("phase") == "STOP_PREPARATION_INTERRUPTED"
                        and existing.get("generation") == self.adapter.generation
                        and self.adapter.remote_supervisor is not None):
                    return self._queue_release_preparation_locked(
                        operation_id, existing["generation"], started, recovering=True)
                if (operation == CANCEL_START and existing["status"] == "INTERRUPTED"
                        and self._remote_cancel_allowed()
                        and existing.get("generation") == self.adapter.generation
                        and self.cancel_id == operation_id):
                    if not self._start_remote_cancel(existing):
                        return {"ok": False, "error": "CANCEL_THREAD_START_FAILED"}
                if (operation in {STOP, "release"} and existing["status"] == "INTERRUPTED" and not self.blocked
                        and not self.busy and self.adapter.remote_supervisor is not None
                        and self.stop_id == operation_id):
                    if operation == "release":
                        existing["status"] = "RUNNING"
                        self.busy = True
                        self.current_id = operation_id
                        try:
                            threading.Thread(target=self._retry_remote_release, args=(existing,),
                                             daemon=True).start()
                        except RuntimeError:
                            existing["status"] = "INTERRUPTED"
                            self.busy = False
                            self.current_id = None
                            self.blocked = True
                            self.recovery = {"reason": "STOP_THREAD_START_FAILED"}
                            return {"ok": False, "error": "STOP_THREAD_START_FAILED"}
                    elif not self._start_remote_stop(existing):
                        return {"ok": False, "error": "STOP_THREAD_START_FAILED"}
                return {"ok": True, "operation": dict(existing)}
            if operation == FAILED_START_CLOSE:
                return self._close_failed_start_locked(operation_id, generation)
            pending_stop = self.operations.get(self.stop_id) if self.stop_id is not None else None
            if (pending_stop is not None and pending_stop["status"] in {"RUNNING", "INTERRUPTED"}
                    and pending_stop.get("phase") in {"STOP_ACCEPTED", "STOP_DELIVERED", "PROCESS_EXITED"}):
                if (operation == STOP and pending_stop.get("operation") == STOP
                        and generation == pending_stop.get("generation")):
                    root_operation_id = pending_stop["operation_id"]
                    if operation_id == root_operation_id:
                        return {"ok": True, "operation": dict(pending_stop)}
                    try:
                        self._append({"event": "operation_joined", "operation_id": root_operation_id,
                                      "joined_operation_id": operation_id,
                                      "generation": pending_stop["generation"]})
                    except (OSError, ValueError) as exc:
                        self.blocked = True
                        self.recovery = {"reason": "STOP_JOIN_JOURNAL_UNAVAILABLE"}
                        return {"ok": False, "error": "STOP_JOIN_UNCONFIRMED",
                                "cause": type(exc).__name__}
                    self.operation_aliases[operation_id] = root_operation_id
                    return {"ok": True, "operation": dict(pending_stop), "joined": True,
                            "joined_operation_id": operation_id, "joined_to": root_operation_id}
                return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
            if self.stop_reservation is not None:
                return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
            if operation == CANCEL_START:
                return self._cancel_start(operation_id, generation)
            if operation == STOP:
                stop_request = (STOP, generation)
            if self.blocked:
                return {"ok": False, "error": "NEEDS_OPERATOR"}
            if (stop_request is None and self.cancel_id is not None
                    and self.operations[self.cancel_id]["status"] == "RUNNING"):
                return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
            if (stop_request is None and isinstance(self.adapter, GTEAdapter)
                    and self.adapter.remote_supervisor is not None):
                if self.adapter.real_managed_config is None:
                    return {"ok": False, "error": "RECOVERED_INSTANCE_CONTROL_LIMITED"}
                if operation == "release":
                    if (self.adapter.remote_snapshot or {}).get("admission_state") != "DRAINED":
                        return {"ok": False, "error": "GTE_RELEASE_NOT_DRAINED"}
                    stop_request = ("release", self.adapter.generation)
            if stop_request is None and self.busy:
                return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
            if stop_request is not None:
                if stop_request[0] == "release":
                    if stop_request[1] is None:
                        return {"ok": False, "error": "GENERATION_MISMATCH"}
                    return self._queue_release_preparation_locked(
                        operation_id, stop_request[1], started)
            else:
                accepted_at = time.time()
                record = {"operation_id": operation_id, "operation": operation, "status": "RUNNING",
                          "accepted_at": accepted_at}
                starts_generation = (operation == "resume" and isinstance(self.adapter, GTEAdapter)
                                     and self.adapter.state in {"UNKNOWN", "STOPPED", "SUSPENDED"})
                try:
                    self._append({"event": "accepted", **record, "time_unix": accepted_at,
                                  "service": self.adapter.status(),
                                  **({"startup_generation": operation_id} if starts_generation else {})})
                except (OSError, ValueError) as exc:
                    self.blocked = True
                    self.recovery = {"reason": "JOURNAL_UNAVAILABLE"}
                    return {"ok": False, "error": "AUDIT_UNAVAILABLE", "cause": type(exc).__name__}
                self.operations[operation_id] = record
                self.current_id = operation_id
                self.busy = True
                if starts_generation:
                    self.stop_id = None
                    self.cancel_id = None
                    self.adapter.begin_generation(operation_id)
                thread = threading.Thread(target=self._execute, args=(operation_id,), daemon=True)
                try:
                    thread.start()
                except RuntimeError:
                    self.blocked = True
                    self.busy = False
                    self.recovery = {"reason": "OPERATION_THREAD_START_FAILED"}
                    record["status"] = "INTERRUPTED"
                    return {"ok": False, "error": "OPERATION_THREAD_START_FAILED"}
                return {"ok": True, "operation": dict(record)}

        assert stop_request is not None
        stop_operation, stop_generation = stop_request
        return self._stop(operation_id, stop_generation, operation=stop_operation, diagnostic_started=started)

    def _retry_remote_release(self, record: dict) -> None:
        operation_id = record["operation_id"]
        started = time.monotonic()
        self.record_release_stage(operation_id, "release_retry_preflight", started, "started")
        try:
            if not isinstance(self.adapter, GTEAdapter) or self.adapter.real_managed_config is None:
                raise AdapterError("GTE_REAL_MANAGED_ADMISSION_UNCONFIRMED")
            snapshot = self.adapter.remote_request("STATUS")
            if snapshot.get("admission_state") != "DRAINED":
                raise AdapterError("GTE_RELEASE_NOT_DRAINED")
            claim_admission = self._claim_admission()
            if claim_admission is None:
                raise AdapterError("WORKER_CLAIM_STATE_UNCONFIRMED")
            claim_admission.set_admission("CLOSED")
            claim_admission.require_closed_and_idle()
            self.adapter.status()
            snapshot = self.adapter.remote_request("STATUS")
            if snapshot.get("admission_state") != "DRAINED":
                raise AdapterError("GTE_RELEASE_NOT_DRAINED")
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            self.record_release_stage(operation_id, "release_retry_preflight", started, "failed", exc)
            with self.lock:
                record.update({"status": "INTERRUPTED",
                               "result": {"error": "RELEASE_PRECONDITION_UNCONFIRMED"}})
                self.blocked = True
                self.recovery = {"reason": "RELEASE_RETRY_PRECONDITION_UNCONFIRMED"}
                self.busy = False
                self.current_id = None
            return
        self.record_release_stage(operation_id, "release_retry_preflight", started, "completed")
        with self.lock:
            if self.stop_id != operation_id or self.operations.get(operation_id) is not record:
                self.blocked = True
                self.recovery = {"reason": "RELEASE_RETRY_OWNERSHIP_UNCONFIRMED"}
                self.busy = False
                self.current_id = None
                return
            if not self._start_remote_stop(record):
                record.update({"status": "INTERRUPTED",
                               "result": {"error": "STOP_THREAD_START_FAILED"}})

    def _stop(self, operation_id: str, generation: str | None, *, operation: str = STOP,
              diagnostic_started: float | None = None, pre_reserved: bool = False,
              preparation_durable: bool = False, recovery_retry: bool = False) -> dict:
        started = diagnostic_started if diagnostic_started is not None else time.monotonic()
        if generation is None or generation != self.adapter.generation:
            if pre_reserved:
                return self._reject_stop(operation_id, "GENERATION_MISMATCH",
                                         preparation_durable=preparation_durable)
            return {"ok": False, "error": "GENERATION_MISMATCH"}
        expected_supervisor = None
        expected_identity = None
        validation_error = None
        with self.lock:
            if pre_reserved:
                record = self.operations.get(operation_id)
                recovering_allowed = (recovery_retry and self.blocked and self.recovery is not None
                                      and self.recovery.get("reason") == "STOP_PREPARATION_INTERRUPTED")
                if (self.stop_reservation != operation_id or self.current_id != operation_id
                        or not self.busy or record is None or record.get("operation") != operation
                        or record.get("generation") != generation
                        or (self.blocked and not recovering_allowed)
                        or self.adapter.remote_supervisor is None
                        or self.adapter.remote_identity is None
                        or self.adapter.remote_identity.generation != generation
                        or self.adapter.real_managed_config is None):
                    validation_error = "STOP_CONTROL_UNAVAILABLE"
                else:
                    expected_supervisor = self.adapter.remote_supervisor
                    expected_identity = self.adapter.remote_identity
            else:
                if self.stop_id is not None:
                    return {"ok": True, "operation": dict(self.operations[self.stop_id])}
                if self.cancel_id is not None:
                    return {"ok": False, "error": "CANCEL_ALREADY_REQUESTED"}
                if (self.blocked or self.busy or self.stop_reservation is not None
                        or self.adapter.remote_supervisor is None
                        or (self.adapter.synthetic_config is None and self.adapter.real_managed_config is None)):
                    return {"ok": False, "error": "STOP_CONTROL_UNAVAILABLE"}
                if operation == "release" and (self.adapter.remote_snapshot or {}).get("admission_state") != "DRAINED":
                    return {"ok": False, "error": "GTE_RELEASE_NOT_DRAINED"}
                self.stop_reservation = operation_id
                record = {"operation_id": operation_id, "operation": operation, "generation": generation,
                          "status": "PREPARING", "phase": "STOP_PREPARING" if operation == STOP else "RELEASE_PREPARING",
                          "accepted_at": None}
                self.operations[operation_id] = record
                self.busy = True
                self.current_id = operation_id
        if validation_error is not None:
            return self._reject_stop(operation_id, validation_error,
                                     preparation_durable=preparation_durable)

        if not preparation_durable:
            self.record_release_stage(operation_id, "preparation_audit_append", started, "started")
            try:
                self._append({"event": "preparing", **record, "time_unix": time.time()})
            except (OSError, ValueError) as exc:
                self.record_release_stage(operation_id, "preparation_audit_append", started, "failed", exc)
                return self._reject_stop(operation_id, "AUDIT_UNAVAILABLE", block=True,
                                         cause=type(exc).__name__, preparation_durable=False)
            preparation_durable = True
            self.record_release_stage(operation_id, "preparation_audit_append", started, "completed")

        if operation == "release":
            self.record_release_stage(operation_id, "supervisor_status_precheck", started, "started")
            try:
                snapshot = self.adapter.remote_request("STATUS")
                if snapshot.get("admission_state") != "DRAINED":
                    raise AdapterError("GTE_RELEASE_NOT_DRAINED")
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                self.record_release_stage(operation_id, "supervisor_status_precheck", started, "failed", exc)
                error = str(exc) if isinstance(exc, AdapterError) else "SUPERVISOR_STATUS_UNCONFIRMED"
                return self._reject_stop(operation_id, error, preparation_durable=preparation_durable)
            self.record_release_stage(operation_id, "supervisor_status_precheck", started, "completed")

        self.record_release_stage(operation_id, "admission_closed_write", started, "started")
        claim_admission = None
        try:
            claim_admission = self._claim_admission()
        except (OSError, RuntimeError, ValueError) as exc:
            self.record_release_stage(operation_id, "admission_closed_write", started, "failed", exc)
            return self._reject_stop(operation_id, "WORKER_CLAIM_STATE_UNCONFIRMED")
        if operation == "release" and claim_admission is None:
            return self._reject_stop(operation_id, "WORKER_CLAIM_STATE_UNCONFIRMED")
        if claim_admission is not None:
            try:
                claim_admission.set_admission("CLOSED")
            except (OSError, RuntimeError, ValueError) as exc:
                self.record_release_stage(operation_id, "admission_closed_write", started, "failed", exc)
                return self._reject_stop(operation_id, "WORKER_CLAIM_STATE_UNCONFIRMED")
            self.record_release_stage(operation_id, "admission_closed_write", started, "completed")
            self.record_release_stage(operation_id, "closed_idle_verification", started, "started")
            try:
                claim_admission.require_closed_and_idle()
            except (OSError, RuntimeError, ValueError) as exc:
                self.record_release_stage(operation_id, "closed_idle_verification", started, "failed", exc)
                error = str(exc) if isinstance(exc, AdapterError) else "WORKER_CLAIM_STATE_UNCONFIRMED"
                return self._reject_stop(operation_id, error)
            else:
                self.record_release_stage(operation_id, "closed_idle_verification", started, "completed")
        else:
            self.record_release_stage(operation_id, "admission_closed_write", started, "completed")

        if operation == "release":
            self.record_release_stage(operation_id, "supervisor_status_recheck", started, "started")
            try:
                snapshot = self.adapter.remote_request("STATUS")
                if snapshot.get("admission_state") != "DRAINED":
                    raise AdapterError("GTE_RELEASE_NOT_DRAINED")
            except (OSError, RuntimeError, ValueError, TypeError) as exc:
                self.record_release_stage(operation_id, "supervisor_status_recheck", started, "failed", exc)
                error = str(exc) if isinstance(exc, AdapterError) else "SUPERVISOR_STATUS_UNCONFIRMED"
                return self._reject_stop(operation_id, error, preparation_durable=preparation_durable)
            self.record_release_stage(operation_id, "supervisor_status_recheck", started, "completed")

        self.record_release_stage(operation_id, "adapter_status_read", started, "started")
        try:
            service = self.adapter.status()
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            self.record_release_stage(operation_id, "adapter_status_read", started, "failed", exc)
            return self._reject_stop(operation_id, "ADAPTER_STATUS_UNCONFIRMED")
        self.record_release_stage(operation_id, "adapter_status_read", started, "completed")
        if operation == "release":
            with self.adapter.remote_lock:
                ownership_matches = (self.adapter.remote_supervisor is expected_supervisor
                                     and self.adapter.remote_identity is expected_identity
                                     and self.adapter.generation == generation)
            if not ownership_matches:
                return self._reject_stop(operation_id, "STOP_OWNERSHIP_CHANGED",
                                         preparation_durable=preparation_durable)
            if expected_identity is None:
                return self._reject_stop(operation_id, "STOP_OWNERSHIP_UNCONFIRMED",
                                         preparation_durable=preparation_durable)
        accepted_at = time.time()
        record = {"operation_id": operation_id, "operation": operation, "generation": generation,
                  "status": "RUNNING", "phase": "STOP_ACCEPTED", "accepted_at": accepted_at}
        if operation == "release":
            record["supervisor_identity"] = asdict(expected_identity)
        try:
            self._stage_local.context = (operation_id, started)
            self.record_release_stage(operation_id, "accepted_audit_append", started, "started")
            self._append({"event": "accepted", **record, "time_unix": accepted_at, "service": service})
            self.record_release_stage(operation_id, "accepted_audit_append", started, "completed")
        except (OSError, ValueError) as exc:
            self.record_release_stage(operation_id, "accepted_audit_append", started, "failed", exc)
            return self._reject_stop(operation_id, "AUDIT_UNAVAILABLE", block=True,
                                     cause=type(exc).__name__, acceptance_uncertain=True)
        finally:
            self._stage_local.context = None
        self.record_release_stage(operation_id, "operation_registration", started, "started")
        with self.lock:
            if (operation == "release" and
                    (self.stop_reservation != operation_id or self.current_id != operation_id
                     or self.adapter.remote_supervisor is not expected_supervisor
                     or self.adapter.remote_identity is not expected_identity
                     or self.adapter.generation != generation)):
                record.update({"status": "INTERRUPTED", "phase": "STOP_ACCEPTED",
                               "result": {"error": "STOP_OWNERSHIP_CHANGED"}})
                self.operations[operation_id] = record
                self.stop_id = operation_id
                self.stop_reservation = None
                self.busy = False
                self.current_id = None
                self.blocked = True
                self.recovery = {"reason": "STOP_OWNERSHIP_CHANGED"}
                return {"ok": True, "operation": dict(record)}
            self.operations[operation_id] = record
            self.stop_id = operation_id
            self.stop_reservation = None
            if recovery_retry:
                self.blocked = False
                self.recovery = None
            self.record_release_stage(operation_id, "operation_registration", started, "completed")
            self.record_release_stage(operation_id, "stop_worker_creation", started, "started")
            worker_started = self._start_remote_stop(record)
            self.record_release_stage(operation_id, "stop_worker_creation", started,
                                       "completed" if worker_started else "failed")
        if not worker_started:
            return {"ok": True, "operation": dict(record)}
        return {"ok": True, "operation": dict(record)}

    def _reject_stop(self, operation_id: str, error: str, *, block: bool = False,
                     cause: str | None = None, preparation_durable: bool = True,
                     acceptance_uncertain: bool = False) -> dict:
        if preparation_durable and not acceptance_uncertain:
            preparing = self.operations[operation_id]
            try:
                self._append({"event": "preparation_rejected", "operation_id": operation_id,
                              "operation": preparing["operation"], "generation": preparing["generation"],
                              "error": error, "time_unix": time.time()})
            except (OSError, ValueError):
                acceptance_uncertain = True
                block = True
        with self.lock:
            record = self.operations[operation_id]
            if acceptance_uncertain:
                record.update({"status": "INTERRUPTED", "phase": "STOP_PREPARATION_INTERRUPTED",
                               "result": {"error": "OPERATION_ACCEPTANCE_UNCONFIRMED"}})
            else:
                record.update({"status": "REJECTED", "phase": "STOP_NOT_ACCEPTED",
                               "result": {"error": error}})
            self.stop_reservation = None
            if self.current_id == operation_id:
                self.current_id = None
                self.busy = False
            if block:
                self.blocked = True
                self.recovery = {"reason": "STOP_PREPARATION_INTERRUPTED" if acceptance_uncertain
                                 else "JOURNAL_UNAVAILABLE"}
        response = {"ok": False, "error": error}
        if cause is not None:
            response["cause"] = cause
        return response

    def _start_remote_stop(self, record: dict) -> bool:
        record["status"] = "RUNNING"
        self.busy = True
        self.current_id = record["operation_id"]
        try:
            threading.Thread(target=self._remote_stop, args=(record["operation_id"],), daemon=True).start()
        except RuntimeError:
            record["status"] = "INTERRUPTED"
            self.busy = False
            self.current_id = None
            self.blocked = True
            self.recovery = {"reason": "STOP_THREAD_START_FAILED"}
            return False
        return True

    def _remote_stop_status(self, deadline: float) -> dict:
        while True:
            try:
                return self.adapter.remote_request("STOP_STATUS")
            except AdapterError as exc:
                cause = exc.__cause__
                if (not isinstance(cause, TimeoutError) and getattr(cause, "winerror", None) not in (2, 121, 231)):
                    raise
                if time.monotonic() >= deadline:
                    raise AdapterError("GTE_REMOTE_STOP_TIMEOUT") from exc
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))

    def _remote_stop(self, operation_id: str) -> None:
        result = {"error": "STOP_UNCONFIRMED", "process_exit": "UNCONFIRMED", "gpu_release": "UNCONFIRMED"}
        outcome = "FAILED"
        try:
            from apps.local_model_worker.r12c_embedding_supervisor import _process_exists

            operation = self.operations[operation_id]
            is_cancel = operation["operation"] == CANCEL_START
            is_real_release = (operation["operation"] == "release"
                               and self.adapter.synthetic_config is None)
            gpu_before = None
            with self.adapter.remote_lock:
                expected_identity = operation.get("supervisor_identity")
                if (operation["operation"] == "release" and expected_identity is not None
                        and (self.adapter.remote_identity is None
                             or asdict(self.adapter.remote_identity) != expected_identity
                             or self.adapter.generation != operation.get("generation"))):
                    raise AdapterError("GTE_REMOTE_OWNERSHIP_CHANGED")
                if is_real_release:
                    child_identity = self.adapter.process_identity
                    remote_child = ((self.adapter.remote_snapshot or {}).get("child_identity"))
                    if (not isinstance(child_identity, tuple) or len(child_identity) != 3
                            or not isinstance(remote_child, list) or remote_child != list(child_identity)):
                        raise AdapterError("GTE_GPU_RELEASE_BASELINE_UNCONFIRMED")
                    gpu_before = self.adapter.gpu_status()
                    baseline = GTEAdapter._release_evidence(
                        gpu_before, gpu_before, child_identity, process_exit_confirmed=False)
                    if (baseline.get("service_pid") != child_identity[0]
                            or "total_used_change_mib" not in baseline):
                        raise AdapterError("GTE_GPU_RELEASE_BASELINE_UNCONFIRMED")
                snapshot = self.adapter.remote_request("REQUEST_STOP", operation_id)
            stop_operation_id = snapshot.get("operation_id")
            if (not isinstance(stop_operation_id, str)
                    or stop_operation_id not in {operation_id, self.adapter.cleanup_operation_id}):
                raise AdapterError("GTE_REMOTE_STOP_OPERATION_MISMATCH")
            delivered = "CANCEL_DELIVERED" if is_cancel else "STOP_DELIVERED"
            self._append({"event": "progress", "operation_id": operation_id, "phase": delivered,
                          "service": self.adapter.status()})
            with self.lock:
                self.operations[operation_id]["phase"] = delivered
            deadline = time.monotonic() + CANCEL_CONTROL_OVERHEAD_SECONDS + 2 * self.adapter.config.drain_timeout_seconds
            snapshot = self._remote_stop_status(deadline)
            while (snapshot.get("phase") not in {"PROCESS_EXITED", "NEEDS_OPERATOR"}
                   or (snapshot.get("phase") == "PROCESS_EXITED"
                       and snapshot.get("stop_result_persisted") is not True)):
                if time.monotonic() >= deadline:
                    raise AdapterError("GTE_REMOTE_STOP_TIMEOUT")
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                snapshot = self._remote_stop_status(deadline)
            if (snapshot.get("phase") != "PROCESS_EXITED" or snapshot.get("operation_id") != stop_operation_id
                    or snapshot.get("stop_calls") != 1 or type(snapshot.get("exit_code")) is not int):
                raise AdapterError("GTE_REMOTE_EXIT_EVIDENCE_INVALID")
            self._append({"event": "progress", "operation_id": operation_id, "phase": "PROCESS_EXITED",
                          "service": self.adapter.status()})
            with self.lock:
                self.operations[operation_id]["phase"] = "PROCESS_EXITED"
            process_evidence = self.adapter.reconcile_stop()
            result = {"process_exit": process_evidence.get("process_exit", "UNCONFIRMED"),
                      "gpu_release": "NOT_APPLICABLE" if self.adapter.synthetic_config is not None else "UNCONFIRMED",
                      "exit_code": process_evidence.get("exit_code", snapshot["exit_code"]),
                      "stop_calls": process_evidence.get("stop_calls", snapshot["stop_calls"]),
                      "process_evidence_protocol": process_evidence.get("process_evidence_protocol"),
                      "process_evidence": process_evidence}
            if process_evidence.get("stop_status") != "SUCCEEDED":
                raise AdapterError("GTE_PROCESS_STOP_UNCONFIRMED")
            if self.adapter.synthetic_config is None:
                if not is_real_release or gpu_before is None:
                    raise AdapterError("GTE_GPU_RELEASE_UNCONFIRMED")
                gpu_after = self.adapter.gpu_status()
                release_evidence = GTEAdapter._release_evidence(
                    gpu_before, gpu_after, tuple(process_evidence.get("child_identity", ())),
                    process_exit_confirmed=process_evidence.get("process_exit") == "CONFIRMED")
                result["gpu_release"] = release_evidence["gpu_release"]
                result["gpu_release_evidence"] = release_evidence
                if release_evidence["gpu_release"] != "CONSISTENT":
                    raise AdapterError("GTE_GPU_RELEASE_UNCONFIRMED")
            identity = self.adapter.remote_identity
            if identity is None:
                raise AdapterError("GTE_REMOTE_SUPERVISOR_UNAVAILABLE")
            deadline = time.monotonic() + 10
            while _process_exists(identity.pid):
                if time.monotonic() >= deadline:
                    raise AdapterError("GTE_REMOTE_SUPERVISOR_EXIT_UNCONFIRMED")
                time.sleep(0.05)
            with self.lock:
                service = self.adapter.status()
                self.blocked = True
            restored = self._validate_stopped(service, result, operation)
            with self.lock:
                self._apply_stopped(restored)
            outcome = "SUCCEEDED"
        except (OSError, RuntimeError, ValueError, TypeError) as exc:
            result["error"] = str(exc) if isinstance(exc, AdapterError) else type(exc).__name__
        with self.lock:
            if outcome != "SUCCEEDED":
                self.adapter.state = "NEEDS_OPERATOR"
                self.blocked = True
                self.recovery = {"reason": "STOP_REQUIRES_OPERATOR"}
                service = self.adapter.status()
            record = self.operations[operation_id]
            self._finalizing.add(operation_id)
        audit_error = False
        finished_at = time.time()
        try:
            self._append({"event": "finished", "operation_id": operation_id, "status": outcome,
                          "result": result, "time_unix": finished_at, "service": service})
        except (OSError, ValueError):
            audit_error = True
        with self.lock:
            if not audit_error:
                record.update({"status": outcome, "result": result, "finished_at": finished_at,
                               **({"phase": "PROCESS_EXITED"} if result["process_exit"] == "CONFIRMED" else {})})
                if outcome == "SUCCEEDED":
                    self.blocked = False
            else:
                self.blocked = True
                self.adapter.state = "NEEDS_OPERATOR"
                if self.adapter.terminal_status is not None:
                    self.adapter.terminal_status["restart_allowed"] = False
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE_AFTER_STOP"}
                record.update({"status": "INTERRUPTED", "result": {"error": "AUDIT_UNAVAILABLE"}})
            self.busy = False
            self.current_id = None
            self._finalizing.discard(operation_id)

    def _cancel_start(self, operation_id: str, generation: str | None) -> dict:
        if not isinstance(self.adapter, GTEAdapter) or generation != self.adapter.generation or generation is None:
            return {"ok": False, "error": "GENERATION_MISMATCH"}
        if self.cancel_id is not None:
            prior = self.operations[self.cancel_id]
            if prior.get("generation") == generation:
                if prior["status"] == "INTERRUPTED" and self._remote_cancel_allowed():
                    if not self._start_remote_cancel(prior):
                        return {"ok": False, "error": "CANCEL_THREAD_START_FAILED"}
                return {"ok": True, "operation": dict(prior)}
        if self.stop_id is not None:
            return {"ok": False, "error": "STOP_ALREADY_REQUESTED"}
        if self.adapter.synthetic_config is not None and self.busy:
            return {"ok": False, "error": "OPERATION_IN_PROGRESS"}
        if self.blocked and not self._remote_cancel_allowed():
            return {"ok": False, "error": "NEEDS_OPERATOR"}
        if self.adapter.real_managed_config is not None and self.adapter.remote_supervisor is None:
            return {"ok": False, "error": "SUPERVISOR_OWNERSHIP_NOT_YET_CONFIRMED"}
        if self.adapter.remote_supervisor is not None:
            accepted_at = time.time()
            record = {"operation_id": operation_id, "operation": CANCEL_START, "generation": generation,
                      "status": "RUNNING", "phase": "CANCEL_ACCEPTED", "accepted_at": accepted_at}
            try:
                self._append({"event": "accepted", **record, "time_unix": accepted_at,
                              "service": self.adapter.status()})
            except (OSError, ValueError) as exc:
                self.blocked = True
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE"}
                return {"ok": False, "error": "AUDIT_UNAVAILABLE", "cause": type(exc).__name__}
            self.operations[operation_id] = record
            self.cancel_id = operation_id
            if not self._start_remote_cancel(record):
                return {"ok": False, "error": "CANCEL_THREAD_START_FAILED"}
            return {"ok": True, "operation": dict(record)}
        if not self.busy or self.current_id != generation:
            return {"ok": False, "error": "START_NOT_IN_PROGRESS"}
        with self.adapter.cancel_lock:
            if self.adapter.start_committed:
                return {"ok": False, "error": "START_ALREADY_COMMITTED"}
            accepted_at = time.time()
            record = {"operation_id": operation_id, "operation": CANCEL_START, "generation": generation,
                      "status": "RUNNING", "phase": "CANCEL_ACCEPTED", "accepted_at": accepted_at}
            try:
                self._append({"event": "accepted", **record, "time_unix": accepted_at,
                              "service": self.adapter.status()})
            except (OSError, ValueError) as exc:
                self.blocked = True
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE"}
                return {"ok": False, "error": "AUDIT_UNAVAILABLE", "cause": type(exc).__name__}
            self.operations[operation_id] = record
            self.cancel_id = operation_id
            self.adapter.cancel_event.set()
        watchdog = threading.Thread(target=self._cancel_watchdog, args=(operation_id,), daemon=True)
        try:
            watchdog.start()
        except RuntimeError:
            self.blocked = True
            self.recovery = {"reason": "CANCEL_WATCHDOG_START_FAILED"}
            return {"ok": False, "error": "CANCEL_WATCHDOG_START_FAILED"}
        return {"ok": True, "operation": dict(record)}

    def _start_remote_cancel(self, record: dict) -> bool:
        record["status"] = "RUNNING"
        if self.adapter.synthetic_config is not None:
            self.busy = True
            self.current_id = record["operation_id"]
        try:
            threading.Thread(target=self._remote_cancel, args=(record["operation_id"],), daemon=True).start()
        except RuntimeError:
            record["status"] = "INTERRUPTED"
            if self.adapter.synthetic_config is not None:
                self.busy = False
                self.current_id = None
            self.blocked = True
            self.recovery = {"reason": "CANCEL_THREAD_START_FAILED"}
            return False
        return True

    def _remote_cancel(self, operation_id: str) -> None:
        if self.adapter.synthetic_config is not None:
            self._remote_stop(operation_id)
            return
        result: dict = {"error": "CANCEL_UNCONFIRMED", "process_exit": "UNCONFIRMED",
                        "gpu_release": "UNCONFIRMED"}
        outcome = "FAILED"
        try:
            snapshot = self.adapter.remote_request("REQUEST_STOP", operation_id)
            stop_operation_id = snapshot.get("operation_id")
            if stop_operation_id not in {operation_id, self.adapter.cleanup_operation_id} or stop_operation_id is None:
                raise AdapterError("GTE_REMOTE_STOP_OPERATION_MISMATCH")
            if not self._cancel_phase("CANCEL_DELIVERED"):
                raise AdapterError("CANCEL_AUDIT_UNAVAILABLE")
            deadline = time.monotonic() + CANCEL_CONTROL_OVERHEAD_SECONDS + 2 * self.adapter.config.drain_timeout_seconds
            while snapshot.get("phase") not in {"PROCESS_EXITED", "NEEDS_OPERATOR"}:
                if time.monotonic() >= deadline:
                    raise AdapterError("GTE_REMOTE_STOP_TIMEOUT")
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                snapshot = self._remote_stop_status(deadline)
            if snapshot.get("phase") == "PROCESS_EXITED":
                if (snapshot.get("operation_id") != stop_operation_id or snapshot.get("stop_calls") != 1
                        or type(snapshot.get("exit_code")) is not int):
                    raise AdapterError("GTE_REMOTE_EXIT_EVIDENCE_INVALID")
                if not self._cancel_phase("PROCESS_EXITED"):
                    raise AdapterError("CANCEL_AUDIT_UNAVAILABLE")
                result = {"process_exit": "CONFIRMED", "gpu_release": "UNCONFIRMED",
                          "exit_code": snapshot.get("exit_code"), "stop_calls": snapshot.get("stop_calls")}
                if snapshot["exit_code"] != 0:
                    result["error"] = "GTE_CHILD_EXIT_NONZERO"
                elif snapshot.get("admission_state") not in {"PAUSED", "DRAINED"}:
                    result["error"] = "CANCEL_ADMISSION_UNCONFIRMED"
                else:
                    outcome = "SUCCEEDED"
            else:
                result["error"] = "SUPERVISOR_STOP_UNCONFIRMED"
        except (OSError, RuntimeError, ValueError) as exc:
            result["error"] = str(exc) if isinstance(exc, AdapterError) else type(exc).__name__
        with self.lock:
            record = self.operations[operation_id]
            if record["status"] != "RUNNING":
                return
            self.adapter.state = "NEEDS_OPERATOR"
            self.blocked = True
            self.recovery = {"reason": "GPU_RELEASE_UNCONFIRMED" if outcome == "SUCCEEDED"
                             else "CANCEL_REQUIRES_OPERATOR"}
            try:
                self._append({"event": "finished", "operation_id": operation_id, "status": outcome,
                              "result": result, "service": self.adapter.status()})
                record.update({"status": outcome, "result": result, "finished_at": time.time()})
            except (OSError, ValueError):
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE_AFTER_CANCEL"}
                record.update({"status": "INTERRUPTED", "result": {"error": "AUDIT_UNAVAILABLE"}})

    def _cancel_watchdog(self, operation_id: str) -> None:
        timeout = CANCEL_CONTROL_OVERHEAD_SECONDS + 2 * self.adapter.config.drain_timeout_seconds
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.lock:
                if self.operations[operation_id]["status"] != "RUNNING":
                    return
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))
        with self.lock:
            record = self.operations[operation_id]
            if record["status"] != "RUNNING":
                return
            self.blocked = True
            self.recovery = {"reason": "CANCEL_TIMEOUT_OWNERSHIP_RETAINED"}
            result = {"error": "CANCEL_TIMEOUT", "process_exit": "UNCONFIRMED",
                      "gpu_release": "UNCONFIRMED"}
            try:
                self._append({"event": "finished", "operation_id": operation_id, "status": "FAILED",
                              "result": result, "service": self.adapter.status()})
                record.update({"status": "FAILED", "result": result, "finished_at": time.time()})
            except (OSError, ValueError):
                self.recovery = {"reason": "JOURNAL_UNAVAILABLE_AFTER_CANCEL_TIMEOUT"}
                record.update({"status": "INTERRUPTED", "result": {"error": "AUDIT_UNAVAILABLE"}})

    def _execute(self, operation_id: str) -> None:
        operation = self.operations[operation_id]["operation"]
        result: object = None
        status = "INTERRUPTED"
        claim_admission = None
        try:
            claim_admission = self._claim_admission()
            if claim_admission is not None and operation in {"pause", "drain", "resume"}:
                claim_admission.set_admission("CLOSED")
                if operation == "resume":
                    claim_admission.require_closed_and_idle()
            method = getattr(self.adapter, OPERATIONS[operation])
            if (isinstance(self.adapter, GTEAdapter) and operation in {"pause", "drain", "resume"}
                    and (self.adapter.remote_supervisor is not None
                         or (operation == "resume" and self.adapter.real_managed_config is not None))):
                result = method(operation_id=operation_id)
            else:
                result = method()
            if claim_admission is not None:
                if operation == "drain":
                    claim_admission.require_closed_and_idle()
                elif operation == "resume":
                    claim_admission.set_admission("OPEN")
            status = "FAILED" if self.adapter.state in {"NEEDS_OPERATOR", "FAILED"} else "SUCCEEDED"
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            status = "FAILED"
            result = {"error": str(exc) if isinstance(exc, (AdapterError, ClaimAdmissionError))
                      else type(exc).__name__}
            diagnostics = _exception_diagnostics(exc)
            _sanitize_operation_diagnostics(diagnostics)
            result.update(diagnostics)
            result["error_type"] = type(exc).__name__
            _sanitize_operation_diagnostics(result)
            if (claim_admission is not None or
                    (isinstance(self.adapter, GTEAdapter) and self.adapter.real_managed_config is not None)):
                self.adapter.state = "NEEDS_OPERATOR"
        finally:
            cancel_finish = None
            with self.lock:
                if (operation == "resume" and self.cancel_id is not None
                        and self.adapter.remote_supervisor is None):
                    cancel = self.operations[self.cancel_id]
                    if (cancel.get("generation") == operation_id and cancel["status"] == "RUNNING"
                            and self.cancel_id not in self._finalizing):
                        cancel_result = self.adapter.cancel_result
                        if (cancel_result is None and isinstance(result, dict)
                                and result.get("error") == "GTE_START_CANCELLED"
                                and self.adapter.supervisor is None):
                            cancel_result = {"process_exit": "NOT_STARTED", "gpu_release": "NOT_APPLICABLE"}
                        cancel_status = ("SUCCEEDED" if not self.blocked and cancel_result is not None
                                         and cancel_result.get("gpu_release") in {"CONSISTENT", "NOT_APPLICABLE"}
                                         else "FAILED")
                        cancel_result = cancel_result or {"error": "CANCEL_UNCONFIRMED",
                                                          "process_exit": "UNCONFIRMED",
                                                          "gpu_release": "UNCONFIRMED"}
                        self._finalizing.add(self.cancel_id)
                        cancel_finish = (self.cancel_id, cancel_status, cancel_result)
                        if cancel_status != "SUCCEEDED":
                            self.blocked = True
                            self.recovery = {"reason": "CANCEL_REQUIRES_OPERATOR"}
                if status == "INTERRUPTED" or self.adapter.state == "NEEDS_OPERATOR":
                    if not self.blocked:
                        self.recovery = {"reason": "OPERATION_REQUIRES_OPERATOR"}
                    self.blocked = True
                finished_at = time.time()
                self._finalizing.add(operation_id)
                service = self.adapter.status()
            cancel_error = None
            operation_audit_error = False
            if cancel_finish is not None:
                cancel_operation_id, cancel_status, cancel_result = cancel_finish
                try:
                    self._append({"event": "finished", "operation_id": cancel_operation_id,
                                  "status": cancel_status, "result": cancel_result, "service": service})
                except (OSError, ValueError):
                    cancel_error = True
            try:
                self._append({"event": "finished", "operation_id": operation_id, "status": status,
                              "result": result, "time_unix": finished_at, "service": service})
            except (OSError, ValueError):
                operation_audit_error = True
                status = "INTERRUPTED"
                result = {"error": "AUDIT_UNAVAILABLE"}
            with self.lock:
                if cancel_finish is not None:
                    cancel_operation_id, cancel_status, cancel_result = cancel_finish
                    cancel = self.operations[cancel_operation_id]
                    if cancel_error:
                        self.blocked = True
                        self.recovery = {"reason": "JOURNAL_UNAVAILABLE_AFTER_CANCEL"}
                        cancel.update({"status": "INTERRUPTED", "result": {"error": "AUDIT_UNAVAILABLE"}})
                    else:
                        cancel.update({"status": cancel_status, "result": self._public_result(cancel_result),
                                       "finished_at": time.time()})
                    self._finalizing.discard(cancel_operation_id)
                if operation_audit_error:
                    self.blocked = True
                    self.recovery = {"reason": "JOURNAL_UNAVAILABLE_AFTER_OPERATION"}
                self.operations[operation_id].update({"status": status, "result": self._public_result(result),
                                                      "finished_at": finished_at})
                self.busy = False
                self.current_id = None
                self._finalizing.discard(operation_id)
