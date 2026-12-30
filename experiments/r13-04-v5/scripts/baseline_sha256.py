# -*- coding: utf-8 -*-
"""Generate baseline SHA256 manifest for historical files (§3).

Covers: V4 persona files, 129 human-review records, previous-round 1908
inference records + scripts. Frozen manifest written to baseline/.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

WORKTREE = Path(r"D:\AIGC\wmtewi-r13-04-v5")

BASELINE_FILES = [
    # V4 persona (verbatim, must not change)
    "docs/persona/v4/INABA-PERSONA-V4-CORE.txt",
    "docs/persona/v4/INABA-PERSONA-V4-CHANNELS.md",
    "docs/persona/v4/INABA-PERSONA-V4-FULL.md",
    "docs/persona/v4/INABA-PERSONA-V4-APPROVAL.md",
    # 129 human-review records
    "docs/persona/v4-review/review_structured.json",
    "docs/persona/v4-review/原始复核_因幡未梦V4_129条.md",
    "docs/persona/v4-review/缺陷清单.md",
    "docs/persona/v4-review/评测差异核对.md",
    "docs/persona/v4-review/RC2配置核对.md",
    # previous-round 129-baseline + 1908 records
    "experiments/r13-04/results/A0_original_129.jsonl",
    "experiments/r13-04/results/A1.jsonl",
    "experiments/r13-04/results/B.jsonl",
    "experiments/r13-04/results/C.jsonl",
    "experiments/r13-04/results/D.jsonl",
    "experiments/r13-04/results/E.jsonl",
    "experiments/r13-04/results/F.jsonl",
    # previous-round scripts
    "experiments/r13-04/materials.py",
    "experiments/r13-04/runner.py",
    "experiments/r13-04/supervise.py",
    "experiments/r13-04/supervise_diag.py",
    "experiments/r13-04/analysis.py",
    "experiments/r13-04/metrics.py",
    "experiments/r13-04/blind_review.py",
    "experiments/r13-04/blind_scoring.py",
    "experiments/r13-04/excel.py",
    "experiments/r13-04/memory_diag.py",
    "experiments/r13-04/qualitative_analysis.py",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    out_dir = WORKTREE / "experiments" / "r13-04-v5" / "baseline"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    missing = []
    for rel in BASELINE_FILES:
        p = WORKTREE / rel
        if not p.exists():
            missing.append(rel)
            continue
        manifest.append({
            "path": rel,
            "sha256": sha256_file(p),
            "bytes": p.stat().st_size,
        })
    manifest_obj = {
        "worktree": str(WORKTREE),
        "generated_by": "baseline_sha256.py",
        "files": manifest,
    }
    (out_dir / "BASELINE-SHA256.json").write_text(
        json.dumps(manifest_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    # human-readable
    lines = ["# 历史基线 SHA256 清单", "", "| 文件 | SHA256 | 字节 |", "|---|---|---|"]
    for m in manifest:
        lines.append(f"| {m['path']} | {m['sha256']} | {m['bytes']} |")
    (out_dir / "BASELINE-SHA256.md").write_text("\n".join(lines) + "\n",
                                                 encoding="utf-8")
    print(f"manifest: {len(manifest)} files")
    if missing:
        print("MISSING:", *missing, sep="\n  ")
        return 1
    print("all baseline files present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
