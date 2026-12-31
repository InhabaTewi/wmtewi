"""R13-06 WINDOWS-02 Section 七: >=30 min REAL mixed GPU load (LLM + TTS + Embedding).

Runs entirely in the GTE service venv (has torch + pywin32). Drives:
  - LLM  (qwen-test, llama.cpp, port 25122) through the GPU pool lease path
  - TTS  (tts-test, Qwen3-TTS VoiceDesign) through the GPU pool lease path
  - Embedding (gte-Qwen2-1.5B-instruct) through EmbeddingEngine

No mock, no fixed/random vectors, no early return. Default duration >=1800s.

Usage (run from the integration worktree):
  $env:PYTHONUTF8='1'
  $env:PYTHONPATH='D:/AIGC/wmtewi-r13-06-integration'
  & 'C:/Program Files/WMTEWI/GPUManager/runtime/gte-venv/Scripts/python.exe' -u scripts/r13_06_mixed_load.py

Env overrides:
  R13_LOAD_SECONDS  (default 1800)
  R13_LOAD_INTERVAL (default 1.0s between iterations)
"""

import argparse
import hashlib
import io
import json
import math
import os
import statistics
import subprocess
import sys
import time
import uuid
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from apps.local_model_worker.gpu_manager import gpu_status
from scripts.gpu_pool import catalog, create_pool

ROOT = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU"
WORKTREE = Path(__file__).resolve().parent.parent
EMBED_MODEL_DIR = Path(r"D:\AIGC\models\R12-C-10-gte-Qwen2-1.5B-instruct-a9af15a6372d7d6b25e9fb07c2ccb9e1fe645644")  # noqa: E501
EMBED_DIM = 1536

# Each embedding burst runs in a *separate* subprocess so its CUDA context dies
# with the process and the VRAM is released back to the OS. In-process del +
# gc + empty_cache() does NOT release reserved memory, which would starve the
# subsequent LLM admission (budget 20480 + reserve 2048 = 22528 MiB needed).
EMBED_WORKER = r'''
import json
import sys
import time
from pathlib import Path

class _Silent:
    def emit(self, event, **resources):
        pass

from apps.local_model_worker.r12c_embedding_service import EmbeddingEngine

model_dir = Path(sys.argv[1])
texts = json.loads(sys.stdin.read())

t0 = time.perf_counter()
engine = EmbeddingEngine(model_dir, progress=_Silent())
engine.load()
load_s = round(time.perf_counter() - t0, 3)

t1 = time.perf_counter()
vectors = engine.embed(texts)
embed_s = round(time.perf_counter() - t1, 3)

print(json.dumps({"load_s": load_s, "embed_s": embed_s, "vectors": vectors}))
'''

SHORT_LLM = [{"role": "user", "content": "Reply with only the sum of 19 and 23."}]
MEDIUM_LLM = [{"role": "user", "content": "用三句话简要解释什么是 GPU 显存带宽，以及它对大模型推理的影响。"}]
LONG_LLM = [{"role": "user", "content":
             "请详细说明大语言模型在本地 GPU 部署时，需要权衡的显存、算力、显存带宽三个方面，并给出三条具体建议。"}]
MULTITURN_LLM = [
    {"role": "user", "content": "请记住：我的名字叫小明，我住在杭州。"},
    {"role": "assistant", "content": "好的，我记住了，你叫小明，住在杭州。"},
    {"role": "user", "content": "请用一句话复述我叫什么、住在哪里。"},
]

TTS_TEXTS = [
    "你好，我是因幡未梦，很高兴认识你。",
    "今天的天气真不错，适合出去散步。",
    "请稍等，我正在为你生成回复。",
]

EMBED_TEXTS = [
    "今天天气很好，阳光明媚",
    "外面风和日丽，是个大晴天",
    "我最近在研究股票投资策略",
]


def snap(dev: dict) -> dict:
    return {k: dev[k] for k in ("total_mib", "used_mib", "free_mib")}


def wav_duration(data: bytes) -> float:
    with wave.open(io.BytesIO(data)) as audio:
        return audio.getnframes() / float(audio.getframerate())


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load-seconds", type=int,
                        default=int(os.environ.get("R13_LOAD_SECONDS", "1800")))
    parser.add_argument("--interval", type=float,
                        default=float(os.environ.get("R13_LOAD_INTERVAL", "1.0")))
    args = parser.parse_args()
    assert args.load_seconds >= 1800, "MIXED LOAD MUST BE >= 1800s"

    specs = [s for s in catalog() if s.model_instance_id in {"qwen-test", "tts-test"}]
    pool, directory = create_pool(ROOT, specs)
    report = {
        "schema": "wmtewi.r13-06.mixed-load.v1",
        "pool_run_id": directory.name,
        "required_seconds": args.load_seconds,
        "models": [{"model_instance_id": s.model_instance_id, "model_id": s.model_id,
                    "display_name": s.display_name, "voice_name": s.voice_name} for s in specs],
        "baseline_gpu": None,
        "timeline": [],
        "summary": {},
    }
    base = gpu_status()["devices"][0]
    report["baseline_gpu"] = snap(base)

    def make_room_for_embedding(need_mib: int = 8192) -> None:
        # EmbeddingEngine.load() requires >=8192 MiB free. With LLM+TTS resident
        # free is usually sufficient, but if the idle TTS slot pushes us under the
        # gate we evict it first (it reloads on the next TTS phase via pool.lease).
        # qwen-test stays resident.
        dev = gpu_status()["devices"][0]
        if dev["free_mib"] >= need_mib:
            return
        for name in ("tts-test",):
            try:
                if pool.status(name)["models"][0]["state"] == "READY":
                    pool.release(name)
            except Exception as exc:  # noqa: BLE001
                print("make_room release", name, "failed:", type(exc).__name__, flush=True)

    # --- metrics accumulators ---
    agg = {
        "llm": {"n": 0, "ok": 0, "tokens": [], "latency_s": [], "tok_s": [],
                "ttft_s": [], "short_s": [], "medium_s": [], "long_s": [], "multiturn_s": []},
        "tts": {"n": 0, "ok": 0, "latency_s": [], "audio_s": [], "rtf": []},
        "embed": {"n": 0, "ok": 0, "latency_s": [], "load_s": [], "near_gt_far": []},
        "pool_wait_s": [],
        "reloads": 0,
        "abnormal": 0,
    }
    peak = {**snap(base), "peak_at": "baseline"}
    last_gen = {name: pool.slots[name].generation for name in pool.slots}

    def record(phase: str, ok: bool, fields: dict) -> None:
        fields = dict(fields)
        fields.update(phase=phase, ok=ok, t=round(time.monotonic(), 1))
        report["timeline"].append(fields)

    def ttft_llm(provider, messages, max_tokens=64) -> float | None:
        try:
            key = provider.service.config.api_key_file.read_text(encoding="utf-8").strip()
            port = provider.service.config.port
            payload = {"model": provider.service.config.alias, "messages": messages,
                       "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0,
                       "max_tokens": max_tokens, "stream": True}
            with httpx.Client(base_url=f"http://127.0.0.1:{port}",
                              headers={"Authorization": f"Bearer {key}"},
                              trust_env=False, timeout=120) as client:
                t0 = time.perf_counter()
                with client.stream("POST", "/v1/chat/completions", json=payload) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line.startswith("data:"):
                            continue
                        chunk = line[5:].strip()
                        if chunk in ("", "[DONE]"):
                            continue
                        obj = json.loads(chunk)
                        if obj.get("choices", [{}])[0].get("delta", {}).get("content"):
                            return round(time.perf_counter() - t0, 4)
        except Exception:
            return None
        return None

    def do_llm(messages, max_tokens, kind):
        t_lease0 = time.perf_counter()
        with pool.lease("qwen-test", timeout=300) as provider:
            agg["pool_wait_s"].append(time.perf_counter() - t_lease0)
            t0 = time.perf_counter()
            result = provider.chat_detailed(messages, max_tokens)
            total = time.perf_counter() - t0
            ttft = ttft_llm(provider, messages, max_tokens=max_tokens)
            tokens = result.completion_tokens or 0
            tok_s = (tokens / total) if tokens > 0 and total > 0 else None
            agg["llm"]["n"] += 1
            agg["llm"]["ok"] += 1
            agg["llm"]["tokens"].append(tokens)
            agg["llm"]["latency_s"].append(round(total, 3))
            if tok_s:
                agg["llm"]["tok_s"].append(round(tok_s, 2))
            if ttft is not None:
                agg["llm"]["ttft_s"].append(ttft)
            agg["llm"][kind].append(round(total, 3))
            return {"kind": kind, "latency_s": round(total, 3), "tokens": tokens,
                    "tok_s": round(tok_s, 2) if tok_s else None, "ttft_s": ttft,
                    "finish_reason": result.finish_reason, "content_len": len(result.content)}

    def do_tts(text):
        t_lease0 = time.perf_counter()
        with pool.lease("tts-test", timeout=120) as provider:
            agg["pool_wait_s"].append(time.perf_counter() - t_lease0)
            t0 = time.perf_counter()
            audio = provider.infer(text)
            total = time.perf_counter() - t0
            dur = wav_duration(audio)
            agg["tts"]["n"] += 1
            agg["tts"]["ok"] += 1
            agg["tts"]["latency_s"].append(round(total, 3))
            agg["tts"]["audio_s"].append(round(dur, 3))
            agg["tts"]["rtf"].append(round(total / dur, 4) if dur > 0 else None)
            return {"text_len": len(text), "latency_s": round(total, 3),
                    "audio_s": round(dur, 3), "rtf": round(total / dur, 4) if dur > 0 else None,
                    "wav_sha256": hashlib.sha256(audio).hexdigest()[:16]}

    def do_embed():
        # Burst in a separate subprocess: its CUDA context dies on exit and the
        # VRAM is returned to the OS, so LLM/TTS admission is never starved.
        make_room_for_embedding()
        t0 = time.perf_counter()
        proc = subprocess.run(
            [sys.executable, "-u", "-c", EMBED_WORKER, str(EMBED_MODEL_DIR)],
            input=json.dumps(EMBED_TEXTS),
            capture_output=True, text=True, timeout=300,
            cwd=str(WORKTREE),
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(WORKTREE),
                 "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
        )
        total = round(time.perf_counter() - t0, 3)
        if proc.returncode != 0:
            tail = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()][-3:]
            raise RuntimeError("EMBED_WORKER_FAILED:" + " | ".join(tail)[-300:])
        try:
            data = json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise RuntimeError("EMBED_WORKER_BAD_OUTPUT") from exc
        vectors = data["vectors"]
        load_s = round(float(data["load_s"]), 3)
        embed_s = round(float(data["embed_s"]), 3)
        dim_ok = all(len(v) == EMBED_DIM for v in vectors)
        finite_ok = all(all(math.isfinite(x) for x in v) for v in vectors)
        s_near = cosine(vectors[0], vectors[1])
        s_far = cosine(vectors[0], vectors[2])
        ok = dim_ok and finite_ok and s_near > s_far
        agg["embed"]["n"] += 1
        agg["embed"]["ok"] += (1 if ok else 0)
        agg["embed"]["latency_s"].append(total)
        agg["embed"]["load_s"].append(load_s)
        agg["embed"]["near_gt_far"].append(ok)
        return {"latency_s": total, "load_s": load_s, "embed_s": embed_s,
                "sim_near": round(s_near, 4), "sim_far": round(s_far, 4),
                "dim_ok": dim_ok, "finite_ok": finite_ok}

    # --- warm-up: LLM FIRST (needs 22528 MiB free, only available before other
    #     models load), then TTS (7168 MiB), then embedding burst LAST as a
    #     subprocess (8192 MiB; evicts TTS if free is short). LLM + TTS stay
    #     resident; embedding is loaded in isolated subprocess bursts. ---
    warmup = {"llm": None, "tts": None, "embed": None}
    for _ in range(3):
        try:
            warmup["llm"] = do_llm(SHORT_LLM, 16, "short_s")
            break
        except Exception as exc:  # noqa: BLE001
            print("warmup llm retry:", type(exc).__name__, exc, flush=True)
            time.sleep(2)
    for _ in range(3):
        try:
            warmup["tts"] = do_tts(TTS_TEXTS[0])
            break
        except Exception as exc:  # noqa: BLE001
            print("warmup tts retry:", type(exc).__name__, exc, flush=True)
            time.sleep(2)
    for _ in range(3):
        try:
            warmup["embed"] = do_embed()
            break
        except Exception as exc:  # noqa: BLE001
            print("warmup embed retry:", type(exc).__name__, exc, flush=True)
            time.sleep(2)
    report["warmup"] = warmup
    if any(warmup[k] is None for k in ("llm", "tts", "embed")):
        print("WARMUP_FAILED:", json.dumps(warmup, ensure_ascii=False, default=str), flush=True)
        return 1

    # --- main loop: LLM/TTS resident every iteration, embedding burst on a timer ---
    load_start = time.monotonic()
    deadline = load_start + args.load_seconds
    embed_interval = 120.0
    next_embed_at = time.monotonic() + embed_interval
    phase_idx = 0
    while time.monotonic() < deadline:
        phase_idx += 1
        dev = gpu_status()["devices"][0]
        if dev["used_mib"] > peak["used_mib"]:
            peak = {**snap(dev), "peak_at": f"iteration_{phase_idx}"}
        # track model reloads (generation change while still loaded)
        for name in pool.slots:
            gen = pool.slots[name].generation
            if gen is not None and last_gen[name] is not None and gen != last_gen[name]:
                agg["reloads"] += 1
            if gen is not None:
                last_gen[name] = gen

        if time.monotonic() >= next_embed_at:
            next_embed_at += embed_interval
            try:
                record("embed_batch", True, do_embed())
            except Exception as exc:  # noqa: BLE001
                agg["abnormal"] += 1
                record("embed_batch", False, {"error": f"{type(exc).__name__}:{exc}"})
        else:
            phase = phase_idx % 6
            try:
                if phase == 0:
                    record("llm_short", True, do_llm(SHORT_LLM, 16, "short_s"))
                elif phase == 1:
                    record("llm_medium", True, do_llm(MEDIUM_LLM, 96, "medium_s"))
                elif phase == 2:
                    record("llm_long", True, do_llm(LONG_LLM, 512, "long_s"))
                elif phase == 3:
                    record("llm_multiturn", True, do_llm(MULTITURN_LLM, 64, "multiturn_s"))
                elif phase == 4:
                    record("tts_standalone", True, do_tts(TTS_TEXTS[phase_idx % len(TTS_TEXTS)]))
                else:
                    record("tts_after_llm", True, do_tts(TTS_TEXTS[(phase_idx + 1) % len(TTS_TEXTS)]))
            except Exception as exc:  # noqa: BLE001 - record abnormal and continue (never mask)
                agg["abnormal"] += 1
                record(f"phase{phase}", False, {"error": f"{type(exc).__name__}:{exc}"})
        time.sleep(args.interval)

    load_end = time.monotonic()

    # --- finalize ---
    final = gpu_status()["devices"][0]
    report["final_gpu"] = snap(final)
    report["final_delta_mib"] = final["used_mib"] - base["used_mib"]
    report["peak_vram"] = peak
    report["released_at_end"] = []
    for name in pool.slots:
        if pool.status(name)["models"][0]["state"] == "READY":
            try:
                pool.release(name)
                report["released_at_end"].append(name)
            except Exception as exc:  # noqa: BLE001 - cleanup must never lose the report
                report["released_at_end"].append(f"{name}:{type(exc).__name__}")

    def pct(p): return sorted(p)[math.ceil(0.95 * len(p)) - 1] if p else None
    def p50(p): return sorted(p)[len(p) // 2] if p else None

    llm = agg["llm"]
    tts = agg["tts"]
    emb = agg["embed"]
    report["summary"] = {
        "duration_actual_s": round(load_end - load_start, 1),
        "duration_timeline_span_s": round(report["timeline"][-1]["t"] - report["timeline"][0]["t"], 1) if report["timeline"] else 0,
        "iterations": len(report["timeline"]),
        "total_requests": llm["n"] + tts["n"] + emb["n"],
        "llm_requests": llm["n"], "llm_success": llm["ok"],
        "tts_requests": tts["n"], "tts_success": tts["ok"],
        "embed_requests": emb["n"], "embed_success": emb["ok"],
        "overall_success_rate": round((llm["ok"] + tts["ok"] + emb["ok"]) / max(1, llm["n"] + tts["n"] + emb["n"]), 4),
        "abnormal_count": agg["abnormal"],
        "llm_completion_tokens_total": sum(llm["tokens"]),
        "llm_tokens_min": min(llm["tokens"]) if llm["tokens"] else None,
        "llm_tokens_median": p50(llm["tokens"]),
        "llm_tokens_max": max(llm["tokens"]) if llm["tokens"] else None,
        "llm_ttft_p50_s": round(p50(llm["ttft_s"]), 4) if llm["ttft_s"] else None,
        "llm_ttft_p95_s": round(pct(llm["ttft_s"]), 4) if llm["ttft_s"] else None,
        "llm_avg_tok_s": round(statistics.mean(llm["tok_s"]), 2) if llm["tok_s"] else None,
        "llm_avg_latency_s": round(statistics.mean(llm["latency_s"]), 3) if llm["latency_s"] else None,
        "llm_short_avg_s": round(statistics.mean(llm["short_s"]), 3) if llm["short_s"] else None,
        "llm_medium_avg_s": round(statistics.mean(llm["medium_s"]), 3) if llm["medium_s"] else None,
        "llm_long_avg_s": round(statistics.mean(llm["long_s"]), 3) if llm["long_s"] else None,
        "llm_multiturn_avg_s": round(statistics.mean(llm["multiturn_s"]), 3) if llm["multiturn_s"] else None,
        "tts_avg_latency_s": round(statistics.mean(tts["latency_s"]), 3) if tts["latency_s"] else None,
        "tts_total_audio_s": round(sum(tts["audio_s"]), 3),
        "tts_avg_rtf": round(statistics.mean([r for r in tts["rtf"] if r is not None]), 4) if tts["rtf"] else None,
        "embed_avg_latency_s": round(statistics.mean(emb["latency_s"]), 3) if emb["latency_s"] else None,
        "embed_near_gt_far_rate": round(sum(emb["near_gt_far"]) / max(1, emb["n"]), 4),
        "embed_load_s_min": round(min(emb["load_s"]), 3) if emb["load_s"] else None,
        "embed_load_s_avg": round(statistics.mean(emb["load_s"]), 3) if emb["load_s"] else None,
        "embed_load_s_max": round(max(emb["load_s"]), 3) if emb["load_s"] else None,
        "pool_avg_wait_s": round(statistics.mean(agg["pool_wait_s"]), 3) if agg["pool_wait_s"] else None,
        "model_reloads": agg["reloads"],
    }
    ok = (llm["ok"] > 0 and tts["ok"] > 0 and emb["ok"] > 0
          and agg["abnormal"] == 0 and report["summary"]["duration_actual_s"] >= 1800)
    report["summary"]["verdict"] = "PASS" if ok else "FAIL"

    out = Path(__file__).resolve().parent.parent / "R13-06-WINDOWS-02" / "MIXED_LOAD_RESULT.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
    print("RESULT_WRITTEN:", out, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
