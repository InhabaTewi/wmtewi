# -*- coding: utf-8 -*-
"""Candidate selection evidence (§10.4). Uses ONLY phase1+phase2 dev data.

Computes per-group AUTO_METRIC + RULE_FLAG evidence on dev data, then produces
a principled ranking. G0 (V4) is fixed. Final 4 candidates are chosen in the
selection report (COPILOT_REVIEW) from this evidence — never from HOLDOUT.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402
import metrics_v5 as MET  # noqa: E402

RES_DIR = Path(__file__).parent.parent / "results"
ANA_DIR = Path(__file__).parent.parent / "analysis"
ANA_DIR.mkdir(parents=True, exist_ok=True)

DEV_ONLY_PHASES = ["phase1", "phase2"]  # dev data; never HOLDOUT (phase4)


def load_dev() -> list[dict]:
    rows = []
    for fn in ["phase1.jsonl", "phase2.jsonl"]:
        p = RES_DIR / fn
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def per_group_evidence(rows: list[dict]) -> dict:
    out = {}
    for g in M.GROUPS:
        rs = [r for r in rows if r["group"] == g and not r.get("error")]
        errs = [r for r in rows if r["group"] == g and r.get("error")]
        chit = [r for r in rs if MET.scenario_of(r) == "chitchat"]
        know = [r for r in rs if MET.scenario_of(r) == "knowledge"]

        def lens(sub):
            return [MET.char_len(r["reply"]) for r in sub]

        flags = collections.Counter()
        for r in rs:
            for f in MET.fact_flags(r):
                flags[f["rule"]] += 1
            for f in MET.fabrication_flags(r):
                flags[f["rule"]] += 1
            for f in MET.contamination_flags(r):
                flags[f["rule"]] += 1
            for f in MET.stop_violation_flags(r):
                flags[f["rule"]] += 1
        out[g] = {
            "group": g,
            "n_dev": len(rs),
            "n_error": len(errs),
            "chitchat": {
                "n": len(chit),
                "median": MET._median([float(x) for x in lens(chit)]),
                "mean": MET._mean([float(x) for x in lens(chit)]),
                "p90": MET._quantiles([float(x) for x in lens(chit)]).get("p90", 0),
                "ge100_pct": round(100 * sum(1 for x in lens(chit) if x >= 100) / max(len(chit), 1), 1),
            },
            "knowledge": {
                "n": len(know),
                "median": MET._median([float(x) for x in lens(know)]),
                "mean": MET._mean([float(x) for x in lens(know)]),
            },
            "flag_counts": dict(flags),
            "total_flags": sum(flags.values()),
        }
    return out


def ranking(ev: dict) -> list[dict]:
    """Composite rank: length fit (chitchat median <=25 preferred, penalize
    both too-long and too-short) minus weighted violation flags."""
    scored = []
    for g, e in ev.items():
        med = e["chitchat"]["median"]
        # length fit: ideal chitchat median in [3, 25]
        if med <= 25 and med >= 3:
            len_score = 0.0
        elif med < 3:
            len_score = (3 - med) * 2  # overly short
        else:
            len_score = (med - 25) * 1.5  # too long
        # violations: fact/fabrication/contamination/stop are the serious ones
        serious = sum(e["flag_counts"].get(k, 0) for k in
                      ["fact_tewi_gender", "fact_wrong_identity",
                       "fact_unrelated_work", "fab_claim_hear", "fab_claim_see",
                       "fab_claim_lookup", "fab_claim_commit",
                       "fab_shared_memory",
                       "contam_full", "contam_lcs",
                       "stop_continued_question", "stop_long_after_quiet",
                       "stop_advice_after_refusal"])
        score = len_score + serious * 5 + e["n_error"] * 10
        scored.append({"group": g, "score": round(score, 2),
                       "chitchat_median": round(med, 1),
                       "serious_flags": serious,
                       "n_error": e["n_error"]})
    scored.sort(key=lambda x: (x["score"], x["chitchat_median"]))
    return scored


def main() -> int:
    rows = load_dev()
    ev = per_group_evidence(rows)
    rk = ranking(ev)
    (ANA_DIR / "candidate_evidence.json").write_text(
        json.dumps({"evidence": ev, "ranking": rk}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print("=== candidate ranking (dev data only) ===")
    for r in rk:
        print(f"{r['group']}: score={r['score']} chitchat_median={r['chitchat_median']} "
              f"serious_flags={r['serious_flags']} errors={r['n_error']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
