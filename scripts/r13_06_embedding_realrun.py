"""R13-06 WINDOWS-02: real GTE embedding inference acceptance.

Loads the pinned GTE-Qwen2-1.5B-instruct assets, runs >=10 semantic contrast
groups (near vs unrelated), verifies dimension/finiteness, unload+reload, and
repeated-call stability. No mock, random, or fixed vectors.

Run with the GTE service venv (has torch+transformers) and worktree PYTHONPATH:
  $env:PYTHONUTF8='1'
  $env:PYTHONPATH='D:\AIGC\wmtewi-r13-06-integration'
  & 'C:\Program Files\WMTEWI\GPUManager\runtime\gte-venv\Scripts\python.exe' scripts\r13_06_embedding_realrun.py
"""
import json
import math
import sys
import time
from pathlib import Path

MODEL_DIR = Path(r"D:\AIGC\models\R12-C-10-gte-Qwen2-1.5B-instruct-a9af15a6372d7d6b25e9fb07c2ccb9e1fe645644")

# Each group: (query, semantically-near, semantically-unrelated)
GROUPS = [
    ("今天天气很好，阳光明媚", "外面风和日丽，是个大晴天", "我最近在研究股票投资策略"),
    ("我中午吃了一碗牛肉面", "午餐我吃的是牛肉拉面", "这台汽车需要更换机油了"),
    ("人工智能正在改变世界", "机器学习技术正在推动社会变革", "昨晚的足球比赛踢成了平局"),
    ("小猫躺在沙发上睡觉", "那只猫正趴在沙发上休息", "量子纠缠现象很难直观理解"),
    ("请帮我把窗户打开", "能否帮我把窗子开一下", "Python是一种解释型编程语言"),
    ("北京是中国的首都", "中华人民共和国的首都是北京", "这道菜需要大火爆炒三分钟"),
    ("他非常喜欢打篮球", "篮球是他最喜欢的体育运动", "这首钢琴曲的旋律很优美"),
    ("我的手机快没电了", "手机电量已经耗尽了", "院子里的花需要每天浇水"),
    ("这家餐厅的菜很好吃", "这家饭馆的菜品味道真不错", "明天可能有冷空气南下"),
    ("天气预报说明天有雨", "气象台预报明天会降雨", "我在网上买了一件外套"),
    ("苹果是一种常见水果", "苹果属于蔷薇科的水果", "高铁是一种快速的交通工具"),
    ("早上好，很高兴认识你", "你好，见到你非常高兴", "这份财务报表需要重新核对"),
]

DIMENSION = 1536


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb)


def finite(v: list[float]) -> bool:
    return all(math.isfinite(x) for x in v)


def run_once(engine) -> dict:
    texts = [g[0] for g in GROUPS] + [g[1] for g in GROUPS] + [g[2] for g in GROUPS]
    t0 = time.perf_counter()
    vectors = engine.embed(texts)
    elapsed = time.perf_counter() - t0
    dim_ok = all(len(v) == DIMENSION for v in vectors)
    finite_ok = all(finite(v) for v in vectors)
    n = len(GROUPS)
    groups = []
    all_near_gt_far = True
    for i, g in enumerate(GROUPS):
        q, near, far = vectors[i], vectors[n + i], vectors[2 * n + i]
        s_near = cosine(q, near)
        s_far = cosine(q, far)
        ok = s_near > s_far
        all_near_gt_far = all_near_gt_far and ok
        groups.append({"query": g[0], "near": g[1], "far": g[2],
                       "sim_near": round(s_near, 4), "sim_far": round(s_far, 4), "pass": ok})
    # norms should be ~1.0 (normalized)
    norms = [round(math.sqrt(sum(x * x for x in v)), 4) for v in vectors[:5]]
    return {"elapsed_s": round(elapsed, 4), "n_texts": len(texts), "dim_ok": dim_ok,
            "finite_ok": finite_ok, "all_near_gt_far": all_near_gt_far,
            "sample_norms": norms, "groups": groups}


def main() -> int:
    from apps.local_model_worker.r12c_embedding_service import EmbeddingEngine, MODEL_ID

    report = {"model_id": MODEL_ID, "dimension": DIMENSION, "model_dir": str(MODEL_DIR)}
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

    # --- 1st load + inference ---
    print("=== load #1 ===", flush=True)
    engine = EmbeddingEngine(MODEL_DIR)
    t0 = time.perf_counter()
    engine.load()
    load1_s = round(time.perf_counter() - t0, 2)
    report["load1_s"] = load1_s
    report["run1"] = run_once(engine)

    # --- stability: repeated calls on same loaded model ---
    print("=== stability (5 rounds) ===", flush=True)
    stability = []
    for i in range(5):
        r = run_once(engine)
        stability.append({"round": i + 1, "elapsed_s": r["elapsed_s"],
                          "all_near_gt_far": r["all_near_gt_far"], "dim_ok": r["dim_ok"],
                          "finite_ok": r["finite_ok"]})
    report["stability"] = stability

    # --- unload + reload ---
    print("=== unload (release references) ===", flush=True)
    import torch
    del engine
    import gc
    gc.collect()
    torch.cuda.empty_cache()
    reserved_after_unload = torch.cuda.memory_reserved()
    report["cuda_reserved_after_unload_bytes"] = reserved_after_unload

    print("=== reload #2 ===", flush=True)
    engine2 = EmbeddingEngine(MODEL_DIR)
    t0 = time.perf_counter()
    engine2.load()
    load2_s = round(time.perf_counter() - t0, 2)
    report["load2_s"] = load2_s
    report["run2"] = run_once(engine2)

    # --- summary verdict ---
    ok = (report["run1"]["dim_ok"] and report["run1"]["finite_ok"]
          and report["run1"]["all_near_gt_far"]
          and report["run2"]["all_near_gt_far"]
          and all(s["all_near_gt_far"] for s in stability))
    report["verdict"] = "PASS" if ok else "FAIL"
    report["n_groups"] = len(GROUPS)

    out = Path(__file__).resolve().parent.parent / "R13-06-WINDOWS-02" / "EMBEDDING_REALRUN_RESULT.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "run1" and k != "run2"}, ensure_ascii=False, indent=2), flush=True)
    print("RESULT_WRITTEN:", out, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
