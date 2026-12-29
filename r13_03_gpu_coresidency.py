"""R13-03 GPU co-residency verification: qwen + tts resident simultaneously."""
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from apps.local_model_worker.gpu_manager import gpu_status
from scripts.gpu_pool import catalog, create_pool  # noqa: E402

root = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU"
specs = catalog()
pool, directory = create_pool(root, specs)


def gpu():
    return gpu_status()["devices"][0]


def snap(d):
    return {k: d[k] for k in ("total_mib", "used_mib", "free_mib")}


base = gpu()
out = {"baseline": snap(base)}

# Load LLM, keep resident
r1 = pool.infer("qwen-test", "Reply with only the sum of 19 and 23.", timeout=180)
q = gpu()
out["qwen_result"] = r1
out["qwen_loaded"] = snap(q)

# Load TTS while qwen resident -> expect NO eviction now (tts budget 5120)
r2 = pool.infer("tts-test", "你好，今天的模型切换测试完成了。", timeout=180)
t = gpu()
out["tts_result_sha256"] = hashlib.sha256(r2).hexdigest() if isinstance(r2, bytes) else r2
out["both_loaded"] = snap(t)

out["qwen_state"] = pool.slots["qwen-test"].state
out["tts_state"] = pool.slots["tts-test"].state
out["coresident"] = (pool.slots["qwen-test"].state == "READY"
                     and pool.slots["tts-test"].state == "READY")
out["free_after_both"] = t["free_mib"]
out["reserve_mib"] = pool.reserve
out["reserve_ok"] = t["free_mib"] >= pool.reserve

# Release both (strict verification)
released = []
for name in ("qwen-test", "tts-test"):
    if pool.status(name)["models"][0]["state"] == "READY":
        pool.release(name)
        released.append(name)
out["released"] = released
final = gpu()
out["final_gpu"] = snap(final)
out["final_delta_mib"] = final["used_mib"] - base["used_mib"]

print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
