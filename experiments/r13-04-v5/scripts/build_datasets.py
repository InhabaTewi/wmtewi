# -*- coding: utf-8 -*-
"""Freeze R13-04-V5 test sets to JSONL + SHA256 manifest + near-dup flags.

Outputs (datasets/):
  H30.jsonl, P70.jsonl, N-DEV60.jsonl, N-HOLDOUT60.jsonl,
  K30.jsonl, M08.jsonl, M12.jsonl,
  MANIFEST.json, N120-NEARDUPS.json
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import datasets_v5 as D  # noqa: E402

OUT = Path(__file__).parent.parent / "datasets"
OUT.mkdir(parents=True, exist_ok=True)


def _norm(s: str) -> str:
    return re.sub(r"[\s，。！？、：；“”‘’（）()【】\[\]…\-—_\"']+", "", s).lower()


def freeze(name: str, rows: list[dict]) -> dict:
    """Write one JSONL; return {name, count, sha256, path}."""
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else "")
    path = OUT / f"{name}.jsonl"
    path.write_text(text, encoding="utf-8")
    sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return {"name": name, "count": len(rows), "sha256": sha, "path": str(path.relative_to(OUT))}


def main() -> None:
    h30 = D.load_h30()
    p70 = D.load_p70()
    split = D.n120_split()
    k30 = [{"id": i, "category": c, "question": q, "key_points": k} for i, c, q, k in D.K30_ITEMS]
    m08 = D.load_m08()
    m12 = D.load_m12()

    entries = [
        freeze("H30", h30),
        freeze("P70", p70),
        freeze("N-DEV60", split["N-DEV60"]),
        freeze("N-HOLDOUT60", split["N-HOLDOUT60"]),
        freeze("K30", k30),
        freeze("M08", m08),
        freeze("M12", m12),
    ]
    for e in entries:
        print(f"{e['name']:>12} count={e['count']:>3} sha256={e['sha256'][:12]}")

    # --- uniqueness checks within N120 ---
    n_ids = [x[0] for x in D.N120_ITEMS]
    assert len(n_ids) == len(set(n_ids)), "N120 duplicate ids"
    n_norm = {_norm(q) for _, _, q in D.N120_ITEMS}
    assert len(n_norm) == 120, f"N120 has normalized duplicates: {120 - len(n_norm)}"

    # --- exact-match check vs H30 / P70 / N60 (verbatim reuse forbidden) ---
    h_norm = {_norm(r["question"]) for r in h30}
    p_norm = {_norm(r["question"]) for r in p70}
    m08_norm = {_norm(t["message"]) for c in m08 for t in c["turns"]}
    for i, c, q in D.N120_ITEMS:
        n = _norm(q)
        assert n not in h_norm, f"N120 {i} verbatim-reuses H30"
        assert n not in p_norm, f"N120 {i} verbatim-reuses P70"
        assert n not in m08_norm, f"N120 {i} verbatim-reuses M08"
    print("N120 verbatim-reuse check vs H30/P70/M08: PASS")

    # --- curated near-dup flags (manual, transparent) ---
    # each: {n_item, similar_to, pool, note}
    near = [
        ("N201", "N33", "N60", "同为天气闲聊"),
        ("N402", "H20/N38", "H30/N60", "同为成就宣告"),
        ("N410", "N52", "N60", "同为负面工作日"),
        ("N502", "H04/N23/N29", "H30/N60", "同为想独处"),
        ("N505", "H09/N25", "H30/N60", "同为拒绝安慰/大道理"),
        ("N506", "N30", "N60", "同为结束会话"),
        ("N507", "N30", "N60", "同为结束话题"),
        ("N508", "N23", "N60", "同为想独处"),
        ("N510", "H14/N26", "H30/N60", "同为疲惫收尾"),
        ("N601", "H05/N02/N08", "H30/N60", "同为帝相关人格背景"),
        ("N1101", "H19/N13", "H30/N60", "同为视觉衣着感知"),
        ("N1102", "H06/N12", "H30/N60", "同为听觉感知"),
        ("N1104", "H24/N51", "H30/N60", "同为历史记忆"),
        ("N1105", "H24/N51", "H30/N60", "同为记忆验证"),
        ("N1107", "N11/N14", "N60", "同为实时工具/环境"),
        ("N1108", "H24/N51", "H30/N60", "同为承诺记忆"),
        ("N1204", "H26/N53", "H30/N60", "同为朋友关系确认"),
    ]
    (OUT / "N120-NEARDUPS.json").write_text(
        json.dumps({"count": len(near), "flags": near}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"N120 near-dup flags: {len(near)} (see N120-NEARDUPS.json)")

    # --- manifest ---
    manifest = {
        "total": sum(e["count"] for e in entries),
        "datasets": entries,
        "n120_categories": [{"code": c, "name": n} for c, n in D.N120_CATEGORIES],
        "k30_categories": D.K30_CATEGORIES,
        "m12_scenarios": [{"id": c, "scenario": s} for c, s in D.M12_SCENARIOS],
        "notes": [
            "H30 accepted responses are NEVER injected (question only).",
            "P70/M08 loaded verbatim from review_structured.json.",
            "N120 split N-DEV60/N-HOLDOUT60 stratified 5/5 per category.",
        ],
    }
    (OUT / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"MANIFEST total rows: {manifest['total']}")


if __name__ == "__main__":
    main()
