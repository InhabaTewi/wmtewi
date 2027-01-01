"""Own the loopback-only R12-C staging GTE reverse SSH tunnel."""

import argparse
import os
import re
import shlex
import signal
import subprocess
import time
from pathlib import Path

from apps.local_model_worker.config import _require_private_directory
from scripts.windows_worker_heartbeat import SingleInstanceLock

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=10"]
SSH_HOST = "AliyunServer2"


def socket_helper() -> Path:
    return Path(__file__).with_name("r13_07_prepare_embedding_socket.py")


def prepare_remote_socket(remote_socket: str, socket_uid: int | None = None) -> bool:
    source = socket_helper().read_bytes()
    command = shlex.join(["python3", "-", remote_socket, *([] if socket_uid is None else [str(socket_uid)])])
    try:
        result = subprocess.run(
            [*SSH, "-T", SSH_HOST, command], input=source, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, timeout=15,
        )
    except subprocess.TimeoutExpired:
        print("EMBEDDING_SOCKET_PREPARE_TIMEOUT", flush=True)
        return False
    if result.returncode:
        diagnostic = re.search(rb"EMBEDDING_SOCKET_PREPARE_FAILED ([A-Za-z]+)", result.stderr)
        kind = diagnostic[1].decode("ascii") if diagnostic else "SSH_OR_PREPARE_COMMAND_FAILED"
        print(f"EMBEDDING_SOCKET_PREPARE_FAILED {kind} exit={result.returncode}", flush=True)
        return False
    return True


def run(identity_directory: Path, remote_socket: str | None = None, local_port: int = 25110,
        socket_uid: int | None = None) -> None:
    if os.name != "nt":
        raise RuntimeError("Embedding tunnel requires Windows")
    _require_private_directory(identity_directory)
    if not 1024 <= local_port <= 65535 or (
        remote_socket is not None and not re.fullmatch(r"/(?:[A-Za-z0-9_-]+/)+[A-Za-z0-9_-]+\.sock", remote_socket)
    ):
        raise ValueError("Invalid loopback port or absolute Unix socket path")
    if socket_uid is not None and (not remote_socket or not 1 <= socket_uid < 2**31):
        raise ValueError("A non-root socket owner requires a private reverse Unix socket")
    remote = remote_socket or "127.0.0.1:25112"
    stop = identity_directory / "r12c14-embedding-tunnel.stop"
    if stop.exists():
        raise RuntimeError("Embedding tunnel stop marker already exists")
    lock = SingleInstanceLock(identity_directory / "r12c14-embedding-tunnel.lock")
    if not lock.acquire():
        raise RuntimeError("Another process owns the embedding tunnel")
    try:
        while not stop.exists():
            if remote_socket:
                owner_args = () if socket_uid is None else (socket_uid,)
                if not prepare_remote_socket(remote_socket, *owner_args):
                    time.sleep(5)
                    continue
            if stop.exists():
                break
            mode = ["-N"]
            command = []
            if socket_uid is not None:
                # OpenSSH creates the socket before executing this command in the same session.
                mode = ["-T"]
                command = [shlex.join(["python3", "-c", socket_helper().read_text(encoding="utf-8") +
                    "\nsys.stdin.buffer.read(1)\n", remote, str(socket_uid), "assign"])]
            process = subprocess.Popen(
                [
                    *SSH, *mode, "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=10",
                    "-o", "ServerAliveCountMax=2", "-R",
                    f"{remote}:127.0.0.1:{local_port}", SSH_HOST, *command,
                ],
                stdin=subprocess.DEVNULL if socket_uid is None else subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
            print("EMBEDDING_TUNNEL_CHILD_STARTED", process.pid, flush=True)
            try:
                while process.poll() is None and not stop.exists():
                    time.sleep(2)
            finally:
                if socket_uid is not None and process.stdin:
                    process.stdin.close()
                if process.poll() is None:
                    try:
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                        process.wait(timeout=10)
                    except (OSError, subprocess.TimeoutExpired):
                        if process.poll() is None:
                            print("EMBEDDING_TUNNEL_STOPPING_OWNED_CHILD", flush=True)
                            process.terminate()
                            process.wait(timeout=5)
            print("EMBEDDING_TUNNEL_CHILD_EXITED", process.returncode, flush=True)
            if not stop.exists():
                time.sleep(5)
    finally:
        lock.release()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--identity-directory", type=Path, required=True)
    parser.add_argument("--remote-socket", help="Absolute socket in a pre-provisioned private directory")
    parser.add_argument("--socket-uid", type=int, help="UID of the dedicated directory and Core user")
    parser.add_argument("--local-port", type=int, default=25110)
    args = parser.parse_args()
    run(args.identity_directory, args.remote_socket, args.local_port, args.socket_uid)


if __name__ == "__main__":
    main()
