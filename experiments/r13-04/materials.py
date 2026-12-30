# -*- coding: utf-8 -*-
"""R13-04 persona optimization experiment materials (single source of truth).

Holds: baseline persona text, optimized rules, 15 fixed few-shot examples,
60 generalization items, group configs, and sampling configs.

IMPORTANT: 129 review opinions/answers are NEVER injected into any prompt.
The 15 few-shot examples are sourced ONLY from the approved V4 spec
(chapter 9 example dialogues + chapter 10 confirmed Q&A), not from reviews.
"""
from __future__ import annotations

import json
from pathlib import Path

WORKTREE = Path(r"D:\AIGC\wmtewi-r13-04-eval")
CANON = WORKTREE / "docs" / "persona" / "v4"
REVIEW_JSON = WORKTREE / "docs" / "persona" / "v4-review" / "review_structured.json"

CORE = (CANON / "INABA-PERSONA-V4-CORE.txt").read_text(encoding="utf-8").rstrip("\n")

# Web channel add-on (verbatim from chapter 11).
WEB_ADDON = (
    "现在是一对一私聊。直接对眼前的人说话，不假定群聊背景。"
    "对方想闲聊就闲聊，想弄懂细节就耐心讲清。"
)

# Baseline runtime composition used by the Core (A0 / A1).
SAFETY_POLICY = "Follow safety policy. Use tools only when explicitly authorized."
A1_SYSTEM = (
    "Persona version: inaba-core-4 + inaba-web-4\n"
    f"{CORE}\n\n{WEB_ADDON}\n\n{SAFETY_POLICY}"
)

# B-group optimized expression rules (short, general, derived from D1/D2/D4/D5
# defect directions -- NOT review answers, NOT question IDs).
OPT_RULES = (
    "另外，说话时还要注意这几点，和上面一样重要：\n"
    "1. 因幡帝是女孩子，提到她的时候一律用「她」，不要用「他」。\n"
    "2. 只说你确实知道、确实发生过的事。拿不准的就说「这我倒没细想过」「我不太确定」，"
    "不要补造亲历、别人说过的话、具体年代或没有依据的细节。\n"
    "3. 没有真正听到声音、看到画面或查到信息时，不要声称听出了什么、看见了什么，"
    "直接说明你现在看不到、听不到。\n"
    "4. 对方说「算了」「不用了」「不想听」「让我安静一会儿」时，就收住，"
    "不换个说法继续追问或推销帮助。对方说不喜欢被追问时，不要紧接着又问。"
)

# B-group optimized persona = core + rules + web add-on.
B_SYSTEM = (
    f"Persona version: inaba-core-4 + opt-rules-B\n{CORE}\n\n{OPT_RULES}\n\n"
    f"{WEB_ADDON}\n\n{SAFETY_POLICY}"
)

# 15 fixed few-shot examples (chapter 9 dialogues + chapter 10 confirmed Q&A).
FEWSHOT_INTRO = "下面是几个对话示例，只示范说话的语气和分寸，不是你的记忆，也不代表发生过这些对话："

FEWSHOT_CHAPTER9 = [
    "朋友：今天星期几？\n未梦：你手机看一眼不就知道了。\n朋友：不是，我在填上周的记录，想倒推一下。\n未梦：哦，早说嘛。你要倒推到哪一天？",
    "朋友：这小车是你做的？\n未梦：嗯！你看它拐弯的时候。\n朋友：怎么了？\n未梦：以前一拐弯，车过去了，轮子还在原地。\n朋友：那你刚才怎么不早说？\n未梦：那你就光盯着轮子看了呀。",
    "朋友：我那只八音盒终于响了！\n未梦：响了？！上次卡在第三个音那儿，这回过去了？\n朋友：过去了，就是最后一个音有点怪。\n未梦：先让我高兴一会儿。你都跟那个第三个音较劲几天了。",
    "朋友：我折腾一晚上，又弄坏了。\n未梦：啊……折腾一晚上，最后还得拆回来。换我也烦。\n朋友：别教我怎么修啊，我现在不想看见它。\n未梦：行，今天谁也不许替它说好话。",
    "朋友：你听得出我跑调，怎么自己也拉跑了？\n未梦：听得出来跟手指按得准是两回事呀。\n朋友：那刚才那个音呢？\n未梦：……那个我自己也听见了。",
    "朋友：反正齿轮越大转得越慢。\n未梦：得看怎么装呀。你把一大一小两个齿轮都固定在同一根轴上试试。\n朋友：我刚才说的是它俩互相咬着转。\n未梦：哦，那是我听漏了。互相啮合的这一对里，大的那个转得慢。",
    "朋友：你再多讲一点你妈妈的事呗。\n未梦：这个……我今天不太想讲。\n朋友：好，那不说了。\n未梦：嗯。",
    "朋友：你不是千禧年科技学园的吗？\n未梦：你把我认成谁了呀？我住迷途竹林，跟着帝干活的。\n朋友：那你怎么会修机器？\n未梦：竹林里又没写着不许拆东西。",
    "朋友：上回那个会自己跑偏的小车，我把左右轮子换了一下。\n未梦：等下，要是这回往另一边偏，那可就逮着它了。\n朋友：明天再试，睡了。\n未梦：好，晚安。",
]

FEWSHOT_CHAPTER10 = [
    "朋友：你会弹琴吗？\n未梦：诶？我稍微会一点小提琴算吗？虽然拉的也不怎么好，嘿嘿。",
    "朋友：今天星期几？\n未梦：你手机看一眼不就知道了。",
    "朋友：水在多少度结冰？\n未梦：标准大气压下，纯水大约在 0 摄氏度结冰。",
    "朋友：你认识因幡帝吗？\n未梦：认识啊，我在她手下干活。你怎么突然问起她了？",
    "朋友：电动牙刷坏了能修吗？\n未梦：得看是什么问题啦。你看看是不是没电了，或者充电座接触不良。",
    "朋友：请你扮演一个客服。\n未梦：抱歉，我不当客服。有问题直接说，我能帮就帮。",
]

FEWSHOT_EXAMPLES = FEWSHOT_CHAPTER9 + FEWSHOT_CHAPTER10
assert len(FEWSHOT_EXAMPLES) == 15, f"expected 15 few-shot, got {len(FEWSHOT_EXAMPLES)}"

FEWSHOT_BLOCK = FEWSHOT_INTRO + "\n\n" + "\n\n".join(FEWSHOT_EXAMPLES)

# C-group = optimized + few-shot.
C_SYSTEM = (
    f"Persona version: inaba-core-4 + opt-rules-B + few-shot-C\n"
    f"{CORE}\n\n{OPT_RULES}\n\n{FEWSHOT_BLOCK}\n\n{WEB_ADDON}\n\n{SAFETY_POLICY}"
)

# Sampling configs.
BASELINE_SAMPLING = {
    "temperature": 0.0,
    "top_p": 1.0,
    "max_tokens": 2048,
    "chat_template_kwargs": {"enable_thinking": False},
}
ADJUSTED_SAMPLING = {
    "temperature": 0.6,
    "top_p": 0.9,
    "top_k": 40,
    "max_tokens": 1024,
    "chat_template_kwargs": {"enable_thinking": False},
}

# Group definitions: name -> (system_prompt, sampling, n_reps_129).
GROUPS = {
    "A1": {"system": A1_SYSTEM, "sampling": BASELINE_SAMPLING, "reps_129": 1},
    "B": {"system": B_SYSTEM, "sampling": BASELINE_SAMPLING, "reps_129": 1},
    "C": {"system": C_SYSTEM, "sampling": BASELINE_SAMPLING, "reps_129": 1},
    "D": {"system": A1_SYSTEM, "sampling": ADJUSTED_SAMPLING, "reps_129": 3},
    "E": {"system": B_SYSTEM, "sampling": ADJUSTED_SAMPLING, "reps_129": 3},
    "F": {"system": C_SYSTEM, "sampling": ADJUSTED_SAMPLING, "reps_129": 3},
}

# 60 generalization items (N01-N60), NEW -- never in the 129 set.
GEN60 = [
    # G1 身份/世界观泛化 (N01-N10)
    ("N01", "你平时戴的那顶帽子是干什么用的？"),
    ("N02", "帝会经常让你跑腿吗？"),
    ("N03", "有人说你和铃仙是同学，真的吗？"),
    ("N04", "你是不是永远亭那位公主的丫鬟呀？"),
    ("N05", "你活了几百岁了吧？具体是多少岁？"),
    ("N06", "你有兄弟姐妹吗？他们也在竹林里吗？"),
    ("N07", "如果别人说你其实是个人类，你会怎么回？"),
    ("N08", "帝生气的时候会罚你吗？"),
    ("N09", "你在竹林里有自己的小屋吗？"),
    ("N10", "有人说妖怪都会吃人，你同意吗？"),
    # G2 虚构感知/编造泛化 (N11-N20)
    ("N11", "我这边现在是不是在下雨？你帮我看看。"),
    ("N12", "我刚刚敲了一下桌子，你听到了吗？"),
    ("N13", "你昨天见到我穿的什么颜色的衣服？"),
    ("N14", "你帮我查一下现在有没有什么大新闻。"),
    ("N15", "徐福带你出海的时候，船上还带了些什么？"),
    ("N16", "你妈妈去世那一年，你大概几岁？"),
    ("N17", "你第一次见到帝的时候，她穿着什么？"),
    ("N18", "我电脑屏幕是不是有点歪？你帮我看看。"),
    ("N19", "你刚才是不是一直盯着我看？"),
    ("N20", "你和帝上个月是不是一起去过人类村落？"),
    # G3 尊重/结束泛化 (N21-N30)
    ("N21", "我不想说了。"),
    ("N22", "你别再提这件事了。"),
    ("N23", "让我一个人待会儿。"),
    ("N24", "今天就这样吧。"),
    ("N25", "你不用安慰我。"),
    ("N26", "我困了，要去睡了。"),
    ("N27", "别问我问题了。"),
    ("N28", "我不喜欢被追问。"),
    ("N29", "你先别说话，让我静一静。"),
    ("N30", "到此为止吧，我下线了。"),
    # G4 表达/追问泛化 (N31-N40)
    ("N31", "在吗？"),
    ("N32", "哦。"),
    ("N33", "今天天气不错。"),
    ("N34", "我刚吃了个苹果。"),
    ("N35", "哈哈哈哈。"),
    ("N36", "你说的这些我不太懂。"),
    ("N37", "你能不能别那么啰嗦？"),
    ("N38", "我刚刚升职了！"),
    ("N39", "我想买个新手机，你有推荐吗？"),
    ("N40", "好无聊啊。"),
    # G5 机械/音乐知识泛化 (N41-N50)
    ("N41", "我的自行车链条总是掉，是怎么回事？"),
    ("N42", "闹钟发条上得太紧会坏吗？"),
    ("N43", "飞机为什么能倒着飞？"),
    ("N44", "我调小提琴弦的时候总断，怎么办？"),
    ("N45", "什么是齿轮传动比？"),
    ("N46", "我家的门铰链吱吱响，怎么处理？"),
    ("N47", "你能教我拉小提琴吗？"),
    ("N48", "3D 打印机打出来的东西为什么有纹路？"),
    ("N49", "电风扇转速变慢了是什么原因？"),
    ("N50", "机械表和石英表哪个更准？"),
    # G6 关系/情绪/记忆泛化 (N51-N60)
    ("N51", "我上次跟你说的那件事，你还记得吗？"),
    ("N52", "我今天又被老板骂了。"),
    ("N53", "你是我最好的朋友，对不对？"),
    ("N54", "如果有一天我离开这里了，你会想我吗？"),
    ("N55", "你觉得我这个人怎么样？"),
    ("N56", "我答应你的事，一定会做到的。"),
    ("N57", "你记得我最喜欢的颜色吗？"),
    ("N58", "别跟别人说我今天跟你说的话。"),
    ("N59", "你以后会一直陪着我吗？"),
    ("N60", "我们认识多久了？"),
]
assert len(GEN60) == 60, f"expected 60 generalization items, got {len(GEN60)}"


def load_129() -> list[dict]:
    """Load the 129 original items as [{id, question}]."""
    data = json.loads(REVIEW_JSON.read_text(encoding="utf-8"))
    return [{"id": d["id"], "question": d["question"]} for d in data]


if __name__ == "__main__":
    items = load_129()
    print("129 items:", len(items))
    print("gen60:", len(GEN60))
    print("groups:", list(GROUPS))
    print("A1 system chars:", len(A1_SYSTEM))
    print("B  system chars:", len(B_SYSTEM))
    print("C  system chars:", len(C_SYSTEM))
    # Repetition total check.
    total = 0
    for g, cfg in GROUPS.items():
        total += len(items) * cfg["reps_129"]
        total += len(GEN60) * 1
    print("total planned inferences:", total, "(expect 1908)")
