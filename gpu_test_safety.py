"""Fail-closed pytest profiles for tests that can create GPU Manager processes."""

import asyncio
import inspect
import json
import multiprocessing.process
import os
import subprocess
import sys
import threading
import uuid
from collections import Counter
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

import pytest

_SAFE_MODULES = {
    "test_gpu_manager.py": "mocked",
    "test_gpu_pool.py": "mocked",
    "test_gpu_tts_provider.py": "mocked",
    "test_gpu_gte_adapter.py": "mocked",
    "test_gpu_manager_pipe_process.py": "mocked",
    "test_gpu_supervisor_control_process.py": "mocked",
    "test_gpu_supervisor_error_diagnostics.py": "pure",
    "test_r12c_claim_admission.py": "pure",
    "test_r12c_embedding_service.py": "mocked",
    "test_r12c_embedding_supervisor.py": "mocked",
    "test_r12c_model_service.py": "mocked",
    "test_r12c_tunnel.py": "mocked",
    "test_r12c_worker_compatibility.py": "mocked",
    "test_gpu_test_safety.py": "pure",
    "test_gpu_manager_admin_proxy.py": "pure",
}

_PROCESS_TESTS = {
    ("test_gpu_manager.py", "test_private_file_create_append_and_exclusive_reopen"),
    ("test_gpu_manager.py", "test_private_lock_is_created_and_reused_without_replacement"),
    ("test_gpu_manager.py", "test_private_lock_rejects_existing_wide_acl"),
    ("test_gpu_gte_adapter.py", "test_controlled_lifecycle_and_release_evidence"),
    ("test_gpu_gte_adapter.py", "test_pipe_controls_two_synthetic_cycles_and_idempotency"),
    ("test_gpu_gte_adapter.py", "test_manager_process_exit_during_operation_is_interrupted"),
    ("test_gpu_manager_pipe_process.py", "test_pipe_two_cycles_with_real_synthetic_process"),
    ("test_gpu_supervisor_control_process.py", "test_retained_handle_confirms_natural_exit_without_image_query"),
    ("test_gpu_supervisor_control_process.py", "test_real_managed_manager_reconnect_and_startup_cancel_with_service_substitute"),
    ("test_gpu_supervisor_control_process.py", "test_real_managed_remote_lifecycle_with_service_substitute"),
    ("test_gpu_supervisor_control_process.py", "test_real_fixture_finally_checks_early_failure_without_child_pid"),
    ("test_gpu_supervisor_control_process.py", "test_manager_synthetic_start_process_ownership"),
    ("test_gpu_supervisor_control_process.py", "test_manager_synthetic_start_formal_pipe"),
    ("test_gpu_supervisor_control_process.py", "test_manager_formal_pipe_reconnect_and_stop"),
    ("test_gpu_supervisor_control_process.py", "test_public_stop_join_survives_manager_restart"),
    ("test_gpu_supervisor_control_process.py", "test_failed_start_control_real_process"),
    ("test_r12c22_gpu_telemetry.py", "test_gpu_telemetry_serialization_and_incremental_journal"),
    ("test_r12c_embedding_supervisor.py", "test_managed_venv_executes_interpreter_directly_without_losing_environment"),
    ("test_r12c_embedding_supervisor.py", "test_managed_venv_module_has_same_site_configuration"),
    ("test_r12c_embedding_supervisor.py", "test_shutdown_guard_with_real_owned_process"),
    ("test_r12c_embedding_supervisor.py", "test_startup_real_owned_child_uses_pipe_and_service_lock"),
    ("test_r12c_embedding_supervisor.py", "test_lifecycle_real_child_records_parent_disconnect_during_initialization"),
    ("test_r12c_embedding_supervisor.py", "test_fake_subprocess_lifecycle_restart_and_single_instance"),
    ("test_r12c_embedding_service.py", "test_managed_service_registration_publishes_private_single_link"),
    ("test_r12c_embedding_service.py", "test_managed_service_registration_works_in_long_identity_directory"),
    ("test_r12c_worker_compatibility.py", "test_windows_private_file_acl_and_broad_grant_rejection"),
    ("test_r12c_worker_compatibility.py", "test_windows_acl_check_retries_only_timeout"),
    ("test_r12c_worker_compatibility.py", "test_real_private_store_persists_dummy_and_reloads_after_restart"),
    ("test_r12c_tunnel.py", "test_tunnel_listener_lookup_handles_unbound_port"),
}
_GPU_TESTS = set()

_QUICK_TESTS = {
    ("test_gpu_test_safety.py", "test_process_creation_apis_are_blocked"),
    ("test_gpu_gte_adapter.py", "test_release_preparation_keeps_query_responsive"),
    ("test_gpu_gte_adapter.py", "test_drain_completion_audit_does_not_hold_lifecycle_lock"),
    ("test_gpu_gte_adapter.py", "test_remote_status_does_not_hold_lifecycle_lock"),
    ("test_gpu_gte_adapter.py", "test_release_audit_failure_never_starts_stop"),
    ("test_gpu_gte_adapter.py", "test_release_preparation_is_visible_after_manager_restart"),
    ("test_gpu_gte_adapter.py", "test_interrupted_release_retry_rechecks_claim_before_stop"),
    ("test_gpu_gte_adapter.py", "test_interrupted_release_retry_starts_stop_after_revalidation"),
}

_EXPECTED_VM_NAME = "WMTEWI-GPU-Manager-Eval-e7498bd61d494ed49575411f4ae63016"
_EXPECTED_VM_ID = "4f971be9-c914-4f85-a38d-91e40700e146"
_ACTIVE_ITEM = ContextVar("wmtewi_active_test_item", default=None)
_AUTHORIZED_ITEM_LOCK = threading.Lock()
_AUTHORIZED_ITEM = None
_SESSION_PROCESS_ATTEMPTS = []
_ACTIVE_PROFILE = "quick"
_GUARD_INSTALLED = False
_PROCESS_CREATION_EVENTS = {
    "os.exec",
    "os.execve",
    "os.fork",
    "os.forkpty",
    "os.posix_spawn",
    "os.posix_spawnp",
    "os.spawn",
    "os.startfile",
    "os.system",
    "subprocess.Popen",
}
_ORIGINAL_SUBPROCESS_POPEN = subprocess.Popen
_ORIGINAL_THREAD_START = threading.Thread.start


class ProcessCreationBlocked(RuntimeError):
    """Raised when a no-process test attempts to create an external process."""


def _item_category(item) -> str:
    filename = Path(str(item.path)).name
    if (filename, item.originalname) in _PROCESS_TESTS:
        return "process"
    if (filename, item.originalname) in _GPU_TESTS:
        return "gpu"
    category = _SAFE_MODULES.get(filename)
    if category:
        return category
    return "unclassified"


def _caller_location() -> tuple[str, int, str]:
    for frame_info in inspect.stack()[2:]:
        module = frame_info.frame.f_globals.get("__name__", "")
        if (module not in {__name__, "subprocess", "os"}
                and not module.startswith(("asyncio.", "multiprocessing."))):
            return frame_info.filename, frame_info.lineno, frame_info.function
    return "UNKNOWN", 0, "UNKNOWN"


def _deny_process_creation(creation_type: str) -> None:
    item = _ACTIVE_ITEM.get()
    if item is None and _ACTIVE_PROFILE in {"process", "gpu"}:
        with _AUTHORIZED_ITEM_LOCK:
            item = _AUTHORIZED_ITEM
    if _ACTIVE_PROFILE in {"quick", "full"}:
        reason = "no-process profile"
    else:
        expected_category = {"process": "process", "gpu": "gpu"}.get(_ACTIVE_PROFILE)
        if (item is not None and expected_category is not None
                and _item_category(item) == expected_category
                and item.get_closest_marker("process_allowed") is not None):
            return
        reason = "missing active process_allowed test authorization"
    filename, line, function = _caller_location()
    test_name = item.nodeid if item is not None else "UNKNOWN_BACKGROUND_OR_COLLECTION"
    message = (
        f"PROCESS_CREATION_BLOCKED test={test_name} caller={function} "
        f"location={filename}:{line} type={creation_type} reason={reason}"
    )
    attempt = (creation_type, function, message)
    _SESSION_PROCESS_ATTEMPTS.append((item, attempt))
    if item is not None:
        item._wmtewi_process_creation_attempts.append(attempt)
    raise ProcessCreationBlocked(message)


def _unexpected_process_creation_attempts(item) -> list[str]:
    attempts = getattr(item, "_wmtewi_process_creation_attempts", [])
    get_marker = getattr(item, "get_closest_marker", None)
    marker = get_marker("process_creation_expected") if callable(get_marker) else None
    expected = None
    if marker and hasattr(item, "callspec"):
        api = item.callspec.params.get("api")
        if api in {"subprocess.Popen", "audit:subprocess.Popen"}:
            expected = ("audit:subprocess.Popen", "_attempt_process_creation")
        elif isinstance(api, str):
            expected = (api, "_attempt_process_creation")
    return [message for creation_type, function, message in attempts
            if (creation_type, function) != expected]


def _audit_hook(event: str, _args) -> None:
    if event in _PROCESS_CREATION_EVENTS:
        _deny_process_creation(f"audit:{event}")


def _wrap_process_api(owner, name: str, creation_type: str) -> None:
    original = getattr(owner, name, None)
    if original is None or getattr(original, "_wmtewi_process_guard", False):
        return

    if owner is asyncio and name in {"create_subprocess_exec", "create_subprocess_shell"}:
        async def guarded(*args, **kwargs):
            _deny_process_creation(creation_type)
            return await original(*args, **kwargs)
    else:
        def guarded(*args, **kwargs):
            _deny_process_creation(creation_type)
            return original(*args, **kwargs)

    guarded._wmtewi_process_guard = True
    setattr(owner, name, guarded)


def _install_process_guard() -> None:
    global _GUARD_INSTALLED
    if _GUARD_INSTALLED:
        return
    _wrap_process_api(asyncio, "create_subprocess_exec", "asyncio.create_subprocess_exec")
    _wrap_process_api(asyncio, "create_subprocess_shell", "asyncio.create_subprocess_shell")
    _wrap_process_api(multiprocessing.process.BaseProcess, "start", "multiprocessing.Process.start")
    _wrap_process_api(os, "system", "os.system")
    _wrap_process_api(os, "startfile", "os.startfile")
    for name in dir(os):
        if name.startswith("spawn"):
            _wrap_process_api(os, name, f"os.{name}")
    sys.addaudithook(_audit_hook)
    def start_with_test_context(thread, *args, **kwargs):
        item = _ACTIVE_ITEM.get()
        if item is not None and not getattr(thread, "_wmtewi_context_wrapped", False):
            original_run = thread.run

            def run_with_test_context(*run_args, **run_kwargs):
                token = _ACTIVE_ITEM.set(item)
                try:
                    return original_run(*run_args, **run_kwargs)
                finally:
                    _ACTIVE_ITEM.reset(token)

            thread.run = run_with_test_context
            thread._wmtewi_context_wrapped = True
        return _ORIGINAL_THREAD_START(thread, *args, **kwargs)

    threading.Thread.start = start_with_test_context
    _GUARD_INSTALLED = True


def _read_attestation(path_value: str | None, profile: str) -> dict | None:
    if not path_value:
        return None
    path = Path(path_value)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    required = {"version", "profile", "process_allowed", "run_id", "expires_at", "nonce"}
    if not required.issubset(data):
        return None
    if data["version"] != 1 or data["profile"] != profile or data["process_allowed"] is not True:
        return None
    if profile == "process":
        if not {"vm_name", "vm_id"}.issubset(data):
            return None
        if data["vm_name"] != _EXPECTED_VM_NAME or str(data["vm_id"]).lower() != _EXPECTED_VM_ID:
            return None
    try:
        expires_value = data["expires_at"]
        expires_at = datetime.fromisoformat(
            expires_value[:-1] + "+00:00" if expires_value.endswith("Z") else expires_value
        )
    except (AttributeError, TypeError, ValueError):
        return None
    if expires_at.tzinfo is None or expires_at <= datetime.now(UTC):
        return None
    try:
        uuid.UUID(data["run_id"])
        uuid.UUID(data["nonce"])
    except (AttributeError, TypeError, ValueError):
        return None
    if profile == "gpu":
        if not {"device_model", "device_uuid", "lease_id", "lease_expires_at"}.issubset(data):
            return None
        if (data["device_model"] != "RTX 5090" or not isinstance(data["device_uuid"], str)
                or not data["device_uuid"].strip() or not isinstance(data["lease_id"], str)
                or not data["lease_id"].strip()):
            return None
        try:
            lease_value = data["lease_expires_at"]
            lease_expires_at = datetime.fromisoformat(
                lease_value[:-1] + "+00:00" if lease_value.endswith("Z") else lease_value
            )
        except (AttributeError, TypeError, ValueError):
            return None
        if lease_expires_at.tzinfo is None or lease_expires_at <= datetime.now(UTC):
            return None
    try:
        from apps.local_model_worker.config import _require_private_file

        _require_private_file(path)
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
    return data


def pytest_addoption(parser) -> None:
    group = parser.getgroup("wmtewi GPU test safety")
    group.addoption(
        "--gpu-test-profile",
        choices=("quick", "full", "process", "gpu"),
        default="quick",
        help="Fail-closed GPU test profile; defaults to no-process quick tests.",
    )
    group.addoption(
        "--gpu-process-attestation",
        default=None,
        help="Short-lived attestation emitted only after the dedicated VM identity gate passes.",
    )
    group.addoption(
        "--gpu-admission-attestation",
        default=None,
        help="Short-lived RTX 5090 lease attestation required for real GPU tests.",
    )


def pytest_configure(config) -> None:
    global _ACTIVE_PROFILE
    profile = config.getoption("--gpu-test-profile")
    _ACTIVE_PROFILE = profile
    _SESSION_PROCESS_ATTEMPTS.clear()
    config._wmtewi_process_attestation = _read_attestation(
        config.getoption("--gpu-process-attestation"), "process") if profile == "process" else None
    config._wmtewi_gpu_attestation = _read_attestation(
        config.getoption("--gpu-admission-attestation"), "gpu") if profile == "gpu" else None
    _install_process_guard()


def pytest_ignore_collect(collection_path: Path, config) -> bool | None:
    if collection_path.suffix != ".py" or not collection_path.name.startswith("test_"):
        return None
    profile = config.getoption("--gpu-test-profile")
    filename = collection_path.name
    if profile in {"quick", "full"}:
        return filename not in _SAFE_MODULES
    eligible = _PROCESS_TESTS if profile == "process" else _GPU_TESTS
    return not any(test_filename == filename for test_filename, _ in eligible)


def pytest_collection_modifyitems(config, items) -> None:
    profile = config.getoption("--gpu-test-profile")
    is_collect_only = config.getoption("--collect-only")
    process_attestation = config._wmtewi_process_attestation
    gpu_attestation = config._wmtewi_gpu_attestation
    selected = []
    deselected = []

    for item in items:
        category = _item_category(item)
        item.add_marker(getattr(pytest.mark, category))
        if profile in {"quick", "full"}:
            allowed = category in {"pure", "mocked"}
            if profile == "quick":
                allowed = allowed and (Path(str(item.path)).name, item.originalname) in _QUICK_TESTS
        elif profile == "process":
            allowed = category == "process" and (is_collect_only or process_attestation is not None)
            if category == "process" and process_attestation is not None:
                item.add_marker(pytest.mark.process_allowed)
        else:
            allowed = category == "gpu" and (is_collect_only or gpu_attestation is not None)
            if category == "gpu" and gpu_attestation is not None:
                item.add_marker(pytest.mark.process_allowed)
        if allowed:
            selected.append(item)
        else:
            deselected.append(item)

    if deselected:
        config.hook.pytest_deselected(items=deselected)
    items[:] = selected


def pytest_sessionstart(session) -> None:
    config = session.config
    if config.getoption("--collect-only"):
        return
    profile = config.getoption("--gpu-test-profile")
    if profile == "process" and config._wmtewi_process_attestation is None:
        raise pytest.UsageError("PROCESS profile requires a valid, unexpired dedicated-VM attestation.")
    if profile == "gpu" and config._wmtewi_gpu_attestation is None:
        raise pytest.UsageError("GPU profile requires a valid, unexpired RTX 5090 admission attestation.")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    global _AUTHORIZED_ITEM
    token = _ACTIVE_ITEM.set(item)
    item._wmtewi_process_creation_attempts = []
    with _AUTHORIZED_ITEM_LOCK:
        _AUTHORIZED_ITEM = item
    try:
        yield
    finally:
        with _AUTHORIZED_ITEM_LOCK:
            if _AUTHORIZED_ITEM is item:
                _AUTHORIZED_ITEM = None
        _ACTIVE_ITEM.reset(token)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    unexpected = _unexpected_process_creation_attempts(item)
    if (report.passed and unexpected
            and not getattr(item, "_wmtewi_guard_failure_reported", False)):
        report.outcome = "failed"
        report.longrepr = "Unexpected blocked process creation attempt(s):\n" + "\n".join(
            unexpected
        )
        item._wmtewi_guard_failure_reported = True


def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        counts = Counter((item.nodeid if item is not None else "UNKNOWN_BACKGROUND_OR_COLLECTION", attempt[0])
                         for item, attempt in _SESSION_PROCESS_ATTEMPTS)
        reporter.write_sep("=", "GPU test process guard")
        reporter.write_line(f"blocked_python_process_attempts={len(_SESSION_PROCESS_ATTEMPTS)}")
        for (test_name, creation_type), count in sorted(counts.items()):
            reporter.write_line(f"blocked={count} type={creation_type} test={test_name}")

    unattributed = [attempt[2] for item, attempt in _SESSION_PROCESS_ATTEMPTS if item is None]
    unexpected = []
    seen_items = set()
    for item, _attempt in _SESSION_PROCESS_ATTEMPTS:
        if item is not None and id(item) not in seen_items:
            seen_items.add(id(item))
            unexpected.extend((item, message) for message in _unexpected_process_creation_attempts(item))
    if unexpected:
        if reporter is not None:
            reporter.write_sep("!", "Unexpected blocked process attempts from test threads")
            for item, message in unexpected:
                reporter.write_line(f"test={item.nodeid} {message}")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if unattributed:
        if reporter is not None:
            reporter.write_sep("!", "Blocked process creation outside an active test context")
            for message in unattributed:
                reporter.write_line(message)
        if exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
