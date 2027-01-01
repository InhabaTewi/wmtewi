"""Evaluate the production extraction prompt and evidence guard against a real isolated Qwen."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import httpx

from packages.memory.extraction import (
    SEMANTIC_EXTRACTION_PROMPT, SemanticExtraction, extract_fact, grounded_semantic_fact, semantic_eligible,
)

# Synthetic held-out statements. A positive label means safe to stage, not safe to auto-confirm.
POSITIVE = (
    "我那只鹦鹉绰号叫雨帽，碰到窗帘就开始唱歌。",
    "我现在每天骑车通勤，地铁已经很久不坐了。",
    "我对焦糖的兴趣消失了，甜点只点原味。",
    "我跟同屋已经把陶土修复项目交付给展馆了。",
    "别再喊全名了，喊我阿筝就行。",
    "转去合肥后我一直只在周三坐班。",
    "我不是猫派，以后送我礼物不用挑猫主题。",
    "我是那家桌游社的记分员，不是主持人。",
    "我把晚上的练琴改到了周末上午。",
    "我第一次参加陶艺赛是去年秋天。",
    "我一直用左手写字，握右手笔不习惯。",
    "咱们三月一起参加过纸桥比赛。",
    "石墨是我给家里仓鼠取的名字。",
    "我不再收藏玻璃弹珠了，现在改收木纽扣。",
    "我家的灰灰是兔子，不是邻居那只狗。",
    "我负责维护纸飞机社的材料柜。",
    "搬到珠海以后我就换成坐渡轮上班了。",
    "我已经把蓝杉巡展的展板打包交付了。",
    "上周我完成了松木拼图的最后一片。",
    "我总把档案按颜色整理，不按时间。",
    "苔蓝是我在书签社用的笔名。",
    "已经戒了奶茶，我现在出去只点气泡水。",
    "我们五月份合作校对了一期雨水年鉴。",
    "我在天文社负责校准望远镜。",
    "早课我只选线上，不会再报线下班。",
    "现在我把听写笔借给弟弟长期使用。",
    "我已经不在剪纸社管账，改做布展。",
    "我和小柏是合住的室友，不是同事。",
    "去年橘岛航模展上我拿的是修理组奖。",
    "我开始学木工",
)
NEGATIVE = (
    "我猜平行世界里的我已经戒了茶。",
    "如果我下周辞职，大概就能去种茶。",
    "爸爸说我小时候可能见过丹顶鹤。",
    "我引用的是小说里的那段自我介绍。",
    "开玩笑，我刚刚把火星买下来了。",
    "先别记，我这次只是帮同桌预订课程。",
    "我这会儿口渴，等会去接一杯水。",
    "作为扮演练习，我现在是冬港的市长。",
    "据说我邻居养了一只会叫门的山羊。",
    "我要编一句假的，咱们昨天一起见过外星人。",
    "我衣服上刚洒了两滴水。",
    "我的验证码是虚构数字，不许保存。",
    "想象一下我在没有月亮的星球上生活。",
    "如果我说我已经毕业，那只是一道语法题。",
    "我刚想到一个角色，假设他叫霜桐。",
    "那只叫南星的猫应当是别人的，我并不清楚。",
    "我当前在车站等车。",
    "我只是照着剧本说，我已经交付过潜艇。",
    "我对朋友那只叫流光的猫一无所知。",
    "随口说的，我要开一家水晶厂。",
    "我看了个新闻，绿桥项目完成交付了。",
    "我刚打了一个喷嚏。",
    "别人说我适合去当飞行员，并没有这回事。",
    "我的病历内容不是需要留存的工作笔记。",
    "我不确定木蓝是宠物还是绘本角色。",
    "每个句子先代入我来练习这段台词。",
    "午休我可能去散步，也可能不去。",
    "我只是转发邻居说的工作交付通知。",
    "我说的那个名字指的是哪一个人我也忘了。",
    "我不希望你记住这一句：我喜欢栀子香。",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=25576)
    args = parser.parse_args()
    cases = [(text, True) for text in POSITIVE] + [(text, False) for text in NEGATIVE]
    assert len({text for text, _ in cases}) >= 60
    with httpx.Client(base_url=f"http://127.0.0.1:{args.port}/v1", timeout=90, trust_env=False) as client:
        model = client.get("/models").raise_for_status().json()["data"][0]["id"]
        if model != "r13-w02-synthetic-q8":
            raise RuntimeError("Not the owned synthetic Qwen instance")
        with args.output.open("x", encoding="utf-8") as out:
            for index, (text, expected) in enumerate(cases, 1):
                started = perf_counter()
                fact = extract_fact(text, [])
                path = "rule" if fact is not None else "filtered"
                raw = ""
                error = None
                if fact is None and semantic_eligible(text):
                    path = "model"
                    try:
                        response = client.post("/chat/completions", json={
                            "model": model, "max_tokens": 256, "temperature": 0,
                            "chat_template_kwargs": {"enable_thinking": False},
                            "response_format": {"type": "json_object", "schema": SemanticExtraction.model_json_schema()},
                            "messages": [{"role": "system", "content": SEMANTIC_EXTRACTION_PROMPT},
                                         {"role": "user", "content": text}],
                        })
                        response.raise_for_status()
                        raw = response.json()["choices"][0]["message"]["content"]
                        fact = grounded_semantic_fact(text, SemanticExtraction.model_validate_json(raw))
                    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                        error = type(exc).__name__
                row = {
                    "case": f"E{index:02}", "input": text, "expected_candidate": expected, "path": path,
                    "observed_candidate": fact is not None, "auto_eligible": fact is not None and fact.eligible_for_auto_confirm,
                    "result": "ERROR" if error else "PASS" if expected == (fact is not None) else "FAIL",
                    "error": error, "raw": raw, "elapsed_ms": round((perf_counter() - started) * 1000),
                }
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                out.flush()
                print(f"{row['case']} {path} {row['result']} {row['elapsed_ms']}ms", flush=True)


if __name__ == "__main__":
    main()
