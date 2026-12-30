# -*- coding: utf-8 -*-
"""Supervisor: owns the llama-server subprocess and auto-restarts it on wedge.

llama.cpp b11146 wedges every ~400-500 completions with Qwen3.5-9B Q8_0: a
generation hangs and the single slot never recovers. The runner detects the
wedge (trivial completion probe fails) and exits with code 3. This supervisor
then kills the server, relaunches it, and re-runs the (resumable) runner until
it exits 0 (all groups done).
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
RUNNER = str(Path(__file__).parent / "runner.py")
SERVER_LOG = str(Path(__file__).parent / "results" / "server.log")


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
           "--n-gpu-layers", "99", "--ctx-size", "8192", "--parallel", "1"]
    # b11146 hangs erratically when reusing the ggml graph across decode steps
    # ("graphs reused" counter climbs, then a generation wedges forever).
    # Disable that graph-reuse path (NOT the CUDA graphs, which are fine/fast).
    env = {**os.environ, "LLAMA_GRAPH_REUSE_DISABLE": "1"}
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
    return proc


def main() -> int:
    env = {**os.environ, "PYTHONUTF8": "1"}
    restart = 0
    while True:
        # Ensure the port is free (previous server fully dead).
        waited = 0
        while not port_free():
            if waited % 30 == 0:
                print(f"[supervise] port 25112 still busy, waiting...", flush=True)
            time.sleep(2)
            waited += 2
        print(f"[supervise] starting llama-server (restart #{restart})...", flush=True)
        proc = start_server()
        try:
            if not wait_health():
                print("[supervise] server failed to become healthy; killing.", flush=True)
                proc.kill()
                time.sleep(5)
                restart += 1
                continue
            print("[supervise] server healthy; running runner.", flush=True)
            rc = subprocess.run([PY, RUNNER], env=env).returncode
        finally:
            proc.kill()
            time.sleep(5)
        if rc == 0:
            print("[supervise] runner completed all groups. DONE.", flush=True)
            return 0
        print(f"[supervise] runner exited {rc}; restarting server to recover from wedge.",
              flush=True)
        restart += 1


if __name__ == "__main__":
    sys.exit(main())
