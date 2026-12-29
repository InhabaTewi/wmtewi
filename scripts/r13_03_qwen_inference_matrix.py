"""R13-03 real Qwen inference matrix against a running llama-server (OpenAI API).

Runs 7 real-inference tests and records load/VRAM/latency/throughput metrics.
Target: http://127.0.0.1:25113 (test instance) unless LLAMA_BASE overrides.
"""
import json
import os
import subprocess
import time

import httpx

BASE = os.environ.get("LLAMA_BASE", "http://127.0.0.1:25113")
MODEL_PATH = r"D:\AIGC\models\Qwen3.5-9B\gguf\c202236235762e1c871ad0ccb60c8ee5ba337b9a\Qwen3.5-9B-F16.gguf"


def gpu_mem_mb() -> int:
    """Total GPU memory used (MiB). Per-process is N/A under WDDM, so use total."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        v = out.strip().splitlines()[0].strip()
        return int(v) if v.isdigit() else -1
    except Exception:
        return -1


def _post(payload, stream=False, timeout=180):
    if not stream:
        r = httpx.post(BASE + "/v1/chat/completions", json=payload, timeout=timeout)
        return r
    return httpx.stream("POST", BASE + "/v1/chat/completions", json=payload, timeout=timeout)


def chat(messages, max_tokens=256, temperature=0.0, extra=None):
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": False,
               "chat_template_kwargs": {"enable_thinking": False}}
    if extra:
        payload.update(extra)
    t0 = time.time()
    r = _post(payload)
    dt = time.time() - t0
    body = r.json()
    content = body["choices"][0]["message"]["content"]
    usage = body.get("usage", {})
    ct = usage.get("completion_tokens") or 0
    return {
        "type": "full", "content": content, "total_s": round(dt, 3),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": ct,
        "tok_s": round(ct / dt, 2) if dt > 0 else None,
    }


def chat_stream(messages, max_tokens=256, temperature=0.0):
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": temperature, "stream": True,
               "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.time()
    chunks, first = [], None
    with _post(payload, stream=True) as r:
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except Exception:
                continue
            if first is None:
                first = time.time() - t0
            d = obj.get("choices", [{}])[0].get("delta", {})
            c = d.get("content")
            if c:
                chunks.append(c)
    end = time.time() - t0
    text = "".join(chunks)
    ttft = round(first, 3) if first is not None else None
    gen_s = (end - first) if first is not None else 0.0
    return {
        "type": "stream", "content": text, "total_s": round(end, 3),
        "ttft_s": ttft, "gen_s": round(gen_s, 3),
        "n_chars": len(text),
        "char_s": round(len(text) / gen_s, 2) if gen_s > 0 else None,
    }


def cancel_midstream(messages, max_tokens=1024, after=15):
    payload = {"messages": messages, "max_tokens": max_tokens,
               "temperature": 0.0, "stream": True,
               "chat_template_kwargs": {"enable_thinking": False}}
    t0 = time.time()
    n = 0
    with _post(payload, stream=True) as r:
        for line in r.iter_lines():
            if line.startswith("data:") and "[DONE]" not in line:
                n += 1
                if n >= after:
                    break
    return {"cancelled_after_chunks": n, "elapsed_s": round(time.time() - t0, 3)}


def slots_state():
    try:
        r = httpx.get(BASE + "/slots", timeout=10)
        return [s.get("state") for s in r.json()]
    except Exception as e:
        return f"ERR:{e}"


def main():
    results = {}
    # --- baseline / health ---
    try:
        h = httpx.get(BASE + "/health", timeout=10)
        results["health"] = {"status": h.status_code, "body": h.json()}
    except Exception as e:
        results["health"] = f"ERR:{e}"
    try:
        p = httpx.get(BASE + "/props", timeout=10)
        props = p.json()
        results["props"] = {
            "default_generation_settings": props.get("default_generation_settings"),
            "model_path": props.get("model_path"),
        }
    except Exception as e:
        results["props"] = f"ERR:{e}"
    results["vram_after_load_mb"] = gpu_mem_mb()

    tests = [
        ("t1_chinese_qa", {
            "messages": [{"role": "user", "content": "请用一句话解释什么是机器学习。"}],
            "max_tokens": 128,
        }),
        ("t2_multi_turn", {
            "messages": [
                {"role": "user", "content": "你好，我叫小明。"},
                {"role": "assistant", "content": "你好小明！很高兴认识你。"},
                {"role": "user", "content": "请问我叫什么名字？"},
            ],
            "max_tokens": 64,
        }),
        ("t3_long_generation", {
            "messages": [{"role": "user", "content": "请写一篇关于人工智能发展历程的中文短文，200字以上。"}],
            "max_tokens": 512,
        }),
        ("t4_roleplay", {
            "messages": [
                {"role": "system", "content": "你是一个名叫因幡未梦的温柔可爱的动漫角色，说话会用「呀」「呢」等语气词。"},
                {"role": "user", "content": "请介绍一下你自己。"},
            ],
            "max_tokens": 256,
        }),
        ("t5_streaming", {
            "stream": True,
            "messages": [{"role": "user", "content": "请用中文分点列举3个学习编程的好处。"}],
            "max_tokens": 256,
        }),
    ]
    for name, cfg in tests:
        try:
            if cfg.get("stream"):
                results[name] = chat_stream(cfg["messages"], cfg["max_tokens"])
            else:
                results[name] = chat(cfg["messages"], cfg["max_tokens"])
        except Exception as e:
            results[name] = f"ERR:{type(e).__name__}:{e}"

    # t6 mid-cancel + recovery
    try:
        results["t6_mid_cancel"] = cancel_midstream(
            [{"role": "user", "content": "请从1数到1000，每个数字占一行。"}], after=15)
        time.sleep(0.5)
        results["t6_post_cancel_health"] = (lambda: httpx.get(BASE + "/health", timeout=10).status_code)()
        results["t6_post_cancel_slots"] = slots_state()
    except Exception as e:
        results["t6_mid_cancel"] = f"ERR:{type(e).__name__}:{e}"

    # t7 consecutive + resource release
    try:
        seq = []
        for i in range(3):
            r = chat([{"role": "user", "content": f"请回复这一句：第{i + 1}次请求。"}], max_tokens=64)
            seq.append({"n": i + 1, "completion_tokens": r.get("completion_tokens"),
                        "tok_s": r.get("tok_s"), "vram_mb": gpu_mem_mb()})
        results["t7_consecutive"] = seq
        results["t7_final_slots"] = slots_state()
        results["t7_final_vram_mb"] = gpu_mem_mb()
    except Exception as e:
        results["t7_consecutive"] = f"ERR:{type(e).__name__}:{e}"

    results["vram_peak_mb"] = max(
        [r["vram_mb"] for r in results.get("t7_consecutive", []) if isinstance(r, dict)] or [results.get("vram_after_load_mb", -1)]
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
