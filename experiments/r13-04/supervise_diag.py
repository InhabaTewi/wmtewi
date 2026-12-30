# -*- coding: utf-8 -*-
"""Supervisor for memory_diag.py: owns llama-server, restarts on wedge (exit 3).

memory_diag.py builds long multi-turn conversations. With graph reuse already
disabled, those still wedge in the prompt-caching / LCP slot-reuse path, so we
also pass --no-cache-prompt. memory_diag.py is resumable (checkpoints per
conversation) and exits 3 on a detected wedge; this supervisor restarts the
server and re-runs it until it exits 0.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:25112"
SERVER_EXE = r"D:\AIGC\runtimes\llama.cpp\b11146\llama-server.exe"
MODEL = r"D:\AIGC\models\Qwen3.5-9B\gguf\Q8_0\Qwen3.5-9B-Q8_0.gguf"
PY = r"D:/AIGC/wmtewi-r13-03-rc1/.venv-win/Scripts/python.exe"
DIAG = str(Path(__file__).parent / "memory_diag.py")
SERVER_LOG = str(Path(__file__).parent / "results" / "server_diag.log")


def port_free() -> bool:
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(("127.0.0.1", 25112))
        s.close()
        return False
    except OSError:
        return True


def wait_health(timeout: float = 300.0) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = httpx.get(BASE + "/health", timeout=3, trust_env=False)
            if r.status_code == 200 and r.json().get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def start_server() -> subprocess.Popen:
    Path(SERVER_LOG).parent.mkdir(parents=True, exist_ok=True)
    log = open(SERVER_LOG, "ab")
    cmd = [SERVER_EXE, "-m", MODEL, "--host", "127.0.0.1", "--port", "25112",
           "--n-gpu-layers", "99", "--ctx-size", "8192", "--parallel", "1",
           "--no-cache-prompt", "--slot-prompt-similarity", "0"]
    env = {**os.environ, "LLAMA_GRAPH_REUSE_DISABLE": "1"}
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
    return proc


def main() -> int:
    env = {**os.environ, "PYTHONUTF8": "1"}
    restart = 0
    while True:
        waited = 0
        while not port_free():
            if waited % 30 == 0:
                print("[diag-supervise] port 25112 still busy, waiting...", flush=True)
            time.sleep(2)
            waited += 2
        print(f"[diag-supervise] starting llama-server (restart #{restart})...", flush=True)
        proc = start_server()
        try:
            if not wait_health():
                print("[diag-supervise] server failed to become healthy; killing.", flush=True)
                proc.kill()
                time.sleep(5)
                restart += 1
                continue
            print("[diag-supervise] server healthy; running memory_diag.", flush=True)
            rc = subprocess.run([PY, DIAG], env=env).returncode
        finally:
            proc.kill()
            time.sleep(5)
        if rc == 0:
            print("[diag-supervise] memory_diag completed. DONE.", flush=True)
            return 0
        print(f"[diag-supervise] memory_diag exited {rc}; restarting server to recover from wedge.",
              flush=True)
        restart += 1


if __name__ == "__main__":
    sys.exit(main())
