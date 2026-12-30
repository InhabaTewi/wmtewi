# -*- coding: utf-8 -*-
"""R13-04-V5 supervisor: owns llama-server, auto-restarts on wedge.

llama.cpp b11146 wedges every ~400-500 completions with Qwen3.5-9B Q8_0.
The runner detects the wedge (trivial probe fails) and exits code 3; this
supervisor kills + relaunches the server and re-runs the (resumable) runner.

Usage:
    python supervise_v5.py --phase smoke
    python supervise_v5.py --phase phase1
    python supervise_v5.py --phase phase5 --candidates G0,G3,G6,G7
"""
from __future__ import annotations

import argparse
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
RUNNER = str(Path(__file__).parent / "runner_v5.py")
LOG_DIR = Path(__file__).parent.parent / "results"
SERVER_LOG = str(LOG_DIR / "server.log")
GPU_LOG = str(LOG_DIR / "gpu.log")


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


def log_gpu() -> None:
    """Append one nvidia-smi snapshot (best effort; skip if nvidia-smi absent)."""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=timestamp,memory.used,memory.total,utilization.gpu,temperature.gpu",
             "--format=csv,noheader"],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0:
            with open(GPU_LOG, "a", encoding="utf-8") as fh:
                fh.write(r.stdout.strip() + "\n")
    except Exception:
        pass


def start_server() -> subprocess.Popen:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = open(SERVER_LOG, "ab")
    cmd = [SERVER_EXE, "-m", MODEL, "--host", "127.0.0.1", "--port", "25112",
           "--n-gpu-layers", "99", "--ctx-size", "8192", "--parallel", "1",
           "-sps", "0"]  # slot-prompt-similarity 0 -> avoid LCP slot reuse wedge
    env = {**os.environ, "LLAMA_GRAPH_REUSE_DISABLE": "1"}
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
    return proc


def runner_cmd(phase: str, group: str | None, candidates: str | None) -> list[str]:
    cmd = [PY, RUNNER, "--phase", phase]
    if group:
        cmd += ["--group", group]
    if candidates:
        cmd += ["--candidates", candidates]
    return cmd


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True)
    ap.add_argument("--group", default=None)
    ap.add_argument("--candidates", default=None)
    args = ap.parse_args()

    env = {**os.environ, "PYTHONUTF8": "1"}
    cmd = runner_cmd(args.phase, args.group, args.candidates)
    print(f"[supervise] runner cmd: {' '.join(cmd)}", flush=True)
    restart = 0
    while True:
        waited = 0
        while not port_free():
            if waited % 30 == 0:
                print(f"[supervise] port 25112 still busy, waiting...", flush=True)
            time.sleep(2)
            waited += 2
        print(f"[supervise] starting llama-server (restart #{restart})...", flush=True)
        proc = start_server()
        rc = 1
        try:
            if not wait_health():
                print("[supervise] server failed to become healthy; killing.", flush=True)
                proc.kill()
                time.sleep(5)
                restart += 1
                continue
            print("[supervise] server healthy; running runner.", flush=True)
            log_gpu()
            rc = subprocess.run(cmd, env=env).returncode
        finally:
            proc.kill()
            time.sleep(5)
        if rc == 0:
            print("[supervise] runner completed. DONE.", flush=True)
            return 0
        print(f"[supervise] runner exited {rc}; restarting to recover from wedge.",
              flush=True)
        restart += 1


if __name__ == "__main__":
    sys.exit(main())
