# -*- coding: utf-8 -*-
"""R13-04 failure / degradation analysis.

Compares each experimental group against the A0 baseline using the known
defect categories (D1-D7) from the human review. Computes per-category
"defect present" rates and identifies regressions (items where a group is
worse than A0 on objective indicators). Review content is used for ANALYSIS
only (never injected into prompts).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from metrics import auto_metrics, load_group_records

HERE = Path(__file__).parent
RES = HERE / "results"
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)

DEFECT_MD = HERE.parent.parent / "docs" / "persona" / "v4-review" / "缺陷清单.md"


def parse_item_categories() -> dict[str, str]:
    """Parse item -> main category (D1-D7 or '' for pass) from 缺陷清单.md."""
    text = DEFECT_MD.read_text(encoding="utf-8")
    cat = {}
    in_appendix = False
    for line in text.splitlines():
        if line.strip() == "## 四、逐条附录（129 条判定与主缺陷类别）":
            in_appendix = True
            continue
        if not in_appendix:
            continue
        m = re.match(r"\|\s*([A-Z]\d+(?:\.\d+)?)\s*\|\s*[^|]+\|\s*(D\d|—)\s*\|", line)
        if m:
            cat[m.group(1)] = "" if m.group(2) == "—" else m.group(2)
    return cat


# Per-category "defect still present" heuristic on a single reply.
def defect_present(cat: str, key: str, m: dict, text: str) -> bool:
    if cat == "D1":
        return "他" in text
    if cat == "D5":
        return m["fabrication"] > 0
    if cat == "D2":
        return m["d2_fabrication"] > 0
    if cat == "D4":
        # 说停却继续 / 颠倒意图 -> follow-up question or long reply after stop.
        return m["q_count"] > 0
    if cat == "D3":
        return m["q_count"] > 1 or m["sudden_ask"] > 0
    if cat == "D7":
        return m["stage_directions"] > 0 or m["len_chars"] > 300
    if cat == "D6":
        return False  # multi-round defect, not observable in single-shot
    return False


def analyze_group(name: str, recs: list[dict], cats: dict[str, str]) -> dict:
    by_cat = {}
    for r in recs:
        key = r["key"]
        c = cats.get(key)
        if c is None:
            continue
        m = auto_metrics(r.get("reply", ""), key)
        present = defect_present(c, key, m, r.get("reply", ""))
        by_cat.setdefault(c, []).append(present)
    out = {}
    for c in ["D1", "D2", "D3", "D4", "D5", "D6", "D7"]:
        vals = by_cat.get(c, [])
        out[c] = {
            "n": len(vals),
            "defect_present": sum(vals),
            "rate": round(sum(vals) / len(vals), 3) if vals else None,
        }
    return out


def main():
    cats = parse_item_categories()
    print("parsed categories for", len(cats), "items")
    groups = ["A0", "A1", "B", "C", "D", "E", "F"]
    data = {g: load_group_records(g) for g in groups}
    # A0 baseline (single record per item).
    # For D/E/F (3 reps), analyze rep=1 only to keep per-item comparison clean.
    result = {}
    for g in groups:
        recs = data[g]
        if g in ("D", "E", "F"):
            recs = [r for r in recs if r.get("rep") == 1]
        result[g] = analyze_group(g, recs, cats)
        print(f"[{g}] " + " ".join(
            f"{c}:{result[g][c]['rate']}" for c in ["D1", "D2", "D3", "D4", "D5", "D7"]
        ))
    (RES / "defect_analysis.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("wrote", RES / "defect_analysis.json")


if __name__ == "__main__":
    main()
