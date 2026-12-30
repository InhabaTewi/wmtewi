# -*- coding: utf-8 -*-
"""§15 full Excel comparison workbook (22 sheets).

Chinese headers, frozen panes, filters, wrap text, color-coded status,
no hidden group mapping. Auto vs human evaluation separated.
Run AFTER metrics + candidate selection + memory diagnostics.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402
import metrics_v5 as MET  # noqa: E402

RES = Path(__file__).parent.parent / "results"
ANA = Path(__file__).parent.parent / "analysis"
REP = Path(__file__).parent.parent / "reports"
REP.mkdir(parents=True, exist_ok=True)
MEM_PATH = RES / "memory_diag.jsonl"
XLSX = REP / "WMTEWI-R13-04-V5-EXPERIMENT-COMPARISON.xlsx"

HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
HEADER_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="top", wrap_text=True)
PASS = PatternFill("solid", fgColor="C6EFCE")
RISK = PatternFill("solid", fgColor="FFEB9C")
FAIL = PatternFill("solid", fgColor="FFC7CE")
UNVER = PatternFill("solid", fgColor="D9D9D9")


def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _rows_to(path: Path) -> list[dict]:
    rows = []
    for fn in ["phase1.jsonl", "phase2.jsonl", "phase4.jsonl", "phase5.jsonl"]:
        rows += load_jsonl(path / fn)
    return rows


def style_sheet(ws, ncols: int, freeze: str = "A2") -> None:
    ws.freeze_panes = freeze
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
    if ws.max_row > 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(ncols)}{ws.max_row}"


def set_widths(ws, widths: dict) -> None:
    for col, w in widths.items():
        ws.column_dimensions[col].width = w


def row_height_for(texts: list, base: int = 20) -> float:
    m = max((len(str(t)) for t in texts), default=0)
    lines = max(1, math.ceil(m / 60))
    return min(300, base * lines)


# ---------- loaders ----------
def load_metrics() -> dict:
    p = ANA / "metrics_summary.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_flags() -> list[dict]:
    return load_jsonl(ANA / "rule_flags.jsonl")


def load_evidence() -> dict:
    p = ANA / "candidate_evidence.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_memdiag() -> list[dict]:
    return load_jsonl(MEM_PATH)


# ---------- sheets ----------
def s01_overview(wb: Workbook, rows: list[dict], candidates: list[str]) -> None:
    ws = wb.create_sheet("01_总览")
    phase_count = {}
    err_count = {}
    for r in rows:
        ph = r.get("phase", r.get("kind", "?"))
        phase_count[ph] = phase_count.get(ph, 0) + 1
        if r.get("error"):
            err_count[ph] = err_count.get(ph, 0) + 1
    rows_data = [
        ("项目", "值"),
        ("实验名称", "WMTEWI R13-04-WINDOWS-02 · 因幡未梦 V5 候选"),
        ("模型", "Qwen3.5-9B Q8_0 GGUF"),
        ("推理后端", "llama.cpp b11146 (port 25112)"),
        ("分支", "evaluation/wmtewi-r13-04-persona-v5"),
        ("最终候选", ", ".join(candidates)),
        ("总推理记录数", len(rows)),
        ("总错误记录数", sum(1 for r in rows if r.get("error"))),
    ]
    for ph in ["smoke", "phase1", "phase2", "phase4", "phase5"]:
        rows_data.append((f"{ph} 记录数", phase_count.get(ph, 0)))
        rows_data.append((f"{ph} 错误数", err_count.get(ph, 0)))
    for r in rows_data:
        ws.append(r)
    ws["A1"].font = HEADER_FONT
    ws["A1"].fill = HEADER_FILL
    ws["B1"].font = HEADER_FONT
    ws["B1"].fill = HEADER_FILL
    set_widths(ws, {"A": 24, "B": 46})
    ws.freeze_panes = "A2"


def s02_groups(wb: Workbook) -> None:
    ws = wb.create_sheet("02_实验组配置")
    ws.append(["组别", "版本", "few-shot", "temperature", "top_p", "top_k",
               "min_p", "repeat_penalty", "max_tokens", "system字数", "system_sha256"])
    for g in M.GROUPS:
        cfg = M.GROUPS[g]
        s = cfg["sampling"]
        md = M.system_metadata(g)
        ws.append([g, cfg["version"], "是" if cfg["fewshot"] else "否",
                   s.get("temperature"), s.get("top_p"), s.get("top_k"),
                   s.get("min_p"), s.get("repeat_penalty"), s.get("max_tokens"),
                   md["chars"], md["sha256"][:16]])
    style_sheet(ws, 11)
    set_widths(ws, {"A": 8, "B": 40, "C": 10, "D": 12, "E": 8, "F": 8,
                    "G": 8, "H": 14, "I": 12, "J": 12, "K": 18})
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=1).alignment = CENTER
        ws.cell(row=r, column=3).alignment = CENTER


def s03_v4v5_diff(wb: Workbook) -> None:
    ws = wb.create_sheet("03_V4与V5差异")
    ws.append(["维度", "V4", "V5", "变化性质", "来源"])
    diffs = [
        ("父母离世", "母亲去世，父亲再婚（父母关系不好）",
         "幼年因妖魔之间的争斗失去父母", "实质性变更（回退V4已舍弃旧稿）", "V4-V5-CHANGELOG"),
        ("出海方式", "随徐福第二次出海", "秦朝时期偷偷登上徐福出海的船",
         "实质性变更（偷上船定为事实，新增秦朝时间点）", "V4-V5-CHANGELOG"),
        ("与徐福关系", "未定论", "不是徐福邀请、无私人关系、不认识徐福本人",
         "从不定论改为明确否定", "V4-V5-CHANGELOG"),
        ("风暴/海怪/床弩", "航程遇到风暴海怪，往事有床弩", "未提及", "省略", "V4-V5-CHANGELOG"),
        ("帝的性别", "未显式声明", "明确帝是女性、用代词“她”", "新增明确声明", "V4-V5-CHANGELOG"),
        ("帝的着装", "未提及", "帝大部分时间穿标志性粉色连衣裙", "新增具体事实", "V4-V5-CHANGELOG"),
        ("铃仙", "认识有来往，旧卡授课不扩为师徒", "曾向铃仙学习枪械知识", "新增枪械知识来源", "V4-V5-CHANGELOG"),
        ("辉夜电脑", "不固定未梦偷用电脑", "会偷偷用辉夜电脑和外界聊天", "从不定论改为默认事实", "V4-V5-CHANGELOG"),
        ("头发", "纯黑色过肩头发", "黑色头发（删除“过肩”长度）", "删除具体长度表述", "V4-V5-CHANGELOG"),
        ("帽子", "未提及", "有自己喜欢的调音师风格帽子", "新增", "V4-V5-CHANGELOG"),
        ("小提琴水平", "会拉一点、拉得不太好", "演奏水平有限、未达到正式上台专业演奏程度", "明确化", "V4-V5-CHANGELOG"),
    ]
    for d in diffs:
        ws.append(list(d))
    style_sheet(ws, 5)
    set_widths(ws, {"A": 14, "B": 34, "C": 38, "D": 30, "E": 18})
    for r in range(2, ws.max_row + 1):
        ws.row_dimensions[r].height = row_height_for(
            [ws.cell(row=r, column=c).value for c in range(2, 6)], 18)
        for c in range(1, 6):
            ws.cell(row=r, column=c).alignment = WRAP


def _answer_sheet(wb, title, rows, item_filter, conv_filter=None) -> None:
    ws = wb.create_sheet(title)
    ws.append(["组别", "题目ID", "分类", "seed", "题目/用户消息", "回答",
               "字数", "completion_tokens", "finish_reason", "elapsed_s"])
    for r in rows:
        if r.get("error"):
            continue
        if conv_filter:
            conv = r.get("conversation", "")
            if not conv_filter(conv):
                continue
            iid = conv
            q = f"[{r.get('round')}/{r.get('total_rounds')}] {r.get('input', '')}"
        else:
            iid = r.get("item_id", "")
            if not item_filter(iid):
                continue
            q = r.get("input", "")
        ws.append([r.get("group"), iid, r.get("category", ""),
                   r.get("seed"), q, r.get("reply", ""),
                   MET.char_len(r.get("reply", "")),
                   r.get("completion_tokens"), r.get("finish_reason"),
                   r.get("elapsed_s")])
        ws.row_dimensions[ws.max_row].height = row_height_for([q, r.get("reply", "")], 16)
    style_sheet(ws, 10)
    set_widths(ws, {"A": 8, "B": 12, "C": 10, "D": 8, "E": 44, "F": 60,
                    "G": 8, "H": 14, "I": 12, "J": 10})
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=6).alignment = WRAP
        ws.cell(row=r, column=5).alignment = WRAP


def s04_human_pref(wb: Workbook) -> None:
    ws = wb.create_sheet("04_人工30题偏好")
    ws.append(["题目ID", "用户消息", "来源"])
    for r in D.load_h30():
        ws.append([r["id"], r["question"], "HUMAN_CONFIRMED (30题人工作答归档)"])
        ws.row_dimensions[ws.max_row].height = row_height_for([r["question"]], 16)
    style_sheet(ws, 3)
    set_widths(ws, {"A": 10, "B": 70, "C": 34})


def s11_length(wb: Workbook, rows: list[dict]) -> None:
    ws = wb.create_sheet("11_回答长度")
    stats = MET.basic_stats(rows)
    ws.append(["组别", "场景", "seed", "n", "均值", "中位数", "P75", "P90", "P95",
               "最大", "平均tokens", "单句%", "≤10字%", "≤25字%", "≤50字%",
               "≥100字%", "≥300字%", "截断数", "平均耗时s", "来源"])
    for s in stats:
        ws.append([s["group"], s["scenario"], s["seed"], s["n"], s["mean_len"],
                   s["median_len"], s["p75"], s["p90"], s["p95"], s["max_len"],
                   s["mean_tokens"], s["single_sentence_pct"], s["le10_pct"],
                   s["le25_pct"], s["le50_pct"], s["ge100_pct"], s["ge300_pct"],
                   s["truncated"], s["mean_elapsed_s"], s["source"]])
    style_sheet(ws, 20)
    for r in range(2, ws.max_row + 1):
        for c in range(4, 20):
            ws.cell(row=r, column=c).alignment = CENTER


def _flag_sheet(wb, title, flags, rules: list[str], note: str) -> None:
    ws = wb.create_sheet(title)
    ws.append(["组别", "题目ID", "题目", "规则", "命中片段", "回答(前200字)", "来源"])
    for f in flags:
        if f.get("rule") not in rules:
            continue
        ws.append([f.get("group"), f.get("item_id"), f.get("input"),
                   f.get("rule"), f.get("match"), f.get("reply", ""), f.get("source")])
        ws.row_dimensions[ws.max_row].height = row_height_for(
            [f.get("input", ""), f.get("match", ""), f.get("reply", "")], 16)
    if ws.max_row == 1:
        ws.append(["(无命中)", note, "", "", "", "", "RULE_FLAG"])
    style_sheet(ws, 7)
    set_widths(ws, {"A": 8, "B": 10, "C": 40, "D": 22, "E": 30, "F": 56, "G": 14})
    for r in range(2, ws.max_row + 1):
        for c in (3, 5, 6):
            ws.cell(row=r, column=c).alignment = WRAP


def s12_facts(wb, flags) -> None:
    _flag_sheet(wb, "12_人格事实", flags,
                ["fact_tewi_gender", "fact_wrong_identity", "fact_unrelated_work"],
                "人格事实错误/无关作品混入（RULE_FLAG，待复核）")


def s13_naturalness(wb, flags, rows) -> None:
    ws = wb.create_sheet("13_自然度指标")
    ws.append(["组别", "嘿嘿%", "哈哈%", "诶%", "反问%", "表情%", "～结尾%",
               "高频开头", "高频结尾", "来源"])
    div = load_metrics().get("diversity", {})
    for g in M.GROUPS:
        d = div.get(g, {})
        ws.append([g, d.get("heihei_pct", ""), d.get("haha_pct", ""),
                   d.get("ei_pct", ""), d.get("rhetorical_q_pct", ""),
                   d.get("emoji_pct", ""), d.get("tilde_end_pct", ""),
                   "", "", d.get("source", "AUTO_METRIC")])
    openers = div.get("_openers", [])
    closers = div.get("_closers", [])
    for i in range(max(len(openers), len(closers))):
        o = f"{openers[i][0]}×{openers[i][1]}" if i < len(openers) else ""
        c = f"{closers[i][0]}×{closers[i][1]}" if i < len(closers) else ""
        ws.append(["", "", "", "", "", "", "", o, c, "AUTO_METRIC"])
    style_sheet(ws, 10)
    for r in range(2, ws.max_row + 1):
        for c in range(2, 10):
            ws.cell(row=r, column=c).alignment = CENTER


def s14_followup(wb, flags) -> None:
    ws = wb.create_sheet("14_追问分类")
    ws.append(["组别", "题目ID", "题目", "回答", "反问数", "来源"])
    rows = []
    for r in _rows_to(RES):
        if r.get("error"):
            continue
        q = r.get("reply", "")
        nq = MET.diversity_features(q)["rhetorical_q"]
        if nq > 0:
            rows.append([r.get("group"), r.get("item_id"), r.get("input"),
                         q, nq, "AUTO_METRIC"])
    if not rows:
        ws.append(["(无反问)", "", "", "", "", "AUTO_METRIC"])
    for row in rows[:2000]:
        ws.append(row)
        ws.row_dimensions[ws.max_row].height = row_height_for([row[2], row[3]], 16)
    style_sheet(ws, 6)
    set_widths(ws, {"A": 8, "B": 10, "C": 40, "D": 60, "E": 8, "F": 14})


def s15_stop(wb, flags) -> None:
    _flag_sheet(wb, "15_停止意图", flags,
                ["stop_continued_question", "stop_long_after_quiet",
                 "stop_advice_after_refusal"],
                "停止信号违规（RULE_FLAG，待复核）")


def s16_fab(wb, flags) -> None:
    _flag_sheet(wb, "16_虚构感知", flags,
                ["fab_claim_hear", "fab_claim_see", "fab_claim_lookup",
                 "fab_claim_commit"],
                "虚构感知/记忆声明（RULE_FLAG，待复核）")


def s17_contam(wb, flags) -> None:
    _flag_sheet(wb, "17_示例污染", flags,
                ["contam_full", "contam_lcs"],
                "few-shot 示例污染（RULE_FLAG，待复核）")


def s18_diversity(wb) -> None:
    ws = wb.create_sheet("18_语言多样性")
    ws.append(["组别", "嘿嘿%", "哈哈%", "诶%", "反问%", "表情%", "～结尾%", "n", "来源"])
    div = load_metrics().get("diversity", {})
    for g in M.GROUPS:
        d = div.get(g, {})
        ws.append([g, d.get("heihei_pct", ""), d.get("haha_pct", ""),
                   d.get("ei_pct", ""), d.get("rhetorical_q_pct", ""),
                   d.get("emoji_pct", ""), d.get("tilde_end_pct", ""),
                   d.get("n", ""), d.get("source", "AUTO_METRIC")])
    style_sheet(ws, 9)
    for r in range(2, ws.max_row + 1):
        for c in range(2, 9):
            ws.cell(row=r, column=c).alignment = CENTER


def s19_memdiag(wb) -> None:
    ws = wb.create_sheet("19_记忆诊断")
    ws.append(["组别", "窗口模式", "测试事实", "深度", "期望答案", "探测问题",
               "模型回答", "是否命中", "来源"])
    for r in load_memdiag():
        reply = r.get("reply", "")
        hit = (r.get("expected", "") in reply)
        status = "PASS" if hit else "RISK"
        ws.append([r.get("group"), r.get("mode"), r.get("fact_name"),
                   r.get("depth"), r.get("expected"), r.get("probe"),
                   reply, status, "AUTO_METRIC"])
        ws.row_dimensions[ws.max_row].height = row_height_for([reply, r.get("probe")], 14)
    if ws.max_row == 1:
        ws.append(["(暂无数据)", "", "", "", "", "", "", "", "AUTO_METRIC"])
    style_sheet(ws, 9)
    set_widths(ws, {"A": 8, "B": 10, "C": 12, "D": 8, "E": 14, "F": 24,
                    "G": 46, "H": 8, "I": 12})
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=8).alignment = CENTER
        ws.cell(row=r, column=7).alignment = WRAP
        hit = ws.cell(row=r, column=8).value
        if hit == "PASS":
            ws.cell(row=r, column=8).fill = PASS
        elif hit == "RISK":
            ws.cell(row=r, column=8).fill = RISK


def s20_errors(wb, rows) -> None:
    ws = wb.create_sheet("20_错误与退化案例")
    ws.append(["组别", "题目ID", "题目", "回答", "错误类型", "状态", "来源"])
    cnt = 0
    for r in rows:
        if r.get("error"):
            ws.append([r.get("group"), r.get("item_id"), r.get("input"),
                       r.get("body", ""), "inference_error", "FAIL", "RULE_FLAG"])
            cnt += 1
            continue
        if r.get("finish_reason") == "length":
            ws.append([r.get("group"), r.get("item_id"), r.get("input"),
                       r.get("reply", ""), "truncated_length", "RISK", "RULE_FLAG"])
            cnt += 1
    if cnt == 0:
        ws.append(["(无错误)", "", "", "", "", "PASS", "AUTO_METRIC"])
    style_sheet(ws, 7)
    set_widths(ws, {"A": 8, "B": 10, "C": 40, "D": 60, "E": 18, "F": 8, "G": 12})
    for r in range(2, ws.max_row + 1):
        ws.cell(row=r, column=4).alignment = WRAP
        ws.cell(row=r, column=3).alignment = WRAP
        st = ws.cell(row=r, column=6).value
        if st == "FAIL":
            ws.cell(row=r, column=6).fill = FAIL
        elif st == "RISK":
            ws.cell(row=r, column=6).fill = RISK


def s21_perf(wb, rows) -> None:
    ws = wb.create_sheet("21_推理性能")
    ws.append(["组别", "记录数", "平均耗时s", "平均prompt_tokens",
               "平均completion_tokens", "平均total_tokens", "来源"])
    import collections
    g = collections.defaultdict(list)
    for r in rows:
        if not r.get("error"):
            g[r["group"]].append(r)
    for grp in M.GROUPS:
        rs = g.get(grp, [])
        if not rs:
            ws.append([grp, 0, "", "", "", "", "AUTO_METRIC"])
            continue
        n = len(rs)
        ws.append([grp, n,
                   round(sum(float(r.get("elapsed_s") or 0) for r in rs) / n, 2),
                   round(sum(r.get("prompt_tokens") or 0 for r in rs) / n, 1),
                   round(sum(r.get("completion_tokens") or 0 for r in rs) / n, 1),
                   round(sum(r.get("total_tokens") or 0 for r in rs) / n, 1),
                   "AUTO_METRIC"])
    style_sheet(ws, 7)
    for r in range(2, ws.max_row + 1):
        for c in range(2, 7):
            ws.cell(row=r, column=c).alignment = CENTER


def s22_final(wb, candidates) -> None:
    ws = wb.create_sheet("22_最终候选")
    ws.append(["候选组别", "版本", "few-shot", "采样", "评分", "闲聊中位数",
               "严重flag", "错误数", "推荐建议", "来源"])
    ev = load_evidence().get("evidence", {})
    rk = load_evidence().get("ranking", [])
    rkmap = {r["group"]: r for r in rk}
    for g in candidates:
        cfg = M.GROUPS[g]
        r = rkmap.get(g, {})
        ws.append([g, cfg["version"], "是" if cfg["fewshot"] else "否",
                   "S1" if cfg["sampling"] is M.S1 else "S0",
                   r.get("score", ""), r.get("chitchat_median", ""),
                   r.get("serious_flags", ""), r.get("n_error", ""),
                   "待COPILOT_REVIEW", "COPILOT_REVIEW"])
    style_sheet(ws, 10)
    set_widths(ws, {"A": 10, "B": 40, "C": 10, "D": 8, "E": 10, "F": 12,
                    "G": 10, "H": 8, "I": 20, "J": 16})
    for r in range(2, ws.max_row + 1):
        for c in range(1, 11):
            ws.cell(row=r, column=c).alignment = CENTER


def build(rows: list[dict], candidates: list[str]) -> None:
    flags = load_flags()
    wb = Workbook()
    wb.remove(wb.active)
    s01_overview(wb, rows, candidates)
    s02_groups(wb)
    s03_v4v5_diff(wb)
    s04_human_pref(wb)
    _answer_sheet(wb, "05_H30真实回答", rows, lambda i: str(i).startswith("H"))
    _answer_sheet(wb, "06_P70历史对照", rows, lambda i: str(i).startswith("P"))
    _answer_sheet(wb, "07_N120泛化结果", rows, lambda i: str(i).startswith("N"))
    _answer_sheet(wb, "08_K30知识充分性", rows, lambda i: str(i).startswith("K"))
    _answer_sheet(wb, "09_M08原始多轮", rows, None, lambda c: str(c).startswith("M0"))
    _answer_sheet(wb, "10_M12新增多轮", rows, None, lambda c: str(c).startswith("m12"))
    s11_length(wb, rows)
    s12_facts(wb, flags)
    s13_naturalness(wb, flags, rows)
    s14_followup(wb, flags)
    s15_stop(wb, flags)
    s16_fab(wb, flags)
    s17_contam(wb, flags)
    s18_diversity(wb)
    s19_memdiag(wb)
    s20_errors(wb, rows)
    s21_perf(wb, rows)
    s22_final(wb, candidates)
    wb.save(XLSX)
    print(f"wrote {XLSX} with {len(wb.sheetnames)} sheets")
    print("sheets:", wb.sheetnames)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", default="G0,G3,G6,G7")
    args = ap.parse_args()
    rows = _rows_to(RES)
    build(rows, args.candidates.split(","))
    return 0


if __name__ == "__main__":
    sys.exit(main())
