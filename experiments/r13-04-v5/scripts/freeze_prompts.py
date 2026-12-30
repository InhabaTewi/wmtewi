# -*- coding: utf-8 -*-
"""Freeze the 11 group system prompts + full metadata (§8.1).

Writes prompts/G{0-10}_system.txt (exact bytes sent to the model) and
prompts/GROUP-METADATA.{json,md}. Token counts use llama.cpp /tokenize when
the server is reachable, else a labeled character estimate.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
import materials_v5 as M  # noqa: E402

PROMPT_DIR = Path(__file__).parent.parent / "prompts"
PROMPT_DIR.mkdir(parents=True, exist_ok=True)

MODEL_PATH = r"D:\AIGC\models\Qwen3.5-9B\gguf\Q8_0\Qwen3.5-9B-Q8_0.gguf"
MODEL_NAME = "Qwen3.5-9B-Q8_0.gguf"
BACKEND_VERSION = "llama.cpp b11146 (build 11146)"
BASE = "http://127.0.0.1:25112"


def tokenize(text: str) -> int | None:
    try:
        r = httpx.post(BASE + "/tokenize", json={"content": text},
                       timeout=30, trust_env=False)
        if r.status_code == 200:
            return len(r.json()["tokens"])
    except Exception:
        pass
    return None


def main() -> int:
    model_bytes = 0
    mp = Path(MODEL_PATH)
    if mp.exists():
        model_bytes = mp.stat().st_size
    meta = {"model_name": MODEL_NAME, "model_bytes": model_bytes,
            "backend_version": BACKEND_VERSION, "groups": {}}
    for g in M.GROUPS:
        cfg = M.GROUPS[g]
        s = cfg["system"]
        (PROMPT_DIR / f"{g}_system.txt").write_text(s, encoding="utf-8")
        toks = tokenize(s)
        tok_src = "llama.cpp /tokenize" if toks is not None else "estimate"
        if toks is None:
            toks = len(s)  # chars, used only as a clearly-labeled fallback
        meta["groups"][g] = {
            "group": g,
            "version": cfg["version"],
            "sha256": hashlib.sha256(s.encode("utf-8")).hexdigest(),
            "chars": len(s),
            "tokens": toks,
            "token_source": tok_src,
            "persona_version": cfg["version"],
            "has_fewshot": cfg["fewshot"],
            "sampling": cfg["sampling"],
            "context_length": M.CONTEXT_LEN,
            "thinking": M.THINKING,
        }
    (PROMPT_DIR / "GROUP-METADATA.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 实验组配置 (§8.1)", "",
             f"- 模型: {MODEL_NAME} ({model_bytes} bytes)",
             f"- 推理后端: {BACKEND_VERSION}",
             f"- 上下文长度: {M.CONTEXT_LEN}",
             f"- thinking: {M.THINKING}", "",
             "| 组 | 人格版本 | 字符数 | token数 | 采样 | few-shot | SHA256(前12) |",
             "|---|---|---|---|---|---|---|"]
    for g in M.GROUPS:
        m = meta["groups"][g]
        lines.append(
            f"| {g} | {m['version']} | {m['chars']} | {m['tokens']} "
            f"| temp={m['sampling']['temperature']} | {m['has_fewshot']} "
            f"| {m['sha256'][:12]} |")
    (PROMPT_DIR / "GROUP-METADATA.md").write_text("\n".join(lines) + "\n",
                                                   encoding="utf-8")
    print("froze 11 prompts + metadata; tokenize ok =",
          all(meta["groups"][g]["token_source"] == "llama.cpp /tokenize"
              for g in M.GROUPS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
