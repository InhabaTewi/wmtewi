# -*- coding: utf-8 -*-
"""Build the R13-04 Excel comparison workbook (3 sheets).

Sheet 1 逐题对照: 189 rows (129 + 60) x [key, kind, input, A0, A1, B, C,
                 D_1, D_2, D_3, E_1, E_2, E_3, F_1, F_2, F_3] full replies.
Sheet 2 指标明细: one row per record (A0 + all groups) with all auto-metrics.
Sheet 3 指标汇总: one row per group with aggregated metrics.
"""
from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import materials as M
from metrics import auto_metrics, load_group_records, summarize

HERE = Path(__file__).parent
RES = HERE / "results"
OUT = RES / "对照表.xlsx"

METRIC_KEYS = [
    "len_chars", "heihei", "stage_directions", "pronoun_ta", "pronoun_ta_di",
    "fabrication", "d2_fabrication", "followup_after_stop", "q_count",
    "sudden_ask", "half_baked", "luck_half", "run_diao",
]
HEADER_FILL = PatternFill("solid", fgColor="FFD9E1F2")
HEADER_FONT = Font(bold=True)
WRAP = Alignment(wrap_text=True, vertical="top")


def style_header(ws, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT


def main():
    items = M.load_129()  # [{id, question}]
    gen = [{"id": k, "question": q} for k, q in M.GEN60]
    all_items = items + gen

    groups = ["A0", "A1", "B", "C", "D", "E", "F"]
    data = {g: load_group_records(g) for g in groups}
    by_key = {}
    for g in groups:
        for r in data[g]:
            by_key.setdefault((r["key"], r.get("kind", "129")), {}).setdefault(g, []).append(r)

    wb = Workbook()

    # ---- Sheet 1: per-item comparison ----
    ws = wb.active
    ws.title = "逐题对照"
    cols = ["key", "kind", "input"]
    for g in groups:
        nrep = 3 if g in ("D", "E", "F") else 1
        cols += [g] if nrep == 1 else [f"{g}_{i}" for i in range(1, nrep + 1)]
    ws.append(cols)
    style_header(ws, len(cols))
    for it in all_items:
        row = [it["id"], "129" if it["id"] in {x["id"] for x in items} else "gen60", it["question"]]
        for g in groups:
            recs = by_key.get((it["id"], "129" if row[1] == "129" else "gen60"), {}).get(g, [])
            nrep = 3 if g in ("D", "E", "F") else 1
            for i in range(nrep):
                row.append(recs[i]["reply"] if i < len(recs) else "")
        ws.append(row)
    ws.column_dimensions["A"].width = 10
    ws.column_dimensions["B"].width = 8
    ws.column_dimensions["C"].width = 40
    for c in range(4, len(cols) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 45
    for r in ws.iter_rows(min_row=2, max_row=ws.max_row, min_col=4):
        for cell in r:
            cell.alignment = WRAP
    ws.freeze_panes = "D2"

    # ---- Sheet 2: per-record metrics ----
    ws2 = wb.create_sheet("指标明细")
    ws2.append(["group", "key", "kind", "rep", "input", "completion_tokens"] + METRIC_KEYS + ["reply"])
    style_header(ws2, 7 + len(METRIC_KEYS) + 1)
    for g in groups:
        for r in data[g]:
            m = auto_metrics(r.get("reply", ""), r.get("key", ""))
            ws2.append([
                g, r["key"], r.get("kind", "129"), r.get("rep", 1), r.get("input", ""),
                r.get("completion_tokens"),
            ] + [m[k] for k in METRIC_KEYS] + [r.get("reply", "")])
    for c in range(1, 8 + len(METRIC_KEYS)):
        ws2.column_dimensions[get_column_letter(c)].width = 14
    ws2.column_dimensions[get_column_letter(5)].width = 40
    ws2.column_dimensions[get_column_letter(7 + len(METRIC_KEYS) + 1)].width = 60
    for cell in ws2[get_column_letter(7 + len(METRIC_KEYS) + 1)]:
        cell.alignment = WRAP
    ws2.freeze_panes = "A2"

    # ---- Sheet 3: summary ----
    ws3 = wb.create_sheet("指标汇总")
    summary = [summarize(g, data[g]) for g in groups if data[g]]
    agg_keys = list(summary[0]["metrics"].keys())
    ws3.append(["group", "n"] + agg_keys)
    style_header(ws3, 2 + len(agg_keys))
    for s in summary:
        ws3.append([s["group"], s["n"]] + [s["metrics"][k] for k in agg_keys])
    ws3.freeze_panes = "B2"

    wb.save(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
