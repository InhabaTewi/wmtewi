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
    CloudWorkerError,
    WorkerCloudClient,
)
from apps.local_model_worker.config import load_config, read_token
from apps.local_model_worker.runtime import LocalInferenceClient, LocalWorkerRuntime, close_runtime, redact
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
        registration = WorkerRegisterRequest(
            worker_id=config.worker_id,
            **runtime._metadata(state, WorkerStatus.REGISTERING),
        )
        # Registration is best-effort: the worker may already exist in the
        # registry. A 5xx here must not stop the heartbeat from keeping the
        # worker ONLINE, so fall through and still heartbeat.
        try:
            response = await runtime.cloud.register(registration)
            runtime.heartbeat_interval_seconds = min(60, max(5, response.heartbeat_interval_seconds))
            # Sole registrant: persist the freshly rotated per-worker token so
            # the training executor can read it without ever registering itself.
            runtime.persist_worker_token(getattr(response, "worker_token", None))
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

    await runtime.cloud.heartbeat(
        config.worker_id,
        WorkerHeartbeatRequest(**runtime._metadata(state, heartbeat_status)),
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

    lock = SingleInstanceLock(args.lock_file)
    if not lock.acquire():
        print(json.dumps({"event": "already_running", "worker_id": config.worker_id, "claim": "NONE"}, ensure_ascii=True), flush=True)
        return 0

    runtime = LocalWorkerRuntime(config, None, LocalInferenceClient(config))
    try:
        env_file = args.config if args.config.suffix.lower() != ".json" else Path(".env.worker")
        try:
            token = read_token(config.worker_token_file, env_file=env_file)
        except ValueError as exc:
            print(str(exc))
            await close_runtime(runtime)
            return 2
        if not config.cloud_base_url:
            print("CLOUD_BASE_URL_REQUIRED")
            await close_runtime(runtime)
            return 2

        runtime.cloud = WorkerCloudClient(config, token)
        print(json.dumps({"event": "started", "mode": "heartbeat-only", "claim": "NONE"}, ensure_ascii=True), flush=True)
        while True:
            try:
                await _heartbeat_loop(config, runtime)
                await asyncio.sleep(runtime.heartbeat_interval_seconds)
            except CloudAuthenticationError:
                print("WORKER_AUTHENTICATION_FAILED")
                return 2
            except CloudWorkerError as exc:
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
