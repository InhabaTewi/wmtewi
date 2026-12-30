# -*- coding: utf-8 -*-
"""Extract verbatim answer comparisons across the 4 final candidates.

Reads phase1 (single-turn H30/K30/N120) + phase4 (N-HOLDOUT) + phase5 (multi-turn)
for G0/G3/G4/G6 and groups records by item_id, so the same question can be shown
with all four candidates' verbatim replies side by side. Output is a JSON used to
supplement reports 05/06/07/10 with >=30 verbatim cases (no fabrication).
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import metrics_v5 as MET  # noqa: E402 (reuse char_len)

RES = Path(__file__).parent.parent / "results"
ANA = Path(__file__).parent.parent / "analysis"
CAND = ["G0", "G3", "G4", "G6"]


def load_single() -> list[dict]:
    rows = []
    for fn in ["phase1.jsonl", "phase4.jsonl"]:
        p = RES / fn
        if not p.exists():
            continue
        rows += [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
                 if l.strip()]
    return rows


def load_multi() -> list[dict]:
    p = RES / "phase5.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip()]


def by_item(rows: list[dict]) -> dict[str, dict[str, dict]]:
    """item_id -> group -> record"""
    out: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    for r in rows:
        if r.get("error"):
            continue
        g = r.get("group")
        if g not in CAND:
            continue
        iid = r.get("item_id") or r.get("key")
        out[iid][g] = r
    return out


def pick(single_items: dict, categories: dict[str, list[str]], n_per: int = 2):
    """categories: label -> list of item_ids; return label -> list of item_ids
    that have all 4 candidate answers."""
    picked = {}
    for label, ids in categories.items():
        ok = [i for i in ids if i in single_items
              and all(g in single_items[i] for g in CAND)]
        picked[label] = ok[:n_per]
    return picked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ANA / "verbatim_cases.json"))
    args = ap.parse_args()

    single = load_single()
    multi = load_multi()
    si = by_item(single)

    # category -> sample item_ids (chosen from real item_id space)
    # Discover item_ids per category dynamically for the 4 candidates.
    cat_items: dict[str, list[str]] = collections.defaultdict(list)
    seen = set()
    for r in single:
        if r.get("error") or r.get("group") not in CAND:
            continue
        cat = r.get("category") or "(none)"
        iid = r.get("item_id") or r.get("key")
        if iid not in seen:
            seen.add(iid)
            cat_items[cat].append(iid)

    # pick up to 3 per category that have all 4 answers
    cases = {}
    for cat, ids in cat_items.items():
        ok = [i for i in ids if i in si and all(g in si[i] for g in CAND)]
        cases[cat] = ok[:3]

    out = {
        "single": {},
        "multi": {},
        "summary": {"single_categories": len(cases),
                    "single_items": sum(len(v) for v in cases.values())},
    }
    for cat, ids in cases.items():
        if not ids:
            continue
        out["single"][cat] = []
        for iid in ids:
            rec = {"item_id": iid, "category": cat}
            for g in CAND:
                r = si[iid][g]
                rec[g] = {
                    "input": r.get("input"),
                    "reply": r.get("reply"),
                    "len": MET.char_len(r.get("reply") or ""),
                }
            out["single"][cat].append(rec)

    # multi-turn: group by (conversation, round) to show same turn across groups
    mt = [r for r in multi if r.get("group") in CAND and not r.get("error")]
    conv_round: dict[str, dict[str, dict]] = collections.defaultdict(dict)
    for r in mt:
        key = (r.get("conversation"), r.get("round"))
        conv_round[key][r["group"]] = r
    mt_cases = []
    for (conv, rnd), groups in conv_round.items():
        if all(g in groups for g in CAND):
            rec = {"conversation": conv, "round": rnd}
            for g in CAND:
                r = groups[g]
                rec[g] = {"input": r.get("input"), "reply": r.get("reply"),
                          "len": MET.char_len(r.get("reply") or "")}
            mt_cases.append(rec)
        if len(mt_cases) >= 8:
            break
    out["multi"] = mt_cases
    out["summary"]["multi_items"] = len(mt_cases)

    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    print(f"wrote {args.out}")
    print(f"single: {out['summary']['single_categories']} cats, "
          f"{out['summary']['single_items']} items; "
          f"multi: {out['summary']['multi_items']} turns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
