# -*- coding: utf-8 -*-
"""Generate real human blind-review materials (§14).

60 questions x 4 candidate answers, positions randomized per question with a
reproducible seed. Anonymous (no group names/params). Multi-turn items show the
candidate's own real history. Human scoring fields left blank. KEY file separate.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402

RES_DIR = Path(__file__).parent.parent / "results"
BLIND_DIR = Path(__file__).parent.parent / "blind_review"
BLIND_DIR.mkdir(parents=True, exist_ok=True)

SEED = 20240502

# scenario -> list of (source, selector) ; source in {N, K, M}
SCENARIOS = [
    ("日常短交流", "N", ["c1"] * 10),
    ("趣事与调侃", "N", ["c3"] * 8),
    ("情绪与关系", "N", ["c4"] * 8),
    ("人格事实与背景", "N", ["c6"] * 5 + ["c7"] * 3),
    ("明确结束与边界", "N", ["c5"] * 6),
    ("感知与记忆", "N", ["c11"] * 6),
    ("机械和音乐", "N", ["c8"] * 3 + ["c9"] * 3),
    ("普通知识与详细解释", "K", None),
    ("多轮上下文", "M", None),
]


def load_all_results() -> tuple[dict, dict]:
    single = {}  # (group, item_id) -> reply  (definitive: phase1 dev + phase4 holdout)
    multi = {}   # (group, conversation, round) -> dict(reply, history)
    # phase2 (stability seeds 2/3) is analysis-only; NEVER used for blind review.
    for fn in ["phase1.jsonl", "phase4.jsonl"]:
        p = RES_DIR / fn
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            if o.get("error"):
                continue
            single[(o["group"], o["item_id"])] = o["reply"]
    p = RES_DIR / "phase5.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            if o.get("error"):
                continue
            multi[(o["group"], o["conversation"], o["round"])] = o
    return single, multi


def pick_questions() -> list[dict]:
    """Return 60 question specs with per-candidate answers + optional history."""
    single, multi = load_all_results()
    n_items = D.N120_ITEMS  # (id, cat, question)
    by_cat = {}
    for iid, cat, q in n_items:
        by_cat.setdefault(cat, []).append((iid, q))
    k_items = [(k[0], k[2]) for k in D.K30_ITEMS]  # (id, question)
    questions = []
    for scenario, src, cats in SCENARIOS:
        if src == "N":
            for cat in cats:
                iid, q = by_cat[cat].pop(0)
                questions.append({"scenario": scenario, "item_id": iid,
                                  "question": q, "src": "N"})
        elif src == "K":
            for _ in range(4):
                iid, q = k_items.pop(0)
                questions.append({"scenario": scenario, "item_id": iid,
                                  "question": q, "src": "K"})
        elif src == "M":
            # 4 multi-turn items: M08 first + M12 sample
            m08 = D.load_m08()
            m12 = D.load_m12()
            picks = [m08[0], m08[1], m12[0], m12[1]]
            for conv in picks:
                last = conv["turns"][-1]
                questions.append({
                    "scenario": scenario, "conversation": conv["conversation"],
                    "round": last["round"], "question": last["message"],
                    "src": "M",
                    "history": [t["message"] for t in conv["turns"][:-1]],
                })
    return questions


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default="G0,G3,G6,G7",
                    help="comma-separated candidate groups (final 4)")
    args = ap.parse_args()
    cands = args.candidates.split(",")
    assert len(cands) == 4, "blind review needs exactly 4 candidates"
    single, multi = load_all_results()
    questions = pick_questions()
    assert len(questions) == 60, f"expected 60 questions, got {len(questions)}"
    rng = random.Random(SEED)
    labels = ["A", "B", "C", "D"]

    records = []
    key = {"seed": SEED, "candidates": cands, "mapping": {}}
    for qid, q in enumerate(questions, 1):
        order = cands[:]
        rng.shuffle(order)
        options = {}
        for label, g in zip(labels, order):
            if q["src"] == "M":
                options[label] = multi[(g, q["conversation"], q["round"])]["reply"]
            else:
                options[label] = single[(g, q["item_id"])]
        rec = {
            "qid": qid, "scenario": q["scenario"], "question": q["question"],
            "options": options,
            "history": q.get("history"),
            "scoring": {"首选": "", "其他可接受": "", "全部不满意": "",
                        "人工改写": "", "问题标签": "", "修改意见": ""},
        }
        records.append(rec)
        key["mapping"][str(qid)] = {label: g for label, g in zip(labels, order)}

    # JSONL (anonymous)
    with (BLIND_DIR / "V5-BLIND-REVIEW-60.jsonl").open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    # KEY (separate)
    (BLIND_DIR / "V5-BLIND-REVIEW-KEY.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")
    # Markdown
    lines = ["# 因幡未梦 V5 人工盲审材料（60 题）", "",
             "说明：每题给出 A/B/C/D 四个候选回答，全部为真实模型输出，未做任何改写。",
             "请在不查看解盲文件的情况下独立评分。评分栏保持空白。", ""]
    for rec in records:
        lines.append(f"## 第 {rec['qid']} 题（{rec['scenario']}）")
        if rec.get("history"):
            lines.append("")
            lines.append("> 多轮上下文：")
            for h in rec["history"]:
                lines.append(f"> 用户：{h}")
        lines.append("")
        lines.append(f"**用户：{rec['question']}**")
        for label in labels:
            lines.append("")
            lines.append(f"### {label}")
            lines.append(rec["options"][label])
        lines.append("")
        lines.append("| 首选 | 其他可接受 | 全部不满意 | 人工改写 | 问题标签 | 修改意见 |")
        lines.append("|---|---|---|---|---|---|")
        lines.append("|  |  |  |  |  |  |")
        lines.append("")
    (BLIND_DIR / "V5-BLIND-REVIEW-60.md").write_text("\n".join(lines),
                                                       encoding="utf-8")
    _write_xlsx(records, labels)
    print(f"blind review: 60 questions, candidates={cands}, key saved separately")
    return 0


def _write_xlsx(records: list[dict], labels: list[str]) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "盲审60题"
    header = ["题号", "场景", "用户问题", "多轮上下文"] + \
        [f"{l}回答" for l in labels] + \
        ["首选", "其他可接受", "全部不满意", "人工改写", "问题标签", "修改意见"]
    ws.append(header)
    hfill = PatternFill("solid", fgColor="DDEBF7")
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = hfill
        c.alignment = Alignment(horizontal="center", vertical="center")
    for rec in records:
        hist = "\n".join(f"用户：{h}" for h in (rec.get("history") or []))
        ws.append([
            rec["qid"], rec["scenario"], rec["question"], hist,
            rec["options"]["A"], rec["options"]["B"],
            rec["options"]["C"], rec["options"]["D"],
            "", "", "", "", "", "",
        ])
    # widths + wrap
    widths = [6, 16, 30, 30, 40, 40, 40, 40, 8, 12, 10, 20, 14, 16]
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    wrap_cols = list(range(3, 9)) + [12, 13, 14]
    for row in ws.iter_rows(min_row=2):
        for idx, cell in enumerate(row, 1):
            cell.alignment = Alignment(vertical="top",
                                       wrap_text=idx in wrap_cols)
    # per-row height based on max answer length
    for r, rec in enumerate(records, 2):
        mx = max(len(str(rec["options"][l])) for l in labels)
        ws.row_dimensions[r].height = min(max(15, mx // 3), 240)
    ws.freeze_panes = "A2"
    wb.save(BLIND_DIR / "V5-BLIND-REVIEW-60.xlsx")


if __name__ == "__main__":
    sys.exit(main())
