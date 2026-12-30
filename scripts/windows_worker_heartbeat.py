"""Persistent heartbeat-only worker.

Registers once, then continuously heartbeats the Cloud worker registry WITHOUT
claiming inference jobs. This keeps the worker visible as ONLINE so the Cloud
can later dispatch a `local_inference` canary job, while never pulling/executing
jobs itself (claim is intentionally absent here).
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from apps.local_model_worker.client import (
    CloudAuthenticationError,
    CloudProtocolError,
    CloudWorkerError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import _require_private_directory, load_config, read_r12c_credentials, read_token
from apps.local_model_worker.runtime import LocalInferenceClient, LocalWorkerRuntime, close_runtime, redact
from apps.local_model_worker.r12c_schemas import R12CWorkerHeartbeatRequest, R12CWorkerRegisterRequest
from packages.schemas.worker import (
    WorkerHeartbeatRequest,
    WorkerRegisterRequest,
    WorkerStatus,
)


DEFAULT_CONFIG = Path("D:/inaba-local-model/worker/local_worker.config.json")
DEFAULT_LOCK_FILE = Path("D:/inaba-local-model/worker/heartbeat.lock")


class SingleInstanceLock:
    """Prevent more than one heartbeat worker on the same machine.

    Holds an exclusive non-blocking byte-range lock on a file. On Windows the
    OS releases the lock automatically when the owning process exits (even on a
    hard kill), so a stale lock file is never left behind. On POSIX platforms
    ``flock`` provides the same guarantee.
    """

    def __init__(self, path: Path):
        self.path = path
        self._handle = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+b")
        try:
            _lock_exclusive(handle)
        except (OSError, ValueError):
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is not None:
            try:
                self._handle.close()
            finally:
                self._handle = None


def _lock_exclusive(handle) -> None:
    handle.seek(0)
    if handle.read(1) == b"":
        handle.write(b"\0")
        handle.flush()
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


async def _heartbeat_loop(config, runtime) -> None:
    state = await runtime.status()
    healthy = state["local_inference"]["status"] == "online"
    heartbeat_status = WorkerStatus.ONLINE if healthy else WorkerStatus.DEGRADED

    if not runtime.registered:
        registration_type = R12CWorkerRegisterRequest if config.auth_mode == "r12c" else WorkerRegisterRequest
        registration = registration_type(
            worker_id=config.worker_id,
            **runtime._metadata(state, WorkerStatus.REGISTERING),
        )
        try:
            response = await runtime.register_worker(registration)
            runtime.heartbeat_interval_seconds = min(60, max(5, response.heartbeat_interval_seconds))
            print(
                json.dumps(
                    {
                        "event": "registered",
                        "worker_id": config.worker_id,
                        "heartbeat_interval_seconds": runtime.heartbeat_interval_seconds,
                    },
                    ensure_ascii=True,
                ),
                flush=True,
            )
        except CloudWorkerError as exc:
            if config.auth_mode == "r12c":
                raise
            print(
                json.dumps(
                    {
                        "event": "register_deferred",
                        "worker_id": config.worker_id,
                        "error_type": type(exc).__name__,
                        "detail": str(exc),
                    },
                    ensure_ascii=True,
                ),
                flush=True,
            )
        runtime.registered = True

    heartbeat_type = R12CWorkerHeartbeatRequest if config.auth_mode == "r12c" else WorkerHeartbeatRequest
    await runtime.cloud.heartbeat(
        config.worker_id,
        heartbeat_type(**runtime._metadata(state, heartbeat_status)),
    )
    print(
        json.dumps(
            {
                "event": "heartbeat",
                "worker_id": config.worker_id,
                "status": heartbeat_status.value,
                "claim": "NONE",
            },
            ensure_ascii=True,
        ),
        flush=True,
    )


async def _run(args) -> int:
    try:
        config = load_config(args.config)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "CONFIG_ERROR", "detail": str(exc)}))
        return 2

    lock_path = args.lock_file
    if config.auth_mode == "r12c":
        worker_path = config.r12c_worker_token_file
        if worker_path is None:
            print("R12C_WORKER_TOKEN_PATH_REQUIRED")
            return 2
        lock_path = worker_path.parent / "heartbeat.lock"
        if args.lock_file != DEFAULT_LOCK_FILE and args.lock_file.absolute() != lock_path.absolute():
            print("R12C_PRIVATE_LOCK_PATH_REQUIRED")
            return 2
        try:
            _require_private_directory(worker_path.parent)
        except ValueError as exc:
            print(str(exc))
            return 2
        if lock_path.is_symlink():
            print("R12C_PRIVATE_LOCK_PATH_REQUIRED")
            return 2
    lock = SingleInstanceLock(lock_path)
    if not lock.acquire():
        print(json.dumps({"event": "already_running", "worker_id": config.worker_id, "claim": "NONE"}, ensure_ascii=True), flush=True)
        return 0

    runtime = LocalWorkerRuntime(config, None, LocalInferenceClient(config))
    try:
        env_file = args.config if args.config.suffix.lower() != ".json" else Path(".env.worker")
        try:
            if config.auth_mode == "r12c":
                token, credential_kind = read_r12c_credentials(config)
                runtime.registered = credential_kind == "worker"
            else:
                token = read_token(config.worker_token_file, env_file=env_file)
                credential_kind = "legacy"
        except ValueError as exc:
            print(str(exc))
            await close_runtime(runtime)
            return 2
        if not config.cloud_base_url:
            print("CLOUD_BASE_URL_REQUIRED")
            await close_runtime(runtime)
            return 2

        runtime.cloud = WorkerCloudClient(config, token, credential_kind=credential_kind)
        print(json.dumps({"event": "started", "mode": "heartbeat-only", "claim": "NONE"}, ensure_ascii=True), flush=True)
        while True:
            try:
                await _heartbeat_loop(config, runtime)
                await asyncio.sleep(runtime.heartbeat_interval_seconds)
            except CloudAuthenticationError:
                print("WORKER_AUTHENTICATION_FAILED")
                return 2
            except CloudWorkerError as exc:
                if config.auth_mode == "r12c" and isinstance(exc, CloudProtocolError):
                    print("CLOUD_WORKER_PROTOCOL_ERROR")
                    return 2
                print(
                    json.dumps(
                        {
                            "event": "cloud_unavailable",
                            "error_type": type(exc).__name__,
                            "detail": str(exc),
                            "retry_seconds": 5,
                        },
                        ensure_ascii=True,
                    )
                )
                await asyncio.sleep(5)
    finally:
        await close_runtime(runtime)
        lock.release()


def main() -> int:
    parser = argparse.ArgumentParser(description="Persistent heartbeat-only worker (no claim)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--lock-file", type=Path, default=DEFAULT_LOCK_FILE)
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
