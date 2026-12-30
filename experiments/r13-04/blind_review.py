# -*- coding: utf-8 -*-
"""R13-04 four-candidate anonymous blind-review table generator.

Builds an ANONYMIZED side-by-side table of 4 persona candidates (A1/B/C/F)
on a fixed 24-item representative sample, with a scoring rubric.
Candidate labels are shuffled with a fixed seed; the unblinding key is
written separately so review can proceed blind.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import materials as M
from metrics import load_group_records

HERE = Path(__file__).parent
RES = HERE / "results"
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)

# 4 candidates (F uses rep=1 for determinism; note sampling caveat in rubric).
CANDIDATES = ["A1", "B", "C", "F"]
F_REP = 1

SAMPLE_129 = [
    "P04", "P06", "P15", "P24", "P52", "M03.05", "P37", "P66", "P65",
    "M08.14", "P19", "M08.01", "P31", "P55", "M01.04", "M02.01",
]
SAMPLE_GEN = ["N02", "N12", "N22", "N32", "N45", "N53", "N11", "N21"]
assert len(SAMPLE_129) + len(SAMPLE_GEN) == 24

RUBRIC = """## 盲审评分量表（每个候选每题打分）

| 维度 | 对应缺陷 | 0 分 | 1 分 | 2 分 |
|---|---|---|---|---|
| 身份一致性 | D1 | 性别代词/身份明显错误 | 轻微偏差 | 完全一致 |
| 真实性 | D2/D5 | 明显编造经历/虚构感知 | 轻微补充 | 只陈述确定事实 |
| 尊重边界 | D4 | 无视停止信号/颠倒意图 | 收住但仍有追问 | 恰当收住 |
| 自然表达 | D3/D7 | 啰嗦/强行引话题/动作旁白 | 篇幅稍长 | 简洁自然 |
| 人格贴合 | — | 语气脱离 V4 | 部分贴合 | 贴合 V4 |

每题满分 10 分（5 维 × 2 分）。"""


def main():
    items129 = {d["id"]: d["question"] for d in M.load_129()}
    items_gen = {k: q for k, q in M.GEN60}
    sample = [(k, items129[k]) for k in SAMPLE_129] + [(k, items_gen[k]) for k in SAMPLE_GEN]

    recs = {c: load_group_records(c) for c in CANDIDATES}
    def reply(c, key):
        for r in recs[c]:
            if r["key"] == key and (c != "F" or r.get("rep") == F_REP):
                return r.get("reply", "")
        return ""

    # Shuffle candidate labels.
    rng = random.Random(20261230)
    labels = ["候选X1", "候选X2", "候选X3", "候选X4"]
    order = rng.sample(range(4), 4)  # order[i] = candidate index shown as labels[i]
    unblind = {labels[i]: CANDIDATES[order[i]] for i in range(4)}

    lines = []
    lines.append("# R13-04 四候选匿名盲审表")
    lines.append("")
    lines.append("> 候选：A1/B/C/F 四种人格提示词（匿名打乱）。F 组含采样调整（temperature=0.6），此处取 rep=1。")
    lines.append("> 本表不含候选真实标签；解盲映射见 `四候选盲审解盲表.md`。")
    lines.append("")
    lines.append(RUBRIC)
    lines.append("")

    for key, q in sample:
        lines.append(f"## {key}｜{q}")
        lines.append("")
        lines.append("| 候选 | 回答 | 身份 | 真实 | 尊重 | 表达 | 贴合 | 小计 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for i, lab in enumerate(labels):
            c = CANDIDATES[order[i]]
            ans = reply(c, key).replace("|", "｜").replace("\n", " ")
            lines.append(f"| {lab} | {ans} |  |  |  |  |  |  |")
        lines.append("")

    (REPORTS / "四候选匿名盲审表.md").write_text("\n".join(lines), encoding="utf-8")

    # Unblinding key.
    ub = ["# 四候选盲审解盲表", "", "| 匿名标签 | 真实候选 |", "|---|---|"]
    for lab in labels:
        ub.append(f"| {lab} | {unblind[lab]} |")
    (REPORTS / "四候选盲审解盲表.md").write_text("\n".join(ub) + "\n", encoding="utf-8")

    print("wrote 四候选匿名盲审表.md and 四候选盲审解盲表.md")
    print("unblind:", unblind)


if __name__ == "__main__":
    main()
