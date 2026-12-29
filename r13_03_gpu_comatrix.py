"""R13-03 GPU co-residency / unload-reload / footprint matrix (real, non-elevated)."""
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
out = {
    "baseline": snap(base),
    "events": [],
}

# 1) LLM alone
r1 = pool.infer("qwen-test", "Reply with only the sum of 19 and 23.", timeout=180)
q = gpu()
out["qwen_result"] = r1
out["qwen_loaded"] = snap(q)
out["qwen_footprint_mib"] = q["used_mib"] - base["used_mib"]

# 2) TTS while qwen resident -> expect eviction of qwen (lower free than tts budget+reserve)
r2 = pool.infer("tts-test", "你好，今天的模型切换测试完成了。", timeout=180)
t = gpu()
out["tts_result_sha256"] = hashlib.sha256(r2).hexdigest() if isinstance(r2, bytes) else r2
out["tts_after"] = snap(t)
out["tts_footprint_mib"] = t["used_mib"] - base["used_mib"]
out["qwen_state_after_tts"] = pool.slots["qwen-test"].state
out["qwen_eviction_evidence"] = pool.slots["qwen-test"].release_evidence

# 3) Reload LLM (tts resident) -> expect eviction of tts, reload qwen
r3 = pool.infer("qwen-test", "Reply with only the sum of 19 and 23.", timeout=180)
q2 = gpu()
out["qwen_reloaded_result"] = r3
out["qwen_reloaded"] = snap(q2)
out["tts_state_after_qwen"] = pool.slots["tts-test"].state
out["tts_eviction_evidence"] = pool.slots["tts-test"].release_evidence

# 4) Co-residency feasibility math
qwen_fp = out["qwen_footprint_mib"]
tts_fp = out["tts_footprint_mib"]
out["coresidency_math"] = {
    "baseline_used_mib": base["used_mib"],
    "qwen_footprint_mib": qwen_fp,
    "tts_footprint_mib": tts_fp,
    "physical_sum_mib": base["used_mib"] + qwen_fp + tts_fp,
    "total_mib": base["total_mib"],
    "physical_margin_mib": base["total_mib"] - (base["used_mib"] + qwen_fp + tts_fp),
    "budget_sum_mib": sum(s.spec.budget_mib for s in pool.slots.values() if not s.spec.disabled_reason),
    "budget_note": "pool reserves budget_mib + 2048 per admission; qwen(20480)+tts(10240)=30720 budget",
}

# 5) Release all remaining READY models (strict verification)
released = []
for name in pool.slots:
    if pool.status(name)["models"][0]["state"] == "READY":
        pool.release(name)
        released.append(name)
out["released_at_end"] = released
final = gpu()
out["final_gpu"] = snap(final)
out["final_delta_mib"] = final["used_mib"] - base["used_mib"]

print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
