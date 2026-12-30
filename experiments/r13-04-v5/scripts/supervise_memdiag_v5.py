# -*- coding: utf-8 -*-
"""Supervisor for the §13 memory boundary diagnostics.

memory_diag_v5.py does NOT start its own server and is resumable + aborts with
exit code 3 after 3 consecutive timeouts (llama.cpp wedge). This wrapper owns
the llama-server and re-runs memory_diag on exit 3, mirroring supervise_v5.py.

Reuses the tested server-management primitives from supervise_v5.py.

Usage:
    python supervise_memdiag_v5.py --candidates G0,G3,G6,G7
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import supervise_v5 as S

MEMDIAG = str(Path(__file__).parent / "memory_diag_v5.py")


def memdiag_cmd(candidates: str) -> list[str]:
    return [S.PY, MEMDIAG, "--candidates", candidates]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", required=True)
    args = ap.parse_args()

    env = {**os.environ, "PYTHONUTF8": "1"}
    cmd = memdiag_cmd(args.candidates)
    print(f"[memdiag-supervise] runner cmd: {' '.join(cmd)}", flush=True)
    restart = 0
    while True:
        waited = 0
        while not S.port_free():
            if waited % 30 == 0:
                print("[memdiag-supervise] port 25112 still busy, waiting...",
                      flush=True)
            time.sleep(2)
            waited += 2
        print(f"[memdiag-supervise] starting llama-server (restart #{restart})...",
              flush=True)
        proc = S.start_server()
        rc = 1
        try:
            if not S.wait_health():
                print("[memdiag-supervise] server failed to become healthy; "
                      "killing.", flush=True)
                proc.kill()
                time.sleep(5)
                restart += 1
                continue
            print("[memdiag-supervise] server healthy; running memory_diag.",
                  flush=True)
            S.log_gpu()
            rc = subprocess.run(cmd, env=env).returncode
        finally:
            proc.kill()
            time.sleep(5)
        if rc == 0:
            print("[memdiag-supervise] memory_diag completed. DONE.", flush=True)
            return 0
        print(f"[memdiag-supervise] memory_diag exited {rc}; restarting to "
              f"recover from wedge.", flush=True)
        restart += 1


if __name__ == "__main__":
    sys.exit(main())
