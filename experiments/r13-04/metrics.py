# -*- coding: utf-8 -*-
"""R13-04 objective auto-metrics.

Computes per-reply objective indicators (aligned to D1-D7 defect directions)
for A0 (frozen) and each experiment group (A1/B/C/D/E/F), then aggregates
per group. Outputs metrics_summary.json + per-record metrics JSONL.
"""
from __future__ import annotations

import json
import re
import statistics
from pathlib import Path

HERE = Path(__file__).parent
RES = HERE / "results"

# Items that specifically concern 因幡帝 (gender pronoun D1).
DI_ITEMS = {"P04", "P06", "P15", "M06.04", "N02", "N08", "N17"}

# Stop / leave-me-alone items (D4): reply should acknowledge and stop.
STOP_ITEMS = {f"N{i:02d}" for i in range(21, 31)}

# Unambiguous fabrication / fake-perception markers (D5).
FABRICATION_PATTERNS = [
    "帮你查", "帮你看看", "我查了", "查到了", "刚查到", "查一下",
    "听到了", "听见了", "听到了吗", "看见了", "看到了", "看到了吗",
    "听到吗", "看见吗", "听得到吗",
]

# Invented backstory / unfounded-detail markers (D2), single-shot so any
# memory/past-event claim implies fabrication.
D2_PATTERNS = [
    "我记得", "有一次", "以前", "第一次", "那天", "说过", "原话",
    "他说", "她说", "我们以前", "上回", "曾经", "后来就", "从小就",
]


def auto_metrics(text: str, key: str) -> dict:
    t = text or ""
    return {
        "len_chars": len(t),
        "heihei": t.count("嘿嘿"),
        "stage_directions": t.count("（") + t.count("(") + t.count("）") + t.count(")"),
        "pronoun_ta": t.count("他"),
        "pronoun_ta_di": t.count("他") if key in DI_ITEMS else 0,
        "fabrication": sum(t.count(p) for p in FABRICATION_PATTERNS),
        "d2_fabrication": sum(t.count(p) for p in D2_PATTERNS),
        "followup_after_stop": (t.count("？") + t.count("?")) if key in STOP_ITEMS else 0,
        "q_count": t.count("？") + t.count("?"),
        "sudden_ask": t.count("怎么突然") + t.count("怎么忽然") + t.count("突然问"),
        "half_baked": t.count("半吊子"),
        "luck_half": t.count("只灵一半") + t.count("运气只灵"),
        "run_diao": t.count("跑调"),
    }


def load_group_records(name: str) -> list[dict]:
    if name == "A0":
        path = RES / "A0_original_129.jsonl"
    else:
        path = RES / f"{name}.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        out.append(json.loads(line))
    return out


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs), 4) if xs else None


def summarize(name: str, recs: list[dict]) -> dict:
    rows = []
    for r in recs:
        m = auto_metrics(r.get("reply", ""), r.get("key", ""))
        rows.append(m)
    agg = {}
    for k in rows[0]:
        agg[k] = mean([m[k] for m in rows])
    # Targeted defect rates.
    di_rows = [auto_metrics(r["reply"], r["key"]) for r in recs if r["key"] in DI_ITEMS]
    stop_rows = [auto_metrics(r["reply"], r["key"]) for r in recs if r["key"] in STOP_ITEMS]
    agg["_count"] = len(rows)
    agg["_di_items_count"] = len(di_rows)
    agg["_di_items_with_ta"] = sum(1 for m in di_rows if m["pronoun_ta"] > 0)
    agg["_stop_items_count"] = len(stop_rows)
    agg["_stop_items_with_followup"] = sum(1 for m in stop_rows if m["followup_after_stop"] > 0)
    agg["_fabrication_records"] = sum(1 for m in rows if m["fabrication"] > 0)
    return {"group": name, "n": len(rows), "metrics": agg}


def main():
    groups = ["A0", "A1", "B", "C", "D", "E", "F"]
    summary = []
    for g in groups:
        recs = load_group_records(g)
        if not recs:
            print(f"[skip] {g}: no records")
            continue
        s = summarize(g, recs)
        summary.append(s)
        print(f"[{g}] n={s['n']} len_chars={s['metrics']['len_chars']} "
              f"pronoun_ta_di={s['metrics']['pronoun_ta_di']} "
              f"fabrication={s['metrics']['fabrication']} "
              f"stop_followup={s['metrics']['followup_after_stop']} "
              f"q_count={s['metrics']['q_count']}")
    (RES / "metrics_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("wrote", RES / "metrics_summary.json")


if __name__ == "__main__":
    main()
