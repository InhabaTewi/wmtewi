"""R13-03 section 五 item K: continuous stability soak (>= 30 min).

Keeps qwen-test resident and repeatedly generates for the soak duration,
recording per-iteration token rate, free VRAM, and any abnormal exit or OOM.
Writes to r13_03_gpu_soak.result.json.

Usage:
  python r13_03_gpu_soak.py [--soak-seconds N] [--iter-interval S]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from apps.local_model_worker.gpu_manager import gpu_status  # noqa: E402
from scripts.gpu_pool import catalog, create_pool  # noqa: E402

ROOT = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU"
LLM_SHORT = "Reply with only the sum of 19 and 23."


def snap(d: dict) -> dict:
    return {k: d[k] for k in ("total_mib", "used_mib", "free_mib")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--soak-seconds", type=int,
                        default=int(os.environ.get("R13_SOAK_SECONDS", "1800")))
    parser.add_argument("--iter-interval", type=float, default=5.0)
    args = parser.parse_args()

    specs = [s for s in catalog() if s.model_instance_id == "qwen-test"]
    pool, directory = create_pool(ROOT, specs)
    base = gpu_status()["devices"][0]
    peak = {**snap(base), "peak_at": "baseline"}
    out = {"baseline": snap(base), "seconds": args.soak_seconds,
           "iter_interval": args.iter_interval, "iterations": [],
           "pool_run_id": directory.name}

    def llm():
        with pool.lease("qwen-test", timeout=300) as provider:
            t0 = time.monotonic()
            result = provider.chat_detailed([{"role": "user", "content": LLM_SHORT}], 64)
            total = time.monotonic() - t0
            tok_s = (result.completion_tokens / total) if (result.completion_tokens
                                                           and total > 0) else None
            return {"tok_s": round(tok_s, 2) if tok_s else None,
                    "total_s": round(total, 3),
                    "completion_tokens": result.completion_tokens,
                    "finish_reason": result.finish_reason}

    try:
        # Warm-up: first lease loads the model.
        llm()
        deadline = time.monotonic() + args.soak_seconds
        n = 0
        abnormal = False
        while time.monotonic() < deadline:
            n += 1
            dev = gpu_status()["devices"][0]
            if dev["used_mib"] > peak["used_mib"]:
                peak = {**snap(dev), "peak_at": f"iteration_{n}"}
            try:
                r = llm()
                r["n"] = n
                r["t"] = round(time.monotonic(), 1)
                r["free_mib"] = dev["free_mib"]
                out["iterations"].append(r)
            except Exception as exc:  # noqa: BLE001
                abnormal = True
                out["iterations"].append({"n": n, "ok": False,
                                          "error": f"{type(exc).__name__}:{exc}",
                                          "t": round(time.monotonic(), 1)})
                break
            time.sleep(args.iter_interval)
        out["iterations_total"] = n
        out["abnormal_exit"] = abnormal
        out["final_state"] = pool.slots["qwen-test"].state
    finally:
        released = []
        for name in pool.slots:
            if pool.status(name)["models"][0]["state"] == "READY":
                pool.release(name)
                released.append(name)
        out["released_at_end"] = released
        final = gpu_status()["devices"][0]
        out["final_gpu"] = snap(final)
        out["final_delta_mib"] = final["used_mib"] - base["used_mib"]
        out["peak_vram"] = peak
        out["oom_any"] = final["free_mib"] < 0

    result_path = Path(__file__).with_suffix(".result.json")
    result_path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str),
                           encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
