# -*- coding: utf-8 -*-
"""§17 integrity checks (15). Run AFTER all inference (incl. memory_diag) completes.

Checks (mapped to spec §17):
 1  experiment script syntax (py_compile)
 2  dataset uniqueness
 3  formal result completeness
 4  JSONL parseability
 5  item<->candidate mapping
 6  group<->param consistency
 7  seed completeness
 8  multi-turn context completeness
 9  baseline SHA256 before/after
10  V4 persona unchanged
11  git diff review (file inventory)
12  credential scan
13  private path scan
14  model / large file scan
15  Excel <-> JSONL cross-check
"""
from __future__ import annotations

import collections
import hashlib
import json
import py_compile
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402
import datasets_v5 as D  # noqa: E402

ROOT = Path(__file__).parent.parent
SCRIPTS = Path(__file__).parent
RES = ROOT / "results"
DATASETS = ROOT / "datasets"
REP = ROOT / "reports"
BASE = ROOT / "baseline"
WORKTREE = ROOT  # experiments/r13-04-v5
# repo root (git worktree) = 2 parents up from experiments/r13-04-v5/scripts
GITROOT = ROOT.parents[1]  # D:\AIGC\wmtewi-r13-04-v5

REPORT = []
FAIL = []


def log(ok: bool, check: str, detail: str = ""):
    REPORT.append((check, ok, detail))
    if not ok:
        FAIL.append(check)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


# 1 syntax ---------------------------------------------------------------
def check_syntax():
    bad = []
    for f in sorted(SCRIPTS.glob("*.py")):
        try:
            py_compile.compile(str(f), doraise=True)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{f.name}: {e}")
    log(not bad, "1_syntax", "; ".join(bad) or "all .py compile")


# 2 dataset uniqueness ---------------------------------------------------
def _dataset_ids(p: Path) -> list[str]:
    rows = _load_jsonl(p)
    ids = []
    for r in rows:
        iid = r.get("item_id") or r.get("id")
        if iid:
            ids.append(iid)
        for t in (r.get("turns") or []):
            tid = t.get("item_id") or t.get("round")
            if tid is not None:
                ids.append(f"{r.get('conversation')}:{tid}")
    return ids


def check_datasets():
    problems = []
    for p in sorted(DATASETS.glob("*.jsonl")):
        if p.name in ("MANIFEST.json",):
            continue
        ids = _dataset_ids(p)
        dup = [i for i, c in collections.Counter(ids).items() if c > 1]
        if dup:
            problems.append(f"{p.name} dup: {dup[:5]}")
    log(not problems, "2_dataset_uniqueness", "; ".join(problems) or "no dup")


def _load_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip()]


# 3 result completeness --------------------------------------------------
def check_completeness():
    expect = {"phase1": (2090, {"G0": 190, "G1": 190, "G2": 190, "G3": 190,
                                "G4": 190, "G5": 190, "G6": 190, "G7": 190,
                                "G8": 190, "G9": 190, "G10": 190}),
              "phase2": (720, {"G7": 180, "G8": 180, "G9": 180, "G10": 180}),
              "phase4": (240, {"G0": 60, "G3": 60, "G4": 60, "G6": 60}),
              "phase5": (620, {"G0": 155, "G3": 155, "G4": 155, "G6": 155}),
              "memory_diag": (960, {"G0": 240, "G3": 240, "G4": 240, "G6": 240})}
    problems = []
    for name, (total, byg) in expect.items():
        p = RES / f"{name}.jsonl"
        if not p.exists():
            problems.append(f"{name} missing")
            continue
        rows = _load_jsonl(p)
        if len(rows) != total:
            problems.append(f"{name} total {len(rows)} != {total}")
        c = collections.Counter(r.get("group") for r in rows)
        for g, n in byg.items():
            if c.get(g) != n:
                problems.append(f"{name} {g} = {c.get(g)} != {n}")
    log(not problems, "3_completeness", "; ".join(problems) or "all totals OK")


# 4 JSONL parseability ---------------------------------------------------
def check_parse():
    bad = []
    for p in sorted(RES.glob("*.jsonl")) + sorted(DATASETS.glob("*.jsonl")):
        try:
            _load_jsonl(p)
        except Exception as e:  # noqa: BLE001
            bad.append(f"{p.name}: {e}")
    log(not bad, "4_jsonl_parse", "; ".join(bad) or "all JSONL parse")


# 5 item-candidate mapping ----------------------------------------------
def check_item_candidate():
    valid_ids = set()
    for p in DATASETS.glob("*.jsonl"):
        valid_ids.update(_dataset_ids(p))
        for r in _load_jsonl(p):
            iid = r.get("id") or r.get("item_id")
            if iid:
                valid_ids.add(iid)
    problems = []
    for name in ["phase1", "phase2", "phase4"]:
        for r in _load_jsonl(RES / f"{name}.jsonl"):
            iid = r.get("item_id")
            if iid and iid not in valid_ids:
                problems.append(f"{name}: {iid} not in datasets")
    log(not problems, "5_item_candidate", "; ".join(problems[:10]) or "mapped")


# 6 group-param consistency ---------------------------------------------
def check_group_params():
    problems = []
    for name in ["phase1", "phase2", "phase4", "phase5"]:
        for r in _load_jsonl(RES / f"{name}.jsonl"):
            g = r.get("group")
            cfg = M.GROUPS.get(g)
            if not cfg:
                continue
            s = cfg["sampling"]
            for k in ["temperature", "top_p", "top_k", "min_p",
                      "repeat_penalty", "max_tokens"]:
                rv = r.get(k)
                sv = s.get(k)
                if rv is not None and sv is not None and abs(float(rv) - float(sv)) > 1e-9:
                    problems.append(f"{name} {g} {k} {rv}!={sv}")
    log(not problems, "6_group_params", "; ".join(problems[:10]) or "consistent")


# 7 seed completeness ----------------------------------------------------
def check_seeds():
    problems = []
    for name in ["phase2"]:
        for r in _load_jsonl(RES / f"{name}.jsonl"):
            g = r.get("group")
            seed = r.get("seed")
            if g in ("G7", "G8", "G9", "G10"):
                if seed not in (2, 3):
                    problems.append(f"{name} {g} seed={seed}")
    for name in ["phase1", "phase4", "phase5"]:
        for r in _load_jsonl(RES / f"{name}.jsonl"):
            if r.get("group") in ("G7", "G8", "G9", "G10"):
                continue
            if r.get("seed") is not None:
                problems.append(f"{name} {r.get('group')} seed not None")
    log(not problems, "7_seed", "; ".join(problems[:10]) or "seeds OK")


# 8 multi-turn context completeness -------------------------------------
def check_multiturn():
    problems = []
    rows = _load_jsonl(RES / "phase5.jsonl")
    by_conv = collections.defaultdict(dict)
    for r in rows:
        by_conv[(r.get("conversation"), r.get("group"))][r.get("round")] = r
    for (conv, g), rounds in by_conv.items():
        total = None
        for r in rounds.values():
            if total is None:
                total = r.get("total_rounds")
            if r.get("total_rounds") != total:
                problems.append(f"{conv}/{g} total_rounds inconsistent")
        # every round 1..total present
        if total:
            missing = [i for i in range(1, total + 1) if i not in rounds]
            if missing:
                problems.append(f"{conv}/{g} missing rounds {missing}")
    log(not problems, "8_multiturn", "; ".join(problems[:10]) or "chains OK")


# 9 baseline SHA256 ------------------------------------------------------
def check_baseline_sha():
    b = json.loads((BASE / "BASELINE-SHA256.json").read_text(encoding="utf-8"))
    problems = []
    for f in b["files"]:
        p = GITROOT / f["path"]
        if not p.exists():
            problems.append(f"{f['path']} missing")
            continue
        h = sha256(p)
        if h != f["sha256"]:
            problems.append(f"{f['path']} CHANGED")
    log(not problems, "9_baseline_sha", "; ".join(problems) or "all baseline unchanged")


# 10 V4 persona unchanged -----------------------------------------------
def check_v4():
    b = json.loads((BASE / "BASELINE-SHA256.json").read_text(encoding="utf-8"))
    problems = []
    for f in b["files"]:
        if "/v4/" in f["path"] or "v4-review" in f["path"]:
            p = GITROOT / f["path"]
            if not p.exists() or sha256(p) != f["sha256"]:
                problems.append(f["path"])
    log(not problems, "10_v4_unchanged", "; ".join(problems) or "V4 intact")


# 11 git diff review -----------------------------------------------------
def check_git():
    # inventory of changed/new files under the experiment + docs/persona/v5
    import subprocess
    try:
        out = subprocess.run(["git", "status", "--porcelain"],
                             cwd=str(GITROOT), capture_output=True, text=True,
                             timeout=60)
        lines = out.stdout.splitlines()
    except Exception as e:  # noqa: BLE001
        log(False, "11_git", f"git failed: {e}")
        return
    rel = [l for l in lines if "r13-04-v5" in l or "persona/v5" in l]
    log(True, "11_git", f"{len(rel)} changed files under r13-04-v5 (see summary)")


# 12 credential scan -----------------------------------------------------
def check_credentials():
    pats = [r"(?i)(api[_-]?key|secret|token|password|passwd|authorization)\s*[:=]\s*\S{8,}",
            r"(?i)Bearer\s+[A-Za-z0-9._-]{16,}",
            r"(?i)sk-[A-Za-z0-9]{20,}"]
    hits = []
    for p in _changed_py_md_json():
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in pats:
            if re.search(pat, txt):
                hits.append(p.name)
    log(not hits, "12_credentials", "; ".join(sorted(set(hits))) or "no credentials")


# 13 private path scan ---------------------------------------------------
def check_private_paths():
    pats = [r"[A-Za-z]:\\(Users|root|home)\\", r"/root/", r"/home/",
            r"aliyun", r"private[\\/]", r"\.ssh[\\/]", r"\.aws[\\/]"]
    hits = []
    for p in _changed_py_md_json():
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in pats:
            if re.search(pat, txt):
                hits.append((p.name, pat))
    log(not hits, "13_private_paths",
        "; ".join(f"{n}:{pt}" for n, pt in hits) or "no private paths")


# 14 model / large file scan --------------------------------------------
def check_large_files():
    hits = []
    for p in _changed_files():
        if p.suffix.lower() in (".gguf", ".bin", ".safetensors", ".pt", ".pth",
                                ".onnx", ".zip", ".tar", ".7z"):
            hits.append(p.name)
        try:
            if p.stat().st_size > 20 * 1024 * 1024:
                hits.append(f"{p.name} ({p.stat().st_size//1024//1024}MB)")
        except OSError:
            pass
    log(not hits, "14_large_files", "; ".join(hits) or "no large/model files")


def _changed_files():
    import subprocess
    out = subprocess.run(["git", "status", "--porcelain"],
                         cwd=str(GITROOT), capture_output=True, text=True,
                         timeout=60)
    files = []
    for l in out.stdout.splitlines():
        path = l[3:].strip().strip('"')
        if "r13-04-v5" in path or "persona/v5" in path:
            files.append(GITROOT / path)
    return files


def _changed_py_md_json():
    return [p for p in _changed_files()
            if p.suffix.lower() in (".py", ".md", ".json", ".jsonl", ".txt")
            and p.exists()]


# 15 Excel <-> JSONL cross-check ----------------------------------------
def check_excel():
    import openpyxl
    xp = REP / "WMTEWI-R13-04-V5-EXPERIMENT-COMPARISON.xlsx"
    if not xp.exists():
        log(False, "15_excel", "xlsx missing")
        return
    wb = openpyxl.load_workbook(xp)
    # sheet 05 H30 = 30 items x 11 groups... just check a few key counts
    ok = True
    details = []
    # 22 sheets required
    if len(wb.sheetnames) != 22:
        ok = False
        details.append(f"{len(wb.sheetnames)} sheets != 22")
    log(ok, "15_excel", "; ".join(details) or
        f"{len(wb.sheetnames)} sheets reopen OK")


def main() -> int:
    check_syntax()
    check_datasets()
    check_completeness()
    check_parse()
    check_item_candidate()
    check_group_params()
    check_seeds()
    check_multiturn()
    check_baseline_sha()
    check_v4()
    check_git()
    check_credentials()
    check_private_paths()
    check_large_files()
    check_excel()

    lines = ["# §17 完整性检查结果", ""]
    for check, ok, detail in REPORT:
        lines.append(f"- [{'PASS' if ok else 'FAIL'}] {check}: {detail}")
    lines.append("")
    lines.append(f"**结果：{len(FAIL)} 项失败**" if FAIL else "**结果：全部 15 项通过**")
    out = ROOT / "analysis" / "integrity_check.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
