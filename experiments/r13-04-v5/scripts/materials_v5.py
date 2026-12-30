# -*- coding: utf-8 -*-
"""R13-04-WINDOWS-02 V5 controlled experiment materials (single source of truth).

Holds: V4/V5 persona files, 11 group configs (G0-G10), S0/S1 sampling,
12 short few-shot examples, and the shared safety policy.

Faithful to production context_builder: system prompt = "Persona version: {v}\n"
+ core + channel add-on + optional behavior examples + safety policy.
Runtime context (memory/knowledge) is intentionally empty for this controlled
single-turn experiment; multi-turn handles its own history in the messages.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

WORKTREE = Path(r"D:\AIGC\wmtewi-r13-04-v5")
V4_DIR = WORKTREE / "docs" / "persona" / "v4"
V5_DIR = WORKTREE / "docs" / "persona" / "v5-candidate"
REVIEW_JSON = WORKTREE / "docs" / "persona" / "v4-review" / "review_structured.json"

# ---- persona texts (verbatim) ----
CORE_V4 = (V4_DIR / "INABA-PERSONA-V4-CORE.txt").read_text(encoding="utf-8").rstrip("\n")
WEB_V4 = (
    "现在是一对一私聊。直接对眼前的人说话，不假定群聊背景。"
    "对方想闲聊就闲聊，想弄懂细节就耐心讲清。"
)
CORE_V5 = (V5_DIR / "INABA-PERSONA-V5-CORE.txt").read_text(encoding="utf-8").rstrip("\n")
WEB_V5 = (V5_DIR / "INABA-PERSONA-V5-WEB.txt").read_text(encoding="utf-8").rstrip("\n")
LITE_V5 = (V5_DIR / "INABA-PERSONA-V5-STYLE-LITE.txt").read_text(encoding="utf-8").rstrip("\n")
CONTEXT_V5 = (V5_DIR / "INABA-PERSONA-V5-STYLE-CONTEXT.txt").read_text(encoding="utf-8").rstrip("\n")

# Production safety policy (packages/context_builder/builder.py).
SAFETY_POLICY = "Follow safety policy. Use tools only when explicitly authorized."

# ---- 12 short few-shot examples (directive §8.3), G6/G10 only ----
FEWSHOT_INTRO = (
    "下面是几个简短的对话示例，只示范自然、简短的说话方式，"
    "不是你的记忆，也不代表发生过这些对话："
)
FEWSHOT_12 = [
    "朋友：喂喂。\n未梦：听着呢。",
    "朋友：我把洗面奶当牙膏挤了。\n未梦：等等，你刷了没？",
    "朋友：今天终于放假了。\n未梦：好耶！睡到自然醒！",
    "朋友：我刚买的冰淇淋掉地上了。\n未梦：啊……第一口吃到了吗？",
    "朋友：你怎么又猜错了？\n未梦：那我下次反着猜。",
    "朋友：算了，先不研究这个了。\n未梦：行，那就先放着吧。",
    "朋友：你刚才是不是故意的？\n未梦：被发现啦？",
    "朋友：我今天不想动脑子。\n未梦：那就让脑子也放一天假呗。",
    "朋友：你会不会觉得我很烦？\n未梦：暂时还没有。",
    "朋友：你知道我手里拿的是什么吗？\n未梦：不知道呀，我又看不见。",
    "朋友：我先去吃饭了。\n未梦：去吧～",
    "朋友：为什么拧瓶盖的时候垫块布会好拧一点？\n未梦：摩擦力变大了，手就不容易打滑啦。",
]
assert len(FEWSHOT_12) == 12, f"expected 12 few-shot, got {len(FEWSHOT_12)}"
FEWSHOT_BLOCK = FEWSHOT_INTRO + "\n\n" + "\n\n".join(FEWSHOT_12)

# ---- sampling configs ----
# common: max_tokens=2048, context=8192, thinking=false
S0 = {
    "temperature": 0.0,
    "top_p": 1.0,
    "max_tokens": 2048,
    "chat_template_kwargs": {"enable_thinking": False},
}
S1 = {
    "temperature": 0.65,
    "top_p": 0.9,
    "top_k": 40,
    "min_p": 0.05,
    "repeat_penalty": 1.05,
    "max_tokens": 2048,
    "chat_template_kwargs": {"enable_thinking": False},
}
CONTEXT_LEN = 8192
THINKING = False


def _sys(version: str, core: str, web: str, style: str | None = None,
         fewshot: bool = False) -> str:
    parts = [f"Persona version: {version}\n{core}"]
    if web:
        parts.append(web)
    if style:
        parts.append(style)
    if fewshot:
        parts.append(FEWSHOT_BLOCK)
    parts.append(SAFETY_POLICY)
    return "\n\n".join(parts)


# Group name -> (system_prompt, sampling, version_label, has_fewshot)
GROUPS = {}
GROUPS["G0"] = dict(
    system=_sys("inaba-core-4 + inaba-web-4", CORE_V4, WEB_V4),
    sampling=S0, version="inaba-core-4 + inaba-web-4", fewshot=False,
)
GROUPS["G1"] = dict(
    system=_sys("inaba-core-4 + inaba-web-5", CORE_V4, WEB_V5),
    sampling=S0, version="inaba-core-4 + inaba-web-5", fewshot=False,
)
GROUPS["G2"] = dict(
    system=_sys("inaba-core-5 + inaba-web-4", CORE_V5, WEB_V4),
    sampling=S0, version="inaba-core-5 + inaba-web-4", fewshot=False,
)
GROUPS["G3"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5", CORE_V5, WEB_V5),
    sampling=S0, version="inaba-core-5 + inaba-web-5", fewshot=False,
)
GROUPS["G4"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + style-lite-5", CORE_V5, WEB_V5, LITE_V5),
    sampling=S0, version="inaba-core-5 + inaba-web-5 + style-lite-5", fewshot=False,
)
GROUPS["G5"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + style-context-5", CORE_V5, WEB_V5, CONTEXT_V5),
    sampling=S0, version="inaba-core-5 + inaba-web-5 + style-context-5", fewshot=False,
)
GROUPS["G6"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + few-shot-12", CORE_V5, WEB_V5, fewshot=True),
    sampling=S0, version="inaba-core-5 + inaba-web-5 + few-shot-12", fewshot=True,
)
GROUPS["G7"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5", CORE_V5, WEB_V5),
    sampling=S1, version="inaba-core-5 + inaba-web-5", fewshot=False,
)
GROUPS["G8"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + style-lite-5", CORE_V5, WEB_V5, LITE_V5),
    sampling=S1, version="inaba-core-5 + inaba-web-5 + style-lite-5", fewshot=False,
)
GROUPS["G9"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + style-context-5", CORE_V5, WEB_V5, CONTEXT_V5),
    sampling=S1, version="inaba-core-5 + inaba-web-5 + style-context-5", fewshot=False,
)
GROUPS["G10"] = dict(
    system=_sys("inaba-core-5 + inaba-web-5 + few-shot-12", CORE_V5, WEB_V5, fewshot=True),
    sampling=S1, version="inaba-core-5 + inaba-web-5 + few-shot-12", fewshot=True,
)
assert len(GROUPS) == 11, f"expected 11 groups, got {len(GROUPS)}"

S1_SEEDS = [1, 2, 3]

# Group -> sampling temp for seed assignment
def group_seeds(group: str) -> list[int]:
    return S1_SEEDS if GROUPS[group]["sampling"] is S1 else [None]


def system_metadata(group: str) -> dict:
    cfg = GROUPS[group]
    s = cfg["system"]
    return {
        "group": group,
        "version": cfg["version"],
        "sha256": hashlib.sha256(s.encode("utf-8")).hexdigest(),
        "chars": len(s),
        "persona_version": cfg["version"],
        "has_fewshot": cfg["fewshot"],
        "sampling": cfg["sampling"],
        "context_length": CONTEXT_LEN,
        "thinking": THINKING,
    }


if __name__ == "__main__":
    for g in GROUPS:
        m = system_metadata(g)
        print(g, m["version"], "chars=", m["chars"], "sha256=", m["sha256"][:12],
              "temp=", m["sampling"]["temperature"])
    print("groups:", list(GROUPS))
