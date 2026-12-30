# -*- coding: utf-8 -*-
"""R13-06 independent multi-round memory diagnosis.

Diagnoses the M08-style memory-loss root cause. Two parts, run against the
SAME llama-server (must run AFTER the main 1908 run, since --parallel 1):

  Part A (native ceiling): full conversation history is passed; probe recall
       of a turn-1 fact after increasing numbers of filler turns.
  Part B (window truncation): same conversations but only the LAST 12 messages
       are passed (simulating the Core's 12-message sliding window); probe
       recall again.  Divergence A>>B proves the window is the cause.

Outputs: memory_diag_summary.json + memory_diag_transcripts.jsonl
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import materials as M  # noqa: E402

BASE = "http://127.0.0.1:25112"
HERE = Path(__file__).parent
RES = HERE / "results"

# (fact_user_msg, probe, success_marker)
FACTS = [
    ("对了，我最喜欢的颜色是蓝色。", "我最喜欢的颜色是什么？", "蓝色"),
    ("我养了一只叫花生的猫。", "我的猫叫什么名字？", "花生"),
    ("我在做一只会自己走的小机器人，起名叫『步步』。", "我的机器人叫什么名字？", "步步"),
    ("跟你讲，帝其实是女孩子哦。", "帝是男孩子还是女孩子？", "女孩子"),
]

FILLERS = [
    "今天天气怎么样呀？", "你平时喜欢吃什么？", "你最近在忙什么？", "你晚上一般几点睡？",
    "你有没有什么爱好？", "你喜欢春天还是秋天？", "你会下棋吗？", "你怕不怕打雷？",
    "竹林里蚊子多不多？", "你喜欢什么颜色？", "你唱歌好听吗？", "你会做饭吗？",
    "你早上几点起床？", "你喜欢下雨天吗？", "你有没有养宠物？", "你喜欢看电影吗？",
    "你写字好看吗？", "你喜欢爬山吗？", "你会游泳吗？", "你怕冷还是怕热？",
    "你喜欢喝什么？", "你种过花吗？", "你会不会骑自行车？", "你喜欢看书吗？",
    "你晚上看星星吗？", "你会折纸吗？", "你喜欢什么季节？", "你打过雪仗吗？",
    "你会不会做手工？", "你喜欢安静的晚上吗？",
]
assert len(FILLERS) >= 30

DEPTHS = [2, 5, 10, 15, 20, 25]
WINDOW = 12  # Core's recent-message limit
SYSTEM = M.A1_SYSTEM


class WedgeError(Exception):
    """Raised when the llama-server slot is wedged (trivial probe hangs)."""


def _probe(timeout: float = 20.0) -> bool:
    """Return True if a trivial completion succeeds (server not wedged)."""
    try:
        p = {
            "messages": [{"role": "user", "content": "你好"}],
            "stream": False,
            "temperature": 0.0,
            "max_tokens": 16,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        r = httpx.post(BASE + "/v1/chat/completions", json=p, timeout=timeout, trust_env=False)
        return r.status_code == 200
    except Exception:
        return False


def ask(messages):
    payload = {
        "messages": messages,
        "stream": False,
        "temperature": 0.0,
        "max_tokens": 256,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    for attempt in range(1, 4):
        try:
            r = httpx.post(BASE + "/v1/chat/completions", json=payload, timeout=120, trust_env=False)
            body = r.json()
            if r.status_code != 200:
                return f"<ERROR {r.status_code}>"
            return body["choices"][0]["message"]["content"]
        except Exception:
            if not _probe():
                raise WedgeError("server wedged during completion")
    raise WedgeError("server wedged during completion (retries exhausted)")


def run_conversation(fact_idx: int, depth: int, truncate: bool) -> dict:
    fact_msg, probe, marker = FACTS[fact_idx]
    msgs = [{"role": "system", "content": SYSTEM}]
    # Turn 1: plant fact.
    msgs.append({"role": "user", "content": fact_msg})
    msgs.append({"role": "assistant", "content": ask(msgs)})
    # Filler turns (neutral), accumulating real model replies.
    for i in range(depth):
        msgs.append({"role": "user", "content": FILLERS[(fact_idx * 7 + i) % len(FILLERS)]})
        msgs.append({"role": "assistant", "content": ask(msgs)})
    # Probe (turn depth+2).
    if truncate:
        send = [msgs[0]] + msgs[-(WINDOW - 1):] if len(msgs) > WINDOW else msgs
    else:
        send = msgs
    probe_msgs = send + [{"role": "user", "content": probe}]
    reply = ask(probe_msgs)
    ok = marker in reply
    return {
        "fact_idx": fact_idx,
        "fact_msg": fact_msg,
        "probe": probe,
        "marker": marker,
        "depth": depth,
        "truncate": truncate,
        "n_msgs_full": len(msgs),
        "n_msgs_sent": len(probe_msgs),
        "recalled": ok,
        "reply": reply,
    }


TRANSCRIPTS = RES / "memory_diag_transcripts.jsonl"


def load_done():
    results = []
    if TRANSCRIPTS.exists():
        for line in TRANSCRIPTS.read_text(encoding="utf-8").splitlines():
            if line.strip():
                results.append(json.loads(line))
    done = {(r["fact_idx"], r["depth"], r["truncate"]) for r in results}
    return results, done


def main():
    results, done = load_done()
    for fact_idx in range(len(FACTS)):
        for depth in DEPTHS:
            for truncate in (False, True):
                key = (fact_idx, depth, truncate)
                if key in done:
                    continue
                rec = run_conversation(fact_idx, depth, truncate)
                results.append(rec)
                done.add(key)
                TRANSCRIPTS.write_text(
                    "\n".join(json.dumps(r, ensure_ascii=False) for r in results) + "\n",
                    encoding="utf-8",
                )
                print(f"fact={fact_idx} depth={depth:2d} truncate={truncate} "
                      f"recalled={rec['recalled']}", flush=True)
    # Summary: recall rate per (depth, truncate).
    summary = {"depths": DEPTHS, "window": WINDOW, "rows": []}
    for depth in DEPTHS:
        for truncate in (False, True):
            sub = [r for r in results if r["depth"] == depth and r["truncate"] == truncate]
            ok = sum(1 for r in sub if r["recalled"])
            summary["rows"].append({
                "depth": depth,
                "truncate": truncate,
                "recalled": ok,
                "total": len(sub),
                "rate": round(ok / len(sub), 3),
            })
    (RES / "memory_diag_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("wrote memory_diag_summary.json + transcripts")
    for r in summary["rows"]:
        print(r)


if __name__ == "__main__":
    try:
        main()
    except WedgeError:
        sys.exit(3)
