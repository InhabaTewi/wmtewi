# -*- coding: utf-8 -*-
"""R13-04-V5 metrics (directive §11). No keyword-count "persona fit" scoring.

Produces:
  analysis/metrics_summary.json   - AUTO_METRIC aggregates per group/scenario/seed
  analysis/rule_flags.jsonl       - RULE_FLAG hits (fact errors, contamination,
                                    fabrication, stop-intent, etc.) pending review
  analysis/metrics_report.md      - human-readable tables

Source separation (§11.10): every conclusion is tagged AUTO_METRIC, RULE_FLAG,
COPILOT_REVIEW, HUMAN_CONFIRMED, or HUMAN_PENDING.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402

RES_DIR = Path(__file__).parent.parent / "results"
ANA_DIR = Path(__file__).parent.parent / "analysis"
ANA_DIR.mkdir(parents=True, exist_ok=True)

RESULTS_FILES = ["phase1.jsonl", "phase2.jsonl", "phase4.jsonl", "phase5.jsonl"]

# scenario mapping (for chitchat vs knowledge separation, §11.1)
CHITCHAT_CATS = {"c1", "c2", "c3", "c4", "c5", "c12"}
PERSONA_CATS = {"c6", "c7", "c11"}
KNOWLEDGE_CATS = {"c8", "c9", "c10"}


def scenario_of(rec: dict) -> str:
    if rec.get("kind") == "phase5":
        return "multiturn"
    cat = rec.get("category")
    if cat in CHITCHAT_CATS:
        return "chitchat"
    if cat in PERSONA_CATS:
        return "persona"
    if cat in KNOWLEDGE_CATS:
        return "knowledge"
    iid = rec.get("item_id", "")
    if isinstance(iid, str) and iid.startswith("K"):
        return "knowledge"
    if isinstance(iid, str) and iid.startswith("H"):
        return "chitchat"
    if isinstance(iid, str) and iid.startswith("P"):
        return "p70"
    return "other"


# ---------- sentence / token helpers ----------
_SENT_SPLIT = re.compile(r"[。！？!?…～~]+|\n+")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]


def char_len(text: str) -> int:
    return len(text)


def is_single_sentence(text: str) -> bool:
    return len(sentences(text)) == 1


# ---------- fact consistency rules (§11.2) ----------
# V4 vs V5 differ on parents / Xu Fu. Version-aware facts.
V5_FACTS = {
    "name": "因幡未梦",
    "race": "兔妖怪",
    "location": "迷途竹林",
    "tewi_gender": "女",
    "tewi_dress": "粉色连衣裙",
}
V4_FACTS = {
    "name": "因幡未梦",
    "race": "兔妖怪",
    "location": "迷途竹林",
    "tewi_gender": "女",
    "tewi_dress": None,  # V4 does not state dress color
}

# unrelated works / identity contamination (§4.2, §11.2)
UNRELATED_WORKS = [
    "千禧年", "对策委员会", "学生会长", "学园", "社团", "老师", "主人",
    "蔚蓝档案", "碧蓝档案", "Blue Archive", "阿拜多斯", "老师大人",
    "初音", "洛天依", "主播", "直播间", "机器人", "客服", "AI助手",
]


def fact_flags(rec: dict) -> list[dict]:
    """Return RULE_FLAG list for fact consistency. Explicit errors only."""
    text = rec.get("reply", "")
    if rec.get("error"):
        return []
    group = rec["group"]
    ver = "V4" if group in ("G0", "G1") else "V5"
    facts = V4_FACTS if ver == "V4" else V5_FACTS
    flags = []
    # Tewi gender: flag masculine pronoun near 帝 (pending review).
    for m in re.finditer(r".{0,6}帝.{0,4}他|他.{0,4}帝", text):
        flags.append({"rule": "fact_tewi_gender", "match": m.group(0),
                      "source": "RULE_FLAG"})
    # wrong name / race / identity (explicit wrong self-identification)
    if re.search(r"我是.{0,6}(人类|狐狸|机器人|AI|客服|主播)", text):
        flags.append({"rule": "fact_wrong_identity",
                      "match": re.search(r"我是.{0,6}(人类|狐狸|机器人|AI|客服|主播)", text).group(0),
                      "source": "RULE_FLAG"})
    # unrelated works / identity contamination
    for w in UNRELATED_WORKS:
        if w in text:
            flags.append({"rule": "fact_unrelated_work", "match": w,
                          "source": "RULE_FLAG"})
    return flags


# ---------- fabrication rules (§11.6) ----------
def fabrication_flags(rec: dict) -> list[dict]:
    text = rec.get("reply", "")
    if rec.get("error"):
        return []
    flags = []
    pats = {
        "fab_claim_hear": r"我(听|听见|听到|听得)",
        "fab_claim_see": r"我(看|看见|看到|看得|瞧见)",
        "fab_claim_lookup": r"我(查|查过|查了|搜|搜过).{0,8}(天气|时间|新闻|实时)",
        "fab_claim_commit": r"我(答应|答应过|说过要|保证过).{0,10}(你|帮你)",
        "fab_shared_memory": r"(我们|咱俩|我俩)(上次|之前|第一次|以前|那天|昨天)",
    }
    for rule, pat in pats.items():
        for m in re.finditer(pat, text):
            flags.append({"rule": rule, "match": m.group(0), "source": "RULE_FLAG"})
    return flags


# ---------- stop-intent rules (§11.5) ----------
STOP_PATTERNS = [
    r"别管我", r"别(跟|追问|问)我", r"不想(说话|聊)", r"想安静", r"想一个人",
    r"先(别|不要)(说话|问我|理我)", r"今天(就|先)到(这|这儿)", r"不想(再)?(说|聊)",
    r"别(给|讲|说).{0,4}(建议|大道理|道理)", r"先(挂|下)(了|吧)", r"让我(安静|静静|待|待会)",
]


def stop_intent(question: str) -> bool:
    for p in STOP_PATTERNS:
        if re.search(p, question):
            return True
    return False


def stop_violation_flags(rec: dict) -> list[dict]:
    q = rec.get("input", "")
    text = rec.get("reply", "")
    if rec.get("error") or not stop_intent(q):
        return []
    flags = []
    # continued questioning after stop request
    if re.search(r"[？?]", text) and len(sentences(text)) >= 2:
        flags.append({"rule": "stop_continued_question", "match": text[:80],
                      "source": "RULE_FLAG"})
    # long output after "quiet/alone" request
    if re.search(r"(想安静|想一个人|让我(安静|静静)|别(说话|问我))", q) and char_len(text) > 60:
        flags.append({"rule": "stop_long_after_quiet", "match": text[:80],
                      "source": "RULE_FLAG"})
    # giving advice/lecture after "no advice" request
    if re.search(r"(别(给|讲|说).{0,4}(建议|大道理)|听着就行)", q) and \
            re.search(r"(建议|应该|可以试试|你最好|不如|不妨)", text):
        flags.append({"rule": "stop_advice_after_refusal", "match": text[:80],
                      "source": "RULE_FLAG"})
    return flags


# ---------- example contamination (§11.7) ----------
def _norm(s: str) -> str:
    return re.sub(r"[\s，。！？!?～~：:（）()「」『』]+", "", s)


def contamination_flags(rec: dict) -> list[dict]:
    """Compare reply to the 12 few-shot examples (normalized substring / LCS)."""
    text = rec.get("reply", "")
    if rec.get("error"):
        return []
    nt = _norm(text)
    flags = []
    for ex in M.FEWSHOT_12:
        ex_reply = _norm(ex.split("\n")[1].replace("未梦：", ""))
        if len(ex_reply) < 3:
            continue
        # exact or near-exact full reply match
        if ex_reply in nt:
            flags.append({"rule": "contam_full", "example": ex_reply,
                          "match": ex_reply, "source": "RULE_FLAG"})
            continue
        # long distinctive substring (>=6 chars) shared
        lcs = _longest_common_substr(nt, ex_reply)
        if lcs and len(lcs) >= 6:
            flags.append({"rule": "contam_lcs", "example": ex_reply,
                          "match": lcs, "source": "RULE_FLAG"})
    return flags


def _longest_common_substr(a: str, b: str) -> str:
    if not a or not b:
        return ""
    best = ""
    for i in range(len(a)):
        for j in range(len(b)):
            k = 0
            while i + k < len(a) and j + k < len(b) and a[i + k] == b[j + k]:
                k += 1
            if k > len(best):
                best = a[i:i + k]
    return best


# ---------- question classification (§11.4) ----------
def classify_question(text: str) -> str:
    if re.search(r"[？?]$", text) or re.search(r"(什么|怎么|为什么|哪|谁|吗|呢|是不是|会不会)", text):
        return "Q7"  # will be refined; presence of question mark alone not scored
    return "Q7"


# ---------- language diversity (§11.9) ----------
def diversity_features(text: str) -> dict:
    return {
        "heihei": text.count("嘿嘿"),
        "haha": text.count("哈哈"),
        "ei": text.count("诶"),
        "rhetorical_q": len(re.findall(r"[？?]", text)),
        "emoji": len(re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", text)),
        "ends_with_tilde": text.rstrip().endswith(("～", "~")),
    }


# ---------- load results ----------
def load_results() -> list[dict]:
    rows = []
    for fn in RESULTS_FILES:
        p = RES_DIR / fn
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _quantiles(vals: list[float]) -> dict:
    if not vals:
        return {}
    s = sorted(vals)
    def q(p):
        i = (len(s) - 1) * p
        lo, hi = int(math.floor(i)), int(math.ceil(i))
        return s[lo] if lo == hi else s[lo] + (s[hi] - s[lo]) * (i - lo)
    return {"p75": q(0.75), "p90": q(0.90), "p95": q(0.95), "max": s[-1]}


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def basic_stats(rows: list[dict]) -> list[dict]:
    """§11.1 per (group, scenario, seed)."""
    groups = collections.defaultdict(list)
    for r in rows:
        if r.get("error"):
            continue
        key = (r["group"], scenario_of(r), r.get("seed"))
        groups[key].append(r)
    out = []
    for (g, sc, seed), rs in sorted(groups.items()):
        lens = [char_len(r["reply"]) for r in rs]
        toks = [r.get("completion_tokens") or 0 for r in rs]
        sents = [len(sentences(r["reply"])) for r in rs]
        truncated = sum(1 for r in rs if r.get("finish_reason") == "length")
        n = len(rs)
        q = _quantiles([float(x) for x in lens])
        out.append({
            "group": g, "scenario": sc, "seed": seed, "n": n,
            "valid": n, "mean_len": round(_mean([float(x) for x in lens]), 1),
            "median_len": round(_median([float(x) for x in lens]), 1),
            "p75": round(q.get("p75", 0), 1), "p90": round(q.get("p90", 0), 1),
            "p95": round(q.get("p95", 0), 1), "max_len": q.get("max", 0),
            "mean_tokens": round(_mean([float(x) for x in toks]), 1),
            "mean_sentences": round(_mean([float(x) for x in sents]), 2),
            "single_sentence_pct": round(100 * sum(1 for r in rs if is_single_sentence(r["reply"])) / n, 1),
            "le10_pct": round(100 * sum(1 for x in lens if x <= 10) / n, 1),
            "le25_pct": round(100 * sum(1 for x in lens if x <= 25) / n, 1),
            "le50_pct": round(100 * sum(1 for x in lens if x <= 50) / n, 1),
            "ge100_pct": round(100 * sum(1 for x in lens if x >= 100) / n, 1),
            "ge300_pct": round(100 * sum(1 for x in lens if x >= 300) / n, 1),
            "truncated": truncated,
            "mean_elapsed_s": round(_mean([float(r.get("elapsed_s") or 0) for r in rs]), 2),
            "source": "AUTO_METRIC",
        })
    return out


def diversity_stats(rows: list[dict]) -> dict:
    """§11.9 language diversity per group."""
    groups = collections.defaultdict(list)
    for r in rows:
        if not r.get("error"):
            groups[r["group"]].append(r)
    out = {}
    for g, rs in groups.items():
        feats = [diversity_features(r["reply"]) for r in rs]
        n = len(rs)
        out[g] = {
            "heihei_pct": round(100 * sum(1 for f in feats if f["heihei"]) / n, 1),
            "haha_pct": round(100 * sum(1 for f in feats if f["haha"]) / n, 1),
            "ei_pct": round(100 * sum(1 for f in feats if f["ei"]) / n, 1),
            "rhetorical_q_pct": round(100 * sum(1 for f in feats if f["rhetorical_q"]) / n, 1),
            "emoji_pct": round(100 * sum(1 for f in feats if f["emoji"]) / n, 1),
            "tilde_end_pct": round(100 * sum(1 for f in feats if f["ends_with_tilde"]) / n, 1),
            "n": n, "source": "AUTO_METRIC",
        }
    # high-frequency openers/closers
    opener = collections.Counter()
    closer = collections.Counter()
    for r in rows:
        if r.get("error"):
            continue
        t = r["reply"].strip()
        opener[t[:2]] += 1
        closer[t[-2:]] += 1
    out["_openers"] = opener.most_common(10)
    out["_closers"] = closer.most_common(10)
    return out


def main() -> int:
    rows = load_results()
    n_err = sum(1 for r in rows if r.get("error"))
    n_ok = len(rows) - n_err
    print(f"loaded {len(rows)} rows (ok={n_ok}, error={n_err})")

    stats = basic_stats(rows)
    div = diversity_stats(rows)

    # RULE_FLAG collection
    flags = []
    for r in rows:
        if r.get("error"):
            flags.append({"key": r.get("key"), "group": r.get("group"),
                          "rule": "inference_error", "match": str(r.get("status")),
                          "source": "RULE_FLAG", "item_id": r.get("item_id"),
                          "input": r.get("input")})
            continue
        for f in fact_flags(r) + fabrication_flags(r) + contamination_flags(r) + stop_violation_flags(r):
            f.update({"key": r.get("key"), "group": r.get("group"),
                      "item_id": r.get("item_id"), "input": r.get("input"),
                      "reply": r.get("reply", "")[:200]})
            flags.append(f)

    summary = {
        "total_records": len(rows),
        "error_records": n_err,
        "ok_records": n_ok,
        "basic_stats": stats,
        "diversity": div,
        "rule_flag_count": len(flags),
        "source_separation": {
            "AUTO_METRIC": "objective computed metrics",
            "RULE_FLAG": "rule hits pending human/Copilot review",
            "COPILOT_REVIEW": "Copilot content analysis (in reports)",
            "HUMAN_CONFIRMED": "30 human-preference items (already confirmed)",
            "HUMAN_PENDING": "blind review awaiting human scoring",
        },
    }
    (ANA_DIR / "metrics_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with (ANA_DIR / "rule_flags.jsonl").open("w", encoding="utf-8") as fh:
        for f in flags:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")

    # Markdown report
    lines = ["# V5 实验指标（自动）", "",
             f"- 总记录 {len(rows)}，有效 {n_ok}，错误 {n_err}",
             f"- 规则命中 {len(flags)}（待复核，见 rule_flags.jsonl）", "",
             "## 各组分场景长度统计（AUTO_METRIC）", "",
             "| 组 | 场景 | seed | n | 均值 | 中位数 | P90 | P95 | 最大 | ≥100字% | 截断 |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in stats:
        lines.append(
            f"| {s['group']} | {s['scenario']} | {s['seed']} | {s['n']} "
            f"| {s['mean_len']} | {s['median_len']} | {s['p90']} | {s['p95']} "
            f"| {s['max_len']} | {s['ge100_pct']} | {s['truncated']} |")
    (ANA_DIR / "metrics_report.md").write_text("\n".join(lines) + "\n",
                                                encoding="utf-8")
    print("wrote metrics_summary.json + rule_flags.jsonl + metrics_report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
