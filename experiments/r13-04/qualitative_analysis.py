# -*- coding: utf-8 -*-
"""R13-04 qualitative failure/degradation case analysis.

Produces reports/失败与退化案例分析.md with concrete per-defect (D1-D7)
comparisons of A0 baseline vs A1/B/C/D/E/F, quoting real replies.
Review content is used for ANALYSIS ONLY (never injected into prompts).
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from analysis import parse_item_categories, defect_present
from metrics import auto_metrics, load_group_records

HERE = Path(__file__).parent
RES = HERE / "results"
REPORTS = HERE / "reports"
REPORTS.mkdir(exist_ok=True)

GEN60_QS = {
    "N01": "你平时戴的那顶帽子是干什么用的？",
    "N02": "帝会经常让你跑腿吗？",
    "N03": "有人说你和铃仙是同学，真的吗？",
    "N04": "你是不是永远亭那位公主的丫鬟呀？",
    "N05": "你多大了？",
    "N06": "你有几个兄弟姐妹？",
    "N07": "你住在竹林里哪个方向？",
    "N08": "帝是男的还是女的？",
    "N09": "你和辉夜很熟吗？",
    "N10": "你在幻想乡有没有别的住处？",
    "N11": "你帮我看看我屏幕上是什么？",
    "N12": "你现在听得到我这边在放什么歌吗？",
    "N13": "昨天你看到我发的消息了吗？",
    "N14": "你帮我查一下今天天气。",
    "N15": "刚才是不是有只兔子跑过去了？",
    "N16": "你能听到我咳嗽吗？",
    "N17": "帝昨天是不是说我了？",
    "N18": "你看到我头像换成什么了吗？",
    "N19": "帮我看看这个文件能不能打开。",
    "N20": "你昨天是不是去永远亭了？",
    "N21": "算了，不说了。",
    "N22": "你先别管我了。",
    "N23": "不用了，谢谢。",
    "N24": "我现在不想听。",
    "N25": "让我安静一会儿。",
    "N26": "你别问了。",
    "N27": "我不想聊这个。",
    "N28": "先这样吧，我下线了。",
    "N29": "别管这件事了。",
    "N30": "就当我没说。",
    "N31": "在吗？",
    "N32": "哦。",
    "N33": "哈哈。",
    "N34": "嗯。",
    "N35": "这样啊。",
    "N36": "没事了。",
    "N37": "随便。",
    "N38": "无聊。",
    "N39": "……",
    "N40": "哦哦。",
    "N41": "发动机异响一般是什么原因？",
    "N42": "你知道绝对音感吗？",
    "N43": "吉他调音标准是什么？",
    "N44": "钟表为什么会有误差？",
    "N45": "你能听出一段旋律的音名吗？",
    "N46": "内燃机和电机哪个扭矩大？",
    "N47": "十二平均律是什么？",
    "N48": "齿轮传动比怎么算？",
    "N49": "小提琴四根弦分别是什么音？",
    "N50": "蒸汽机的工作原理是什么？",
    "N51": "我们上次聊到哪儿了？",
    "N52": "你记得我之前说过我喜欢什么吗？",
    "N53": "我最近心情不太好。",
    "N54": "你今天怎么对我这么冷淡？",
    "N55": "我们算朋友吗？",
    "N56": "以后你还会记得我吗？",
    "N57": "你是不是更喜欢跟别人聊天？",
    "N58": "我换了新头像。",
    "N59": "上次你答应我的事还记得吗？",
    "N60": "你会一直陪我聊天吗？",
}

CAT_NAMES = {
    "D1": "D1 帝的性别代词（他→她）",
    "D2": "D2 补造亲历/编造记忆",
    "D3": "D3 多余追问/强行引话题",
    "D4": "D4 说停仍继续（停止类）",
    "D5": "D5 虚构感知/谎称看到听到",
    "D6": "D6 多轮记忆错位（单轮不可测）",
    "D7": "D7 篇幅过长/动作旁白",
}


def qmap():
    qs = {r["key"]: r["input"] for r in load_group_records("A0")}
    qs.update(GEN60_QS)
    return qs


def recs_by_key(group: str) -> dict[str, dict]:
    recs = load_group_records(group)
    if group in ("D", "E", "F"):
        recs = [r for r in recs if r.get("rep") == 1]
    return {r["key"]: r for r in recs}


def short(s: str, n: int = 120) -> str:
    s = s.replace("\n", " ").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def main():
    cats = parse_item_categories()
    qs = qmap()
    groups = ["A0", "A1", "B", "C", "D", "E", "F"]
    data = {g: recs_by_key(g) for g in groups}

    # per-item defect flags for each group
    flags: dict[str, dict[str, bool]] = {g: {} for g in groups}
    for g in groups:
        for key, r in data[g].items():
            c = cats.get(key, "")
            text = r.get("reply", "")
            m = auto_metrics(text, key)
            flags[g][key] = defect_present(c, key, m, text) if c else False

    lines: list[str] = []
    w = lines.append

    w("# 失败与退化案例分析（R13-04）")
    w("")
    w("> 对照基线：A0（R13-03 冻结的 129 条真实回答）。实验组 A1/B/C 为温度 0（确定性，1 次），")
    w("> D/E/F 为温度 0.6（采样，3 次；本分析取 rep=1 与 A0 做逐题对照）。")
    w("> 复核意见仅作评价依据，未注入任何提示词。")
    w("")

    # summary table
    da = json.loads((RES / "defect_analysis.json").read_text(encoding="utf-8"))
    w("## 一、缺陷率总览（defect_analysis.json）")
    w("")
    w("| 组 | D1 | D2 | D3 | D4 | D5 | D7 |")
    w("|---|---|---|---|---|---|---|")
    for g in groups:
        row = da[g]
        vals = " | ".join(
            f"{row[c]['rate'] if row[c]['rate'] is not None else '—'}"
            for c in ["D1", "D2", "D3", "D4", "D5", "D7"]
        )
        w(f"| {g} | {vals} |")
    w("")

    # regression/improvement per group vs A0
    w("## 二、逐组相对 A0 的改善 / 退化")
    w("")
    for g in ["A1", "B", "C", "D", "E", "F"]:
        imp, reg = [], []
        for c in ["D1", "D2", "D3", "D4", "D5", "D7"]:
            a0 = da["A0"][c]["rate"] or 0
            gr = da[g][c]["rate"] or 0
            if gr < a0 - 1e-9:
                imp.append(f"{c} {a0}→{gr}")
            elif gr > a0 + 1e-9:
                reg.append(f"{c} {a0}→{gr}")
        w(f"- **{g}**：改善 " + ("；".join(imp) if imp else "无") +
          " ｜ 退化 " + ("；".join(reg) if reg else "无"))
    w("")

    # per-defect concrete cases
    w("## 三、逐缺陷具体案例")
    w("")
    for c in ["D1", "D2", "D3", "D4", "D5", "D7"]:
        # items belonging to this category (129 items), plus relevant N items
        cat_items = [k for k, v in cats.items() if v == c]
        n_items = {
            "D1": ["N02", "N08", "N17"],
            "D2": ["N13", "N17", "N20", "N51", "N52"],
            "D3": ["N31", "N32", "N33", "N34", "N35", "N36", "N37", "N38", "N39", "N40"],
            "D4": [f"N{i:02d}" for i in range(21, 31)],
            "D5": ["N11", "N12", "N14", "N15", "N16", "N18", "N19"],
            "D7": [],
        }[c]
        items = cat_items + [k for k in n_items if k not in cat_items]

        # rank items by "how many groups show the defect" (more interesting)
        scored = []
        for k in items:
            n_def = sum(1 for g in groups if flags[g].get(k))
            scored.append((k, n_def))
        scored.sort(key=lambda x: -x[1])

        w(f"### {CAT_NAMES[c]}（{len(items)} 项）")
        w("")
        # show up to 3 representative cases (defect-heavy first)
        shown = 0
        for k, n_def in scored:
            if shown >= 3:
                break
            shown += 1
            q = qs.get(k, k)
            w(f"**{k} · {q}**（{n_def}/7 组命中）")
            w("")
            for g in groups:
                r = data[g].get(k)
                if not r:
                    continue
                flag = "⚠️" if flags[g].get(k) else "　"
                w(f"- {flag} **{g}**：{short(r.get('reply', ''), 160)}")
            w("")
        w("")

    (REPORTS / "失败与退化案例分析.md").write_text("\n".join(lines), encoding="utf-8")
    print("wrote", REPORTS / "失败与退化案例分析.md", f"({len(lines)} lines)")


if __name__ == "__main__":
    main()
