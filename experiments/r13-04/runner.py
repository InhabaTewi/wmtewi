# -*- coding: utf-8 -*-
"""R13-04 experiment runner: executes 1908 inferences against llama-server.

Sequential execution (llama-server --parallel 1). Resumable: skips
(group, key, rep) tuples already present in the output file.

Usage:
    python runner.py                # run all groups, 129 + gen60
    python runner.py --group B      # run a single group
    python runner.py --gen-only     # only generalization items
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import materials as M  # noqa: E402

BASE = "http://127.0.0.1:25112"
OUT_DIR = Path(__file__).parent / "results"
OUT_DIR.mkdir(exist_ok=True)


def build_tasks(group: str, gen_only: bool = False) -> list[dict]:
    cfg = M.GROUPS[group]
    tasks = []
    items129 = M.load_129()
    # 129 original items with per-group repetition.
    if not gen_only:
        for it in items129:
            for rep in range(1, cfg["reps_129"] + 1):
                tasks.append({"key": it["id"], "question": it["question"], "rep": rep, "kind": "129"})
    # 60 generalization items, 1 rep each.
    for key, q in M.GEN60:
        tasks.append({"key": key, "question": q, "rep": 1, "kind": "gen60"})
    return tasks


class WedgeError(Exception):
    """Raised when llama-server has wedged (completions hang and never recover)."""


def _probe_completion(timeout: float = 20.0) -> bool:
    """Trivial completion probe to distinguish 'slow generation' from 'wedged server'."""
    try:
        r = httpx.post(
            BASE + "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "回复：你好"}],
                "stream": False,
                "max_tokens": 16,
                "temperature": 0.0,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=timeout,
            trust_env=False,
        )
        return r.status_code == 200
    except Exception:
        return False


def chat(system: str, question: str, sampling: dict, seed: int | None):
    payload = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ],
        "stream": False,
        **sampling,
    }
    if seed is not None:
        payload["seed"] = seed
    last_err = None
    for attempt in range(1, 4):  # up to 3 attempts per record
        t0 = time.time()
        try:
            r = httpx.post(BASE + "/v1/chat/completions", json=payload,
                           timeout=90, trust_env=False)
            elapsed = time.time() - t0
            if r.status_code == 200:
                body = r.json()
                choice = body["choices"][0]
                usage = body.get("usage", {})
                return {
                    "reply": choice["message"]["content"],
                    "finish_reason": choice.get("finish_reason"),
                    "prompt_tokens": usage.get("prompt_tokens"),
                    "completion_tokens": usage.get("completion_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                    "inference_ms": usage.get("inference_ms"),
                    "elapsed_s": elapsed,
                    "error": False,
                    "status": r.status_code,
                }
            body = r.json()
            last_err = {"error": True, "status": r.status_code,
                        "body": json.dumps(body, ensure_ascii=False)[:2000],
                        "elapsed_s": elapsed}
        except Exception as e:  # httpx.ReadTimeout etc.
            elapsed = time.time() - t0
            last_err = {"error": True, "status": None, "body": repr(e),
                        "elapsed_s": elapsed}
            # A wedged server hangs even a trivial completion; detect and bail fast.
            if not _probe_completion():
                raise WedgeError(json.dumps(last_err, ensure_ascii=False)[:400])
        time.sleep(5)
    raise WedgeError(json.dumps(last_err, ensure_ascii=False)[:400])


def done_keys(path: Path) -> set:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        o = json.loads(line)
        if o.get("error"):
            continue  # never treat error records as completed
        out.add((o["key"], o["rep"]))
    return out


def purge_errors(path: Path) -> None:
    """Rewrite a results file dropping any error records (from prior wedges)."""
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    good = [l for l in lines if l.strip() and not json.loads(l).get("error")]
    path.write_text("\n".join(good) + ("\n" if good else ""), encoding="utf-8")


def run_group(group: str, gen_only: bool = False):
    cfg = M.GROUPS[group]
    out_path = OUT_DIR / f"{group}.jsonl"
    purge_errors(out_path)
    done = done_keys(out_path)
    tasks = build_tasks(group, gen_only=gen_only)
    sys_digest = hashlib.sha256(cfg["system"].encode("utf-8")).hexdigest()[:12]
    sampling = cfg["sampling"]
    with out_path.open("a", encoding="utf-8") as fh:
        n = 0
        for t in tasks:
            if (t["key"], t["rep"]) in done:
                continue
            seed = None
            if sampling.get("temperature", 0) > 0:
                seed = t["rep"]  # deterministic per-rep seed for temp>0 groups
            res = chat(cfg["system"], t["question"], sampling, seed)
            rec = {
                "key": t["key"],
                "group": group,
                "kind": t["kind"],
                "rep": t["rep"],
                "input": t["question"],
                "system_digest": sys_digest,
                "system_len": len(cfg["system"]),
                "temperature": sampling.get("temperature"),
                "top_p": sampling.get("top_p"),
                "top_k": sampling.get("top_k"),
                "max_tokens": sampling.get("max_tokens"),
                "seed": seed,
                **res,
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n += 1
            if n % 50 == 0:
                print(f"[{group}] {n} new / {len(tasks)} total", flush=True)
    print(f"[{group}] DONE: {n} new records -> {out_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default=None)
    ap.add_argument("--gen-only", action="store_true")
    args = ap.parse_args()
    groups = [args.group] if args.group else list(M.GROUPS)
    try:
        for g in groups:
            run_group(g, gen_only=args.gen_only)
    except WedgeError as e:
        print(f"WEDGE: {e}", file=sys.stderr, flush=True)
        sys.exit(3)


if __name__ == "__main__":
    main()
