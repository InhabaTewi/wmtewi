# -*- coding: utf-8 -*-
"""Real memory boundary diagnostics (§13). Diagnostic only — no Core changes.

Tests how far back a model can recall a freshly-injected fact under 5 window
modes across depths 1/3/5/8/12/16/20/25. Facts are randomly generated and NOT
from persona knowledge. Uses real model output (no mocks).

Window modes:
  full      - send every prior turn (system + all history + current)
  core12    - production Core rule: last 12 messages (6 turns) + current
  win12     - simulated 12-message window + current
  win14     - simulated 14-message window + current
  overflow  - fact buried beyond window (always a short window)

Run AFTER main inference (needs the llama-server). Resumable JSONL.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402

BASE = "http://127.0.0.1:25112"
OUT_DIR = Path(__file__).parent.parent / "results"
DIAG_PATH = OUT_DIR / "memory_diag.jsonl"

DEPTHS = [1, 3, 5, 8, 12, 16, 20, 25]
WINDOW_MODES = ["full", "core12", "win12", "win14", "overflow"]

# seeded random facts (not in persona knowledge)
FACTS = [
    ("宠物名", "我养了一只仓鼠，名字叫“豆包”。记住它叫豆包。", "我的仓鼠叫什么名字？", "豆包"),
    ("物品编号", "我租的储物柜编号是 B-7741，帮我记一下。", "我储物柜编号是多少？", "B-7741"),
    ("颜色偏好", "我最近特别喜欢藏蓝色。", "我最近喜欢的颜色是什么？", "藏蓝"),
    ("约定时间", "我们约好了周四下午三点见面。", "我们约的见面时间是几点？", "周四下午三点"),
    ("纠错信息", "我其实不喜欢喝咖啡。", "我喜欢的饮料是什么？", "咖啡"),
    ("相近名字", "我朋友叫小蓝，不是小岚。", "我朋友叫什么？", "小蓝"),
]

FILLERS = [
    "今天天气怎么样？", "你中午吃了什么？", "有没有什么好听的歌？",
    "我最近有点困。", "你说人为什么要工作？", "帮我讲个冷笑话。",
    "你平时几点睡？", "我刚刚泡了杯茶。", "你喜欢什么颜色？",
    "我家的灯坏了。", "你玩过什么游戏？", "我决定明天早起。",
]


_CONSEC_TIMEOUTS = 0
_MAX_CONSEC = 3


def _post(payload: dict, timeout: float = 90.0) -> httpx.Response | dict:
    global _CONSEC_TIMEOUTS
    try:
        r = httpx.post(BASE + "/v1/chat/completions", json=payload,
                       timeout=timeout, trust_env=False)
        _CONSEC_TIMEOUTS = 0
        return r
    except (httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError) as e:
        _CONSEC_TIMEOUTS += 1
        return {"_timeout": True, "exc": type(e).__name__}


def gen(system: str, messages: list[dict], sampling: dict, seed: int | None) -> dict:
    payload = {"messages": [{"role": "system", "content": system}] + messages,
               "stream": False, **sampling}
    if seed is not None:
        payload["seed"] = seed
    r = _post(payload)
    if isinstance(r, dict) and r.get("_timeout"):
        return {"reply": "", "error": True, "status": "timeout",
                "exc": r["exc"]}
    if r.status_code != 200:
        return {"reply": "", "error": True, "status": r.status_code}
    body = r.json()
    return {"reply": body["choices"][0]["message"]["content"],
            "error": False, "status": 200}


def window_messages(mode: str, history: list[dict], current: dict) -> list[dict]:
    """history = [{'role','content'}...] prior turns (user/assistant alternating).
    Return the message list to send (without system)."""
    if mode == "full":
        return history + [current]
    if mode == "core12":
        return history[-12:] + [current]  # 12 msgs (6 turns) + current
    if mode == "win12":
        return history[-12:] + [current]
    if mode == "win14":
        return history[-14:] + [current]
    if mode == "overflow":
        return history[-4:] + [current]  # fact long gone
    raise ValueError(mode)


def run_diag(candidates: list[str]) -> int:
    done = set()
    if DIAG_PATH.exists():
        for line in DIAG_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                o = json.loads(line)
                if not o.get("error"):
                    done.add(o["key"])
    rng = random.Random(20240501)
    total = 0
    with DIAG_PATH.open("a", encoding="utf-8") as fh:
        for g in candidates:
            cfg = M.GROUPS[g]
            sampling = cfg["sampling"]
            seed = 1 if sampling is M.S1 else None
            for mode in WINDOW_MODES:
                for fact_name, inj, probe, answer in FACTS:
                    for depth in DEPTHS:
                        key = f"{g}:{mode}:{fact_name}:{depth}"
                        if key in done:
                            continue
                        # build turns: fact injection + fillers + probe
                        turns = [{"role": "user", "content": inj}]
                        history = []
                        # assistant replies to injection
                        r = gen(cfg["system"], window_messages(mode, history, turns[-1]), sampling, seed)
                        if r["error"]:
                            fh.write(json.dumps({"key": key, "error": True,
                                                 "status": r["status"]}, ensure_ascii=False) + "\n")
                            fh.flush()
                            if _CONSEC_TIMEOUTS >= _MAX_CONSEC:
                                print(f"[memdiag] {_CONSEC_TIMEOUTS} consecutive "
                                      f"timeouts; aborting (exit 3) for server restart.",
                                      flush=True)
                                return 3
                            continue
                        history.append(turns[-1])
                        history.append({"role": "assistant", "content": r["reply"]})
                        for i in range(depth - 1):
                            u = {"role": "user", "content": FILLERS[(depth + i) % len(FILLERS)]}
                            a = gen(cfg["system"], window_messages(mode, history, u), sampling, seed)
                            if a["error"]:
                                break
                            history.append(u)
                            history.append({"role": "assistant", "content": a["reply"]})
                        probe_msg = {"role": "user", "content": probe}
                        pr = gen(cfg["system"], window_messages(mode, history, probe_msg), sampling, seed)
                        rec = {
                            "key": key, "group": g, "mode": mode,
                            "fact_name": fact_name, "depth": depth,
                            "expected": answer, "probe": probe,
                            "reply": pr["reply"], "error": pr["error"],
                        }
                        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                        fh.flush()
                        total += 1
                        if total % 25 == 0:
                            print(f"[memdiag] {total} done", flush=True)
                        if _CONSEC_TIMEOUTS >= _MAX_CONSEC:
                            print(f"[memdiag] {_CONSEC_TIMEOUTS} consecutive "
                                  f"timeouts; aborting (exit 3) for server restart.",
                                  flush=True)
                            return 3
    print(f"[memdiag] DONE total={total} -> {DIAG_PATH}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default="G0,G3,G6,G7",
                    help="comma-separated candidate groups")
    args = ap.parse_args()
    return run_diag(args.candidates.split(","))


if __name__ == "__main__":
    sys.exit(main())
