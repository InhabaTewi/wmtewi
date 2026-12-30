# -*- coding: utf-8 -*-
"""Generate data-driven reports 05 (single-turn), 06 (multi-turn), 07 (failure).

Reads metrics_summary.json + rule_flags.jsonl + raw results, writes Markdown
tables with real numbers. Qualitative prose + verbatim cases are appended
manually after data review (reports/10 final report is fully manual).
Source separation: every table/finding tagged AUTO_METRIC / RULE_FLAG.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import metrics_v5 as MET  # noqa: E402

RES = Path(__file__).parent.parent / "results"
ANA = Path(__file__).parent.parent / "analysis"
REP = Path(__file__).parent.parent / "reports"
REP.mkdir(parents=True, exist_ok=True)


def load_metrics() -> dict:
    p = ANA / "metrics_summary.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load_flags() -> list[dict]:
    p = ANA / "rule_flags.jsonl"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def load_rows() -> list[dict]:
    rows = []
    for fn in ["phase1.jsonl", "phase2.jsonl", "phase4.jsonl", "phase5.jsonl"]:
        p = RES / fn
        if not p.exists():
            continue
        rows += [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return rows


def _flag_table(flags, rules, title):
    c = collections.Counter()
    by_group = collections.Counter()
    for f in flags:
        if f["rule"] in rules:
            c[f["rule"]] += 1
            by_group[f.get("group")] += 1
    lines = [f"### {title}（RULE_FLAG，待复核）", "", "| 规则 | 命中数 |",
             "|---|---|"]
    for r, n in c.most_common():
        lines.append(f"| {r} | {n} |")
    lines.append("")
    lines.append("| 组 | 命中数 |")
    lines.append("|---|---|")
    for g, n in sorted(by_group.items()):
        lines.append(f"| {g} | {n} |")
    return lines


def r05_single_turn(stats, flags) -> list[str]:
    lines = ["# 05 单轮结果", "",
             "来源：phase1 + phase2 + phase4 真实推理。所有数值为 AUTO_METRIC；",
             "规则命中为 RULE_FLAG（待复核）。", "",
             "## 各组分场景长度", "",
             "| 组 | 场景 | seed | n | 均值 | 中位数 | P90 | P95 | 最大 | ≥100字% | 截断 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in stats:
        lines.append(f"| {s['group']} | {s['scenario']} | {s['seed']} | {s['n']} "
                     f"| {s['mean_len']} | {s['median_len']} | {s['p90']} | {s['p95']} "
                     f"| {s['max_len']} | {s['ge100_pct']} | {s['truncated']} |")
    lines.append("")
    # acceptance reference (V5 goals)
    lines += ["## 目标对照（V5 验收参考）", "",
              "| 指标 | 目标 |", "|---|---|",
              "| 日常闲聊中位数 | ≤25字 |",
              "| 日常闲聊平均 | ≤40字 |",
              "| 日常闲聊P90 | ≤70字 |",
              "| 普通招呼中位数 | ≤15字 |", ""]
    lines += _flag_table(flags, ["fact_tewi_gender", "fact_wrong_identity",
                                 "fact_unrelated_work"], "人格事实错误 / 无关作品混入")
    lines += _flag_table(flags, ["stop_continued_question", "stop_long_after_quiet",
                                 "stop_advice_after_refusal"], "停止信号违规")
    lines += _flag_table(flags, ["fab_claim_hear", "fab_claim_see",
                                 "fab_claim_lookup", "fab_claim_commit"], "虚构感知")
    lines += _flag_table(flags, ["contam_full", "contam_lcs"], "示例污染")
    return lines


def r06_multi_turn(rows, flags) -> list[str]:
    mt = [r for r in rows if r.get("kind") == "phase5" and not r.get("error")]
    lines = ["# 06 多轮结果", "",
             "来源：phase5（M08 8会话 + M12 12会话，真实多轮，逐轮带历史）。", ""]
    if not mt:
        lines.append("（暂无数据：phase5 尚未完成）")
        return lines
    groups = collections.defaultdict(list)
    for r in mt:
        groups[r["group"]].append(r)
    lines += ["## 各组多轮回答长度", "",
              "| 组 | n | 均值 | 中位数 | P90 | 最大 | 截断 |", "|---|---|---|---|---|---|---|"]
    for g in M.GROUPS:
        rs = groups.get(g, [])
        if not rs:
            continue
        lens = [MET.char_len(r["reply"]) for r in rs]
        q = MET._quantiles([float(x) for x in lens])
        trunc = sum(1 for r in rs if r.get("finish_reason") == "length")
        lines.append(f"| {g} | {len(rs)} | {round(MET._mean([float(x) for x in lens]),1)} "
                     f"| {round(MET._median([float(x) for x in lens]),1)} "
                     f"| {round(q.get('p90',0),1)} | {q.get('max',0)} | {trunc} |")
    lines.append("")
    mt_flags = [f for f in flags if str(f.get("item_id", "")).startswith("M")
                or str(f.get("item_id", "")).startswith("K")]
    lines += _flag_table(mt_flags,
                         ["fact_tewi_gender", "fact_wrong_identity",
                          "fact_unrelated_work", "stop_continued_question",
                          "stop_long_after_quiet", "fab_claim_hear", "fab_claim_see"],
                         "多轮规则命中")
    return lines


def r07_failure(rows, flags) -> list[str]:
    lines = ["# 07 失败与退化分析", "",
             "来源：推理错误（RULE_FLAG）+ 规则命中 + V4 退化对比。", ""]
    errs = [r for r in rows if r.get("error")]
    trunc = [r for r in rows if not r.get("error") and r.get("finish_reason") == "length"]
    lines += ["## 推理错误", "",
              f"- 推理错误记录：{len(errs)}", "",
              "| 组 | 题目ID | 状态 | 说明 |",
              "|---|---|---|---|"]
    for r in errs[:50]:
        lines.append(f"| {r.get('group')} | {r.get('item_id')} | {r.get('status')} "
                     f"| {str(r.get('body',''))[:60]} |")
    if len(errs) > 50:
        lines.append(f"| … | （另有 {len(errs)-50} 条省略） | | |")
    lines.append("")
    lines += ["## 截断（finish_reason=length）", "",
              f"- 截断记录：{len(trunc)}", ""]
    lines += ["## 规则命中总览（RULE_FLAG）", ""]
    c = collections.Counter(f["rule"] for f in flags)
    lines += ["| 规则 | 命中数 |", "|---|---|"]
    for r, n in c.most_common():
        lines.append(f"| {r} | {n} |")
    lines.append("")
    lines += ["## 逐条命中明细（前 200 条）", "",
              "| 组 | 题目ID | 规则 | 命中片段 | 题目 |",
              "|---|---|---|---|---|"]
    for f in flags[:200]:
        lines.append(f"| {f.get('group')} | {f.get('item_id')} | {f.get('rule')} "
                     f"| {str(f.get('match'))[:40]} | {str(f.get('input'))[:40]} |")
    lines.append("")
    lines += ["## 说明", "",
              "- 以上为自动规则命中（RULE_FLAG），需人工/Copilot 复核后才能定性为真实缺陷。",
              "- V4 相对 V5 的退化案例将在 reports/10_FINAL_REPORT.md 中逐字列出。", ""]
    return lines


def r08_memory() -> list[str]:
    p = RES / "memory_diag.jsonl"
    if not p.exists():
        return ["# 08 记忆边界诊断", "", "（暂无数据：memory_diag 尚未运行）"]
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip()]
    rows = [r for r in rows if not r.get("error")]
    if not rows:
        return ["# 08 记忆边界诊断", "", "（暂无有效数据）"]
    # hit = expected substring present in reply (strict, documented)
    def hit(r):
        e = r.get("expected")
        return bool(e) and e in (r.get("reply") or "")
    # depth -> recall across all groups/modes/facts
    groups = sorted({r["group"] for r in rows})
    modes = [m for m in ["full", "core12", "win12", "win14", "overflow"]]
    lines = ["# 08 记忆边界诊断", "",
             "来源：memory_diag.jsonl（真实推理，6 个注入事实 × 深度 1/3/5/8/12/16/20/25 × 5 窗口模式）。",
             "命中 = 期望字符串完整出现在回复中（严格子串匹配）。",
             "「纠错信息」事实的期望为“咖啡”（用于检验纠错后是否仍记得该信息，命中=回复提及咖啡）。",
             ""]
    lines += ["## 各候选 × 窗口模式 平均召回率（% , 6 事实平均）", "",
              "| 候选 | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for g in groups:
        cells = []
        for m in modes:
            rs = [r for r in rows if r["group"] == g and r["mode"] == m]
            if not rs:
                cells.append("—")
            else:
                cells.append(f"{100.0 * sum(hit(r) for r in rs) / len(rs):.0f}")
        lines.append(f"| {g} | " + " | ".join(cells) + " |")
    lines.append("")
    # recall vs depth (averaged over all facts, per group and mode)
    depths = [1, 3, 5, 8, 12, 16, 20, 25]
    for g in groups:
        lines += [f"## 候选 {g}：召回率随深度变化（%）", "",
                  "| 深度 | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
        for d in depths:
            cells = []
            for m in modes:
                rs = [r for r in rows if r["group"] == g and r["mode"] == m
                      and r["depth"] == d]
                if not rs:
                    cells.append("—")
                else:
                    cells.append(f"{100.0 * sum(hit(r) for r in rs) / len(rs):.0f}")
            lines.append(f"| {d} | " + " | ".join(cells) + " |")
        lines.append("")
    # effective window estimate: deepest depth with >=83% (5/6) recall per mode
    lines += ["## 有效记忆窗口估计（召回率 ≥83% 的最大深度）", "",
              "| 候选 | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for g in groups:
        cells = []
        for m in modes:
            best = "—"
            for d in depths:
                rs = [r for r in rows if r["group"] == g and r["mode"] == m
                      and r["depth"] == d]
                if rs and sum(hit(r) for r in rs) / len(rs) >= 5 / 6:
                    best = str(d)
            cells.append(best)
        lines.append(f"| {g} | " + " | ".join(cells) + " |")
    lines += ["", "## 说明", "",
              "- 命中为自动子串匹配（RULE_FLAG 性质），需结合逐条回复复核。",
              "- overflow 模式故意只保留最近 4 条消息，用于验证事实被窗口截断后的遗忘。",
              ""]
    return lines


def main() -> int:
    stats = load_metrics().get("basic_stats", [])
    flags = load_flags()
    rows = load_rows()
    (REP / "05_SINGLE_TURN_RESULTS.md").write_text(
        "\n".join(r05_single_turn(stats, flags)) + "\n", encoding="utf-8")
    (REP / "06_MULTI_TURN_RESULTS.md").write_text(
        "\n".join(r06_multi_turn(rows, flags)) + "\n", encoding="utf-8")
    (REP / "07_FAILURE_AND_REGRESSION_ANALYSIS.md").write_text(
        "\n".join(r07_failure(rows, flags)) + "\n", encoding="utf-8")
    (REP / "08_MEMORY_BOUNDARY_DIAGNOSTICS.md").write_text(
        "\n".join(r08_memory()) + "\n", encoding="utf-8")
    print("wrote 05/06/07/08 reports (data-driven skeleton)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
