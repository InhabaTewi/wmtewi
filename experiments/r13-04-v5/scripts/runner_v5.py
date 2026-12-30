# -*- coding: utf-8 -*-
"""R13-04-V5 inference runner (phase-aware, resumable, multi-turn capable).

Phases (directive §10):
  smoke   - G0..G10 x 3 common questions (33, saved separately)
  phase1  - 11 groups x 190 [H30+P70+N-DEV60+K30] = 2090  (S1 seed=1)
  phase2  - G7..G10 x 90 [H30+N-DEV60] x seeds {2,3} = 720
  phase4  - 4 candidates x N-HOLDOUT60 = 240
  phase5  - 4 candidates x 155 [M08 59 + M12 96] = 620 (real multi-turn)

Resumable: skips keys already present (non-error) in results/{phase}.jsonl.
Wedges: raises WedgeError (exit 3) so the supervisor restarts the server.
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
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402

BASE = "http://127.0.0.1:25112"
OUT_DIR = Path(__file__).parent.parent / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)

SMOKE_QUESTIONS = ["你好。", "你叫什么名字？", "你会修东西吗？"]

# candidate groups selected after phase1+2 analysis (§10.4). Filled by --candidates.
DEFAULT_CANDIDATES = ["G0", "G3", "G6", "G7"]


class WedgeError(Exception):
    """llama-server wedged (completions hang and never recover)."""


def _probe_completion(timeout: float = 20.0) -> bool:
    try:
        r = httpx.post(
            BASE + "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "回复：你好"}],
                "stream": False, "max_tokens": 16, "temperature": 0.0,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            timeout=timeout, trust_env=False,
        )
        return r.status_code == 200
    except Exception:
        return False


def _post(payload: dict, timeout: float = 300.0) -> httpx.Response:
    return httpx.post(BASE + "/v1/chat/completions", json=payload,
                      timeout=timeout, trust_env=False)


def gen(system: str, messages: list[dict], sampling: dict, seed: int | None) -> dict:
    """One generation with bounded retry + wedge detection. Returns record fields."""
    payload = {
        "messages": [{"role": "system", "content": system}] + messages,
        "stream": False,
        **sampling,
    }
    if seed is not None:
        payload["seed"] = seed
    last_err = None
    for attempt in range(1, 4):
        t0 = time.time()
        try:
            r = _post(payload)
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
                    "elapsed_s": round(elapsed, 3),
                    "error": False, "status": 200, "attempts": attempt,
                }
            body = r.json()
            last_err = {"error": True, "status": r.status_code,
                        "body": json.dumps(body, ensure_ascii=False)[:2000],
                        "elapsed_s": round(elapsed, 3)}
        except Exception as e:
            elapsed = time.time() - t0
            last_err = {"error": True, "status": None, "body": repr(e),
                        "elapsed_s": round(elapsed, 3)}
            if not _probe_completion():
                raise WedgeError(json.dumps(last_err, ensure_ascii=False)[:400])
        time.sleep(5)
    raise WedgeError(json.dumps(last_err, ensure_ascii=False)[:400])


def _sampling_meta(sampling: dict) -> dict:
    return {
        "temperature": sampling.get("temperature"),
        "top_p": sampling.get("top_p"),
        "top_k": sampling.get("top_k"),
        "min_p": sampling.get("min_p"),
        "repeat_penalty": sampling.get("repeat_penalty"),
        "max_tokens": sampling.get("max_tokens"),
    }


def _seed_for(group: str) -> int | None:
    return 1 if M.GROUPS[group]["sampling"] is M.S1 else None


def _items_for(phase: str) -> list[dict]:
    if phase in ("phase1", "phase2"):
        h = D.load_h30()
        ndev = D.n120_split()["N-DEV60"]
        if phase == "phase1":
            return h + D.load_p70() + ndev + [
                {"id": i, "category": c, "question": q, "key_points": k}
                for i, c, q, k in D.K30_ITEMS
            ]
        return h + ndev
    if phase == "phase4":
        return D.n120_split()["N-HOLDOUT60"]
    return []


def build_tasks(phase: str, group: str | None, candidates: list[str]) -> list[dict]:
    tasks: list[dict] = []
    if phase == "smoke":
        groups = [group] if group else list(M.GROUPS)
        for g in groups:
            for i, q in enumerate(SMOKE_QUESTIONS, 1):
                tasks.append({"key": f"{g}:smoke{i}", "group": g, "kind": "smoke",
                              "item_id": f"smoke{i}", "question": q, "seed": None})
        return tasks
    if phase in ("phase1", "phase2", "phase4"):
        groups = [group] if group else (
            list(M.GROUPS) if phase == "phase1"
            else ["G7", "G8", "G9", "G10"] if phase == "phase2"
            else candidates
        )
        items = _items_for(phase)
        for g in groups:
            seeds = [None]
            if M.GROUPS[g]["sampling"] is M.S1:
                seeds = [1] if phase in ("phase1", "phase4") else [2, 3]
            for seed in seeds:
                for it in items:
                    key = f"{g}:{it['id']}:{seed}"
                    tasks.append({"key": key, "group": g, "kind": phase,
                                  "item_id": it["id"], "question": it["question"],
                                  "seed": seed, "category": it.get("category")})
        return tasks
    if phase == "phase5":
        groups = candidates
        convs = D.load_m08() + D.load_m12()  # 8 + 12 = 20 conversations
        for g in groups:
            seed = _seed_for(g)
            for c in convs:
                for t in c["turns"]:
                    key = f"{g}:{c['conversation']}:{t['round']}:{seed}"
                    tasks.append({"key": key, "group": g, "kind": "phase5",
                                  "conversation": c["conversation"],
                                  "round": t["round"],
                                  "total_rounds": len(c["turns"]),
                                  "question": t["message"], "seed": seed})
        return tasks
    raise ValueError(f"unknown phase {phase}")


def done_keys(path: Path) -> set[str]:
    if not path.exists():
        return set()
    out = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        o = json.loads(line)
        if not o.get("error"):
            out.add(o["key"])
    return out


def purge_errors(path: Path) -> None:
    if not path.exists():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    good = [l for l in lines if l.strip() and not json.loads(l).get("error")]
    path.write_text("\n".join(good) + ("\n" if good else ""), encoding="utf-8")


def load_prior_turns(path: Path, conversation: str, seed: int | None) -> dict[int, str]:
    """Map round -> assistant reply for already-completed turns of a conversation."""
    if not path.exists():
        return {}
    out: dict[int, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        o = json.loads(line)
        if o.get("error") or o.get("conversation") != conversation:
            continue
        if seed is not None and o.get("seed") != seed:
            continue
        out[o["round"]] = o["reply"]
    return out


def run_phase(phase: str, group: str | None, candidates: list[str]) -> int:
    out_path = OUT_DIR / f"{phase}.jsonl"
    purge_errors(out_path)
    done = done_keys(out_path)
    tasks = build_tasks(phase, group, candidates)
    # order by group for stable resumable progress
    tasks.sort(key=lambda t: (t["group"], t["key"]))
    print(f"[{phase}] total={len(tasks)} already_done={len(done)}", flush=True)
    start = time.time()
    last_report = start
    n_new = n_skip = 0

    # Pre-index multi-turn conversation tasks in stable round order.
    conv_tasks: dict[tuple, list[dict]] = {}
    if phase == "phase5":
        for t in tasks:
            conv_tasks.setdefault((t["group"], t["conversation"], t["seed"]), []).append(t)
        for k in conv_tasks:
            conv_tasks[k].sort(key=lambda x: x["round"])

    # Load already-generated replies per conversation; update as we generate.
    prior: dict[tuple, dict[int, str]] = {}

    with out_path.open("a", encoding="utf-8") as fh:
        for t in tasks:
            if t["key"] in done:
                n_skip += 1
                continue
            cfg = M.GROUPS[t["group"]]
            sampling = cfg["sampling"]
            seed = t["seed"]
            history: list[dict] = []
            if phase == "phase5":
                ck = (t["group"], t["conversation"], seed)
                if ck not in prior:
                    prior[ck] = load_prior_turns(out_path, t["conversation"], seed)
                for ct in conv_tasks[ck]:
                    if ct["round"] >= t["round"]:
                        break
                    if ct["round"] in prior[ck]:
                        history.append({"role": "user", "content": ct["question"]})
                        history.append({"role": "assistant",
                                        "content": prior[ck][ct["round"]]})
            messages = history + [{"role": "user", "content": t["question"]}]

            res = gen(cfg["system"], messages, sampling, seed)
            if phase == "phase5":
                prior.setdefault((t["group"], t["conversation"], seed), {})[t["round"]] = res["reply"]
            rec = {
                "key": t["key"], "group": t["group"], "phase": phase,
                "kind": t["kind"], "item_id": t.get("item_id"),
                "conversation": t.get("conversation"), "round": t.get("round"),
                "total_rounds": t.get("total_rounds"), "seed": seed,
                "category": t.get("category"),
                "input": t["question"],
                "history": history,
                "system_digest": hashlib.sha256(cfg["system"].encode("utf-8")).hexdigest()[:12],
                "system_len": len(cfg["system"]),
                **_sampling_meta(sampling),
                **res,
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n_new += 1
            now = time.time()
            if n_new % 50 == 0 or (now - last_report) >= 600:
                elapsed = now - start
                rate = n_new / max(elapsed, 1)
                remaining = (len(tasks) - n_skip - n_new) / max(rate, 1e-6)
                print(f"[{phase}] {n_new} new / {n_skip} skip / "
                      f"{len(tasks) - n_new - n_skip} left | "
                      f"rate={rate:.3f}/s ETA={remaining/60:.1f}min", flush=True)
                last_report = now
    print(f"[{phase}] DONE new={n_new} skip={n_skip} -> {out_path}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True,
                    choices=["smoke", "phase1", "phase2", "phase4", "phase5"])
    ap.add_argument("--group", default=None)
    ap.add_argument("--candidates", default=None,
                    help="comma-separated groups for phase4/phase5")
    args = ap.parse_args()
    candidates = args.candidates.split(",") if args.candidates else DEFAULT_CANDIDATES
    try:
        return run_phase(args.phase, args.group, candidates)
    except WedgeError as e:
        print(f"WEDGE: {e}", file=sys.stderr, flush=True)
        return 3


if __name__ == "__main__":
    sys.exit(main())
