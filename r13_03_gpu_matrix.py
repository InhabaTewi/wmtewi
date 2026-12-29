"""R13-03 section 五/六: GPU scheduling matrix A-K (real, non-elevated).

Runs the full LLM + TTS scheduling matrix against the real RTX 5090 using the
local model pool. Each item records model name, precision, context config,
actual/peak VRAM, GPU utilisation, load time, first-token latency, token rate,
TTS first-segment latency, TTS real-time factor, total latency, resource
release, OOM and abnormal-exit signals.

Usage:
  python r13_03_gpu_matrix.py [--skip-k] [--soak-seconds N]

K (continuous stability) is controlled by R13_SOAK_SECONDS (default 1800).
"""
import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import httpx

from apps.local_model_worker.gpu_manager import gpu_status  # noqa: E402
from apps.local_model_worker.gpu_pool import ModelSpec  # noqa: E402
from scripts.gpu_pool import catalog, create_pool  # noqa: E402

ROOT = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-GPU"
INSTANCES = {"qwen-test", "tts-test"}

LLM_SHORT = "Reply with only the sum of 19 and 23."
LLM_LONG = ("请用中文写一段关于人工智能发展历程的说明，分三个要点，"
            "每个要点不少于两句话，总字数在400字左右。")
TTS_TEXT = "你好，今天是本地推理矩阵测试，一切正常。"


def gpu() -> dict:
    return gpu_status()["devices"][0]


def snap(d: dict) -> dict:
    return {k: d[k] for k in ("total_mib", "used_mib", "free_mib")}


def gpu_util_pct() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip().splitlines()[0].strip()
        return int(out) if out.isdigit() else None
    except Exception:
        return None


def wav_meta(data: bytes) -> dict:
    with wave.open(io.BytesIO(data)) as audio:
        frames = audio.getnframes()
        rate = audio.getframerate()
        return {"sample_rate": rate, "channels": audio.getnchannels(),
                "frames": frames, "duration_s": round(frames / rate, 3),
                "sha256": hashlib.sha256(data).hexdigest()}


def stream_llm(provider, messages: list[dict], max_tokens: int = 256) -> dict:
    """Stream one completion to measure TTFT, throughput and finish reason."""
    cfg = provider.service.config
    key = cfg.api_key_file.read_text(encoding="utf-8").strip()
    base = f"http://127.0.0.1:{cfg.port}"
    payload = {"model": cfg.alias, "messages": messages, "max_tokens": max_tokens,
               "temperature": 0, "stream": True,
               "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.monotonic()
    first = None
    chunks: list[str] = []
    finish = None
    with httpx.stream("POST", base + "/v1/chat/completions", json=payload,
                      headers={"Authorization": "Bearer " + key}, timeout=300) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except ValueError:
                continue
            choice = obj.get("choices", [{}])[0]
            if choice.get("finish_reason"):
                finish = choice["finish_reason"]
            if first is None:
                first = time.monotonic() - t0
            c = choice.get("delta", {}).get("content")
            if c:
                chunks.append(c)
    end = time.monotonic() - t0
    text = "".join(chunks)
    gen_s = (end - first) if first is not None else 0.0
    return {"ttft_s": round(first, 3) if first is not None else None,
            "total_s": round(end, 3), "gen_s": round(gen_s, 3),
            "chars": len(text), "finish_reason": finish,
            "tok_s_approx": round(len(text) / gen_s, 2) if gen_s > 0 else None}


def llm_detail(provider, messages, max_tokens=256) -> dict:
    """Non-streaming detail + streaming TTFT for a single prompt."""
    t0 = time.monotonic()
    result = provider.chat_detailed(messages, max_tokens)
    total_s = time.monotonic() - t0
    stream = stream_llm(provider, messages, max_tokens)
    tok_s = (result.completion_tokens / total_s) if (result.completion_tokens
                                                     and total_s > 0) else None
    return {"content_preview": result.content[:80],
            "finish_reason": result.finish_reason,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
            "total_s": round(total_s, 3),
            "tok_s": round(tok_s, 2) if tok_s else None,
            "ttft_s": stream["ttft_s"],
            "stream_finish": stream["finish_reason"]}


def record(name: str, pool, *, peak: dict, events: list, extra: dict | None = None) -> dict:
    dev = gpu()
    if dev["used_mib"] > peak["used_mib"]:
        peak.update(snap(dev))
        peak["peak_at"] = name
    entry = {
        "step": name,
        "gpu": snap(dev),
        "gpu_util_pct": gpu_util_pct(),
        "free_mib": dev["free_mib"],
    }
    if extra:
        entry.update(extra)
    events.append(entry)
    print(f"[{name}] free={dev['free_mib']}MiB used={dev['used_mib']}MiB util={entry['gpu_util_pct']}%",
          flush=True)
    return entry


def release_all(pool) -> list[str]:
    released = []
    for name in pool.slots:
        st = pool.status(name)["models"][0]
        if st["state"] == "READY":
            pool.release(name)
            released.append(name)
    return released


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-k", action="store_true")
    parser.add_argument("--soak-seconds", type=int,
                        default=int(os.environ.get("R13_SOAK_SECONDS", "1800")))
    args = parser.parse_args()

    specs = [s for s in catalog() if s.model_instance_id in INSTANCES]
    pool, directory = create_pool(ROOT, specs)
    base = gpu()
    peak = {**snap(base), "peak_at": "baseline"}
    events: list[dict] = []
    out = {
        "baseline": snap(base),
        "reserve_mib": pool.reserve,
        "soak_seconds": args.soak_seconds,
        "events": events,
        "items": {},
    }

    def llm(msgs, mt=256):
        with pool.lease("qwen-test", timeout=300) as provider:
            return llm_detail(provider, msgs, mt)

    def tts(text):
        with pool.lease("tts-test", timeout=300) as provider:
            t0 = time.monotonic()
            data = provider.infer(text)
            syn_s = time.monotonic() - t0
            meta = wav_meta(data)
            meta["synthesis_s"] = round(syn_s, 3)
            meta["rtf"] = round(meta["duration_s"] / syn_s, 3) if syn_s > 0 else None
            return meta

    try:
        # A. LLM alone
        t0 = time.monotonic()
        with pool.lease("qwen-test", timeout=300) as provider:
            load_s = round(time.monotonic() - t0, 3)
            a = llm_detail(provider, [{"role": "user", "content": LLM_SHORT}], 128)
            a["load_s"] = load_s
            a["precision"] = "F16 (GGUF)"
            a["ctx_size"] = provider.service.config.ctx_size
        out["items"]["A_llm_alone"] = a
        record("A_llm_alone", pool, peak=peak, events=events, extra=a)

        # B. TTS alone (release qwen first)
        release_all(pool)
        t0 = time.monotonic()
        with pool.lease("tts-test", timeout=300) as provider:
            load_s = round(time.monotonic() - t0, 3)
            b = tts(TTS_TEXT)
            b["load_s"] = load_s
            b["precision"] = "bfloat16"
        out["items"]["B_tts_alone"] = b
        record("B_tts_alone", pool, peak=peak, events=events, extra=b)

        # C. LLM + TTS co-resident
        t0 = time.monotonic()
        with pool.lease("qwen-test", timeout=300) as provider:
            q_load = round(time.monotonic() - t0, 3)
        t0 = time.monotonic()
        with pool.lease("tts-test", timeout=300):
            t_load = round(time.monotonic() - t0, 3)
        qs = pool.slots["qwen-test"].state
        ts = pool.slots["tts-test"].state
        c = {"qwen_state": qs, "tts_state": ts, "coresident": qs == ts == "READY",
             "qwen_load_s": q_load, "tts_load_s": t_load,
             "qwen_evicted_by_tts": pool.slots["qwen-test"].release_evidence}
        out["items"]["C_coresident"] = c
        record("C_coresident", pool, peak=peak, events=events, extra=c)

        # D. LLM gen then TTS sequential
        d_llm = llm([{"role": "user", "content": LLM_LONG}], 512)
        d_tts = tts("生成完成，现在开始语音合成。")
        d = {"llm": d_llm, "tts": d_tts,
             "total_s": round(d_llm["total_s"] + d_tts["synthesis_s"], 3)}
        out["items"]["D_llm_then_tts"] = d
        record("D_llm_then_tts", pool, peak=peak, events=events, extra=d)

        # E. LLM gen + TTS concurrent (LLM holds the lease while TTS contends)
        release_all(pool)
        import threading
        e_result: dict = {}
        e_started = threading.Event()

        def e_llm():
            e_started.wait()
            e_result["llm"] = llm([{"role": "user", "content": LLM_LONG}], 512)

        def e_tts():
            e_started.wait()
            t0 = time.monotonic()
            try:
                with pool.lease("tts-test", timeout=45) as provider:
                    data = provider.infer("并发语音合成测试。")
                    m = wav_meta(data)
                    m["synthesis_s"] = round(time.monotonic() - t0, 3)
                    e_result["tts"] = m
            except Exception as exc:  # noqa: BLE001 - observe contention outcome
                e_result["tts"] = {"error": f"{type(exc).__name__}:{exc}",
                                   "waited_s": round(time.monotonic() - t0, 3)}

        t0 = time.monotonic()
        ta = threading.Thread(target=e_llm)
        tb = threading.Thread(target=e_tts)
        ta.start(); tb.start()
        e_started.set()
        ta.join(); tb.join()
        e = {"concurrent_total_s": round(time.monotonic() - t0, 3),
             "qwen_state": pool.slots["qwen-test"].state,
             "tts_state": pool.slots["tts-test"].state, **e_result}
        out["items"]["E_llm_tts_concurrent"] = e
        record("E_llm_tts_concurrent", pool, peak=peak, events=events, extra=e)

        # F. Long text gen + multi-segment speech
        segs = ["第一段：欢迎使用本地推理。", "第二段：这是多段语音合成。",
                "第三段：测试到此结束。"]
        f_llm = llm([{"role": "user", "content": LLM_LONG}], 768)
        f_tts = []
        for s in segs:
            m = tts(s)
            f_tts.append({"text": s, **m})
        f = {"llm": f_llm, "tts_segments": f_tts,
             "total_s": round(f_llm["total_s"] + sum(x["synthesis_s"] for x in f_tts), 3)}
        out["items"]["F_long_multiseg"] = f
        record("F_long_multiseg", pool, peak=peak, events=events, extra=f)

        # G. Multi-turn dialogue
        g_msgs = [
            {"role": "user", "content": "你好，我叫小明。"},
            {"role": "assistant", "content": "你好小明！"},
            {"role": "user", "content": "我叫什么名字？"},
        ]
        g_llm = llm(g_msgs, 128)
        g_tts = tts("多轮对话测试。")
        g = {"llm": g_llm, "tts": g_tts}
        out["items"]["G_multiturn"] = g
        record("G_multiturn", pool, peak=peak, events=events, extra=g)

        # H. Idle unload + reload
        release_all(pool)
        h_unloaded = {n: pool.slots[n].state for n in pool.slots}
        t0 = time.monotonic()
        with pool.lease("qwen-test", timeout=300):
            h_reload_s = round(time.monotonic() - t0, 3)
        h = {"states_after_unload": h_unloaded, "qwen_reload_s": h_reload_s}
        out["items"]["H_idle_unload_reload"] = h
        record("H_idle_unload_reload", pool, peak=peak, events=events, extra=h)

        # I. Model switch + resource reclaim (tts -> qwen eviction)
        release_all(pool)
        with pool.lease("tts-test", timeout=300):
            i_tts_state = pool.slots["tts-test"].state
        with pool.lease("qwen-test", timeout=300):
            i_qwen_state = pool.slots["qwen-test"].state
        i = {"tts_state_before_qwen": i_tts_state,
             "tts_state_after_qwen": pool.slots["tts-test"].state,
             "qwen_state": i_qwen_state,
             "tts_eviction_evidence": pool.slots["tts-test"].release_evidence}
        out["items"]["I_switch_reclaim"] = i
        record("I_switch_reclaim", pool, peak=peak, events=events, extra=i)

        # J. Controlled budget rejection (no destructive OOM)
        release_all(pool)

        class _DummyProvider:
            pid = None

            def start(self):
                raise RuntimeError("SHOULD_NOT_START")

            def infer(self, text):
                return "unused"

            def drain(self):
                pass

            def release(self):
                pass

        oversized = ModelSpec(
            model_id="fake/oversized", model_type="llm",
            model_instance_id="oversized-test", provider="llama.cpp",
            weights=Path(r"D:\AIGC\models\Qwen3.5-9B\gguf\c202236235762e1c871ad0ccb60c8ee5ba337b9a\Qwen3.5-9B-F16.gguf"),
            launch={}, port=25999, budget_mib=40000, priority=0)
        pool.register(oversized, _DummyProvider())
        j = {"budget_mib": 40000, "total_mib": gpu()["total_mib"],
             "reserve_mib": pool.reserve}
        try:
            with pool.lease("oversized-test", timeout=30):
                j["result"] = "UNEXPECTED_ADMIT"
        except Exception as exc:  # noqa: BLE001
            j["result"] = f"REJECTED:{type(exc).__name__}:{exc}"
        j["oom"] = gpu()["free_mib"] < 0
        j["free_mib"] = gpu()["free_mib"]
        out["items"]["J_budget_rejection"] = j
        record("J_budget_rejection", pool, peak=peak, events=events, extra=j)

        # K. Continuous stability soak (30 min by default)
        if args.skip_k:
            out["items"]["K_soak"] = {"skipped": True}
        else:
            k = {"seconds": args.soak_seconds, "iterations": []}
            deadline = time.monotonic() + args.soak_seconds
            n = 0
            oom = False
            abnormal = False
            while time.monotonic() < deadline:
                n += 1
                try:
                    r = llm([{"role": "user", "content": LLM_SHORT}], 64)
                    k["iterations"].append({"n": n, "ok": True,
                                            "t": round(time.monotonic(), 1),
                                            "tok_s": r["tok_s"],
                                            "free_mib": gpu()["free_mib"]})
                except Exception as exc:  # noqa: BLE001
                    abnormal = True
                    k["iterations"].append({"n": n, "ok": False,
                                            "error": f"{type(exc).__name__}:{exc}"})
                    break
                time.sleep(5)
            k["oom"] = oom
            k["abnormal_exit"] = abnormal
            k["final_states"] = {n: pool.slots[n].state for n in pool.slots}
            out["items"]["K_soak"] = k
            record("K_soak", pool, peak=peak, events=events, extra=k)
    finally:
        released = release_all(pool)
        out["released_at_end"] = released
        final = gpu()
        out["final_gpu"] = snap(final)
        out["final_delta_mib"] = final["used_mib"] - base["used_mib"]
        out["peak_vram"] = peak
        out["pool_run_id"] = directory.name
        out["oom_any"] = any(
            e.get("gpu", {}).get("free_mib", 1) < 0 for e in events)

    result_path = Path(__file__).with_suffix(".result.json")
    result_path.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str),
                           encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
