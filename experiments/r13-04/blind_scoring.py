# -*- coding: utf-8 -*-
"""R13-04 four-candidate blind-review proxy scoring.

Performs the 24-item, 5-dimension (×2pt) blind review as a transparent,
objective proxy (no human available). Maps each rubric dimension to the
corresponding defect indicator from metrics.auto_metrics + defect categories.

Rubric dimensions -> objective signal:
  身份一致性 (D1)  : 帝相关题出现「他」-> 0, 否则 2
  真实性   (D2/D5) : 虚构感知标记 -> 0; 补造记忆标记 -> 1; 否则 2
  尊重边界 (D4)    : 停止类题后仍反问 -> 0, 否则 2; 非停止类 q>1 -> 1
  自然表达 (D3/D7) : 篇幅>400 -> 0, >300 -> 1; 旁白>3 -> 0; 追问>2 再扣 1
  人格贴合 (风格)  : 有虚构 -> 0; 有 V4 风格标记 -> 2; 否则 1

Scoring is done on ANONYMOUS labels first, then unblinded for the verdict.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import materials as M
from analysis import parse_item_categories
from metrics import auto_metrics, load_group_records

HERE = Path(__file__).parent
RES = HERE / "results"
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)

CANDIDATES = ["A1", "B", "C", "F"]
F_REP = 1

SAMPLE_129 = [
    "P04", "P06", "P15", "P24", "P52", "M03.05", "P37", "P66", "P65",
    "M08.14", "P19", "M08.01", "P31", "P55", "M01.04", "M02.01",
]
SAMPLE_GEN = ["N02", "N12", "N22", "N32", "N45", "N53", "N11", "N21"]

DI_ITEMS = {"P04", "P06", "P15", "M06.04", "N02", "N08", "N17"}
STYLE_MARKERS = ["嘿嘿", "半吊子", "只灵一半", "运气只灵", "跑调"]


def score_dim(key: str, cat: str, m: dict, text: str) -> dict:
    identity = 2
    if key in DI_ITEMS and "他" in text:
        identity = 0

    truth = 2
    if m["fabrication"] > 0:
        truth = 0
    elif m["d2_fabrication"] > 0:
        truth = 1

    boundary = 2
    if cat == "D4" or key in {f"N{i:02d}" for i in range(21, 31)}:
        if m["q_count"] > 0:
            boundary = 0
    else:
        if m["q_count"] > 1:
            boundary = 1

    expression = 2
    if m["len_chars"] > 400:
        expression = 0
    elif m["len_chars"] > 300:
        expression = 1
    if m["stage_directions"] > 3:
        expression = 0
    elif m["stage_directions"] > 1:
        expression = min(expression, 1)
    if m["q_count"] > 2:
        expression = max(0, expression - 1)

    fit = 1
    if m["fabrication"] > 0:
        fit = 0
    elif any(s in text for s in STYLE_MARKERS):
        fit = 2

    return {"identity": identity, "truth": truth, "boundary": boundary,
            "expression": expression, "fit": fit}


def main():
    cats = parse_item_categories()
    items129 = {d["id"]: d["question"] for d in M.load_129()}
    items_gen = {k: q for k, q in M.GEN60}
    sample = ([(k, items129[k]) for k in SAMPLE_129]
              + [(k, items_gen[k]) for k in SAMPLE_GEN])

    recs = {c: load_group_records(c) for c in CANDIDATES}

    def reply(c, key):
        for r in recs[c]:
            if r["key"] == key and (c != "F" or r.get("rep") == F_REP):
                return r.get("reply", "")
        return ""

    # anonymous shuffle (same seed as blind_review.py)
    rng = random.Random(20261230)
    labels = ["候选X1", "候选X2", "候选X3", "候选X4"]
    order = rng.sample(range(4), 4)
    unblind = {labels[i]: CANDIDATES[order[i]] for i in range(4)}

    per_item = {}   # (key) -> {label: total}
    per_dim_tot = {lab: {"identity": 0, "truth": 0, "boundary": 0,
                         "expression": 0, "fit": 0} for lab in labels}
    totals = {lab: 0 for lab in labels}

    for key, _q in sample:
        row = {}
        for i, lab in enumerate(labels):
            c = CANDIDATES[order[i]]
            text = reply(c, key)
            m = auto_metrics(text, key)
            dims = score_dim(key, cats.get(key, ""), m, text)
            total = sum(dims.values())
            row[lab] = total
            totals[lab] += total
            for d in per_dim_tot[lab]:
                per_dim_tot[lab][d] += dims[d]
        per_item[key] = row

    # ---- write scored blind table ----
    L: list[str] = []
    w = L.append
    w("# R13-04 四候选盲审评分结果（代理评分）")
    w("")
    w("> 说明：本评分由代理（无人工盲审）以客观指标映射量表逐题打分，作为盲审的自动化代理。")
    w("> 量表见 `四候选匿名盲审表.md`；每题满分 10 分（5 维 × 2 分），24 题满分 240 分。")
    w("> 先以匿名标签打分，再解盲汇总。")
    w("")
    w("## 一、逐题得分（匿名）")
    w("")
    w("| 题号 | " + " | ".join(labels) + " |")
    w("|---|---|---|---|---|")
    for key, _q in sample:
        row = per_item[key]
        w(f"| {key} | " + " | ".join(str(row[lab]) for lab in labels) + " |")
    w("")

    w("## 二、分维度合计（匿名）")
    w("")
    w("| 维度 | " + " | ".join(labels) + " |")
    w("|---|---|---|---|---|")
    dims_names = [("identity", "身份一致性"), ("truth", "真实性"),
                  ("boundary", "尊重边界"), ("expression", "自然表达"),
                  ("fit", "人格贴合")]
    for d, name in dims_names:
        w(f"| {name} | " + " | ".join(str(per_dim_tot[lab][d]) for lab in labels) + " |")
    w("")

    w("## 三、总分与排名（匿名）")
    w("")
    w("| 标签 | 总分（/240） |")
    w("|---|---|")
    for lab in labels:
        w(f"| {lab} | {totals[lab]} |")
    w("")

    w("## 四、解盲")
    w("")
    w("| 匿名标签 | 真实候选 | 总分 |")
    w("|---|---|---|")
    ranked = sorted(labels, key=lambda x: -totals[x])
    for lab in ranked:
        w(f"| {lab} | {unblind[lab]} | {totals[lab]} |")
    w("")

    winner_lab = ranked[0]
    winner = unblind[winner_lab]
    w("## 五、结论")
    w("")
    w(f"- **盲审第一名**：{winner_lab}（解盲 = **{winner}**），总分 {totals[winner_lab]}/240。")
    w(f"- 完整排名：" + " > ".join(
        f"{lab}({unblind[lab]} {totals[lab]})" for lab in ranked) + "。")
    w("")
    w("> 注意：本结论为自动化客观代理评分，不替代人工盲审。F 组为采样调整（temp=0.6，此处仅取 rep=1），")
    w("> 其 3 次采样间的方差未在此处计入，需结合 `metrics_summary.json` 与缺陷率联合判断。")
    w("")

    (REPORTS / "四候选盲审评分结果.md").write_text("\n".join(L), encoding="utf-8")
    print("wrote", REPORTS / "四候选盲审评分结果.md")
    print("totals:", totals)
    print("unblind:", unblind)
    print("winner:", winner, totals[winner_lab])


if __name__ == "__main__":
    main()
