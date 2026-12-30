"""Own the loopback-only R12-C staging GTE reverse SSH tunnel."""

import argparse
import os
import signal
import subprocess
import time
from pathlib import Path

from apps.local_model_worker.config import _require_private_directory
from scripts.windows_worker_heartbeat import SingleInstanceLock


def run(identity_directory: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("Embedding tunnel requires Windows")
    _require_private_directory(identity_directory)
    stop = identity_directory / "r12c14-embedding-tunnel.stop"
    if stop.exists():
        raise RuntimeError("Embedding tunnel stop marker already exists")
    lock = SingleInstanceLock(identity_directory / "r12c14-embedding-tunnel.lock")
    if not lock.acquire():
        raise RuntimeError("Another process owns the embedding tunnel")
    try:
        while not stop.exists():
            process = subprocess.Popen(
                [
                    "ssh", "-N", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                    "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
                    "-o", "ServerAliveCountMax=2", "-R",
                    "127.0.0.1:25112:127.0.0.1:25110", "AliyunServer2",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
            print("EMBEDDING_TUNNEL_CHILD_STARTED", process.pid, flush=True)
            try:
                while process.poll() is None and not stop.exists():
                    time.sleep(2)
            finally:
                if process.poll() is None:
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        print("EMBEDDING_TUNNEL_GRACEFUL_STOP_WAITING", flush=True)
                        process.wait()
            print("EMBEDDING_TUNNEL_CHILD_EXITED", process.returncode, flush=True)
            if not stop.exists():
                time.sleep(5)
    finally:
        lock.release()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity-directory", type=Path, required=True)
    args = parser.parse_args()
    run(args.identity_directory)


if __name__ == "__main__":
    main()
