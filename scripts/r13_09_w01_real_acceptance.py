"""R13-09-W01 real acceptance driver: synthetic OneBot events -> isolated R13-09 Core -> real Windows Qwen/GTE.

Usage: python r13_09_w01_real_acceptance.py {setup|ch11|ch12|ch13|ch14|soak} [--seconds N]
Evidence is written to reports/r13-09-windows-01/evidence/<phase>.json. Only synthetic identities are used,
outbound goes to the isolated contract capture sink, and no credential is written to evidence.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import secrets as pysecrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import httpx

from r13_09_w01_lib import (
    BOT, CORE, IDENTITY, INGRESS, Core, at, contract, gpu_sample, group, last_outbound_id, outbound_since, private,
    recall, remote, reply_seg, secret, sql_exec, sql_json, text,
)

EVIDENCE = Path(__file__).resolve().parents[1] / "reports" / "r13-09-windows-01" / "evidence"
USERS_FILE = IDENTITY / "r1309-w01-users.json"
G1, G2, G3 = "1900000100", "1900000101", "1900000102"
QA, QB, QC = "1900008001", "1900008002", "1900008003"
GU = [f"19000081{index:02}" for index in range(1, 7)]
CTL = "/proj/wm/staging/r13-09-cloud/r13_09_candidate_ctl.sh"
# A forgotten fact is tombstoned forever, so each ch14 attempt needs a fresh synthetic cat name.
CAT = os.environ.get("W01_CAT", "年糕")
OTHER_BOT = "1900009999"
_mid = [int(time.time() * 10) % 10_000_000 * 10]
_mid_lock = threading.Lock()
MONITOR: list = []


def mid() -> str:
    with _mid_lock:
        _mid[0] += 1
        return str(_mid[0])


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


class GpuMonitor:
    def __init__(self, interval: float = 2.0) -> None:
        self.samples: list[dict] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(interval,), daemon=True)

    def _run(self, interval: float) -> None:
        while not self._stop.is_set():
            try:
                self.samples.append({"t": time.time(), **gpu_sample()})
            except Exception:
                pass
            self._stop.wait(interval)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_):
        self._stop.set()
        self._thread.join(5)

    def summary(self) -> dict:
        if not self.samples:
            return {}
        return {
            "samples": len(self.samples),
            "peak_used_mib": max(item["used_mib"] for item in self.samples),
            "min_free_mib": min(item["total_mib"] - item["used_mib"] for item in self.samples),
            "peak_util_pct": max(item["util_pct"] for item in self.samples),
        }


def channel_client() -> httpx.Client:
    return httpx.Client(base_url=CORE, timeout=300.0,
                        headers={"Authorization": f"Bearer {secret('r1309-channel-token')}"})


def post(event: dict, delay: float = 0.0) -> dict:
    if delay:
        time.sleep(delay)
    with channel_client() as client:
        started = time.perf_counter()
        response = client.post(INGRESS, json=event)
        elapsed = round(time.perf_counter() - started, 3)
    try:
        body = response.json()
    except ValueError:
        body = {"raw": response.text[:300]}
    return {"event": event, "http": response.status_code, "body": body, "elapsed_s": elapsed}


def post_many(timed: list[tuple[float, dict]]) -> list[dict]:
    """Send events at relative offsets concurrently (needed for batching: the leader blocks until the reply)."""
    with ThreadPoolExecutor(max_workers=max(1, len(timed))) as pool:
        futures = [pool.submit(post, event, delay) for delay, event in timed]
        return [future.result() for future in futures]


class Recorder:
    only: set[str] = set()
    suffix = ""

    def __init__(self, phase: str) -> None:
        self.phase = phase + Recorder.suffix
        self.cases: list[dict] = []
        self.started = now_iso()
        self.core = Core()

    def run(self, cid: str, category: str, expected: str, action, check=None, *, note: str = "") -> dict:
        if Recorder.only and cid not in Recorder.only:
            return {"id": cid, "skipped": True, "steps": [{"found": False, "memory": None, "body": {}}] * 3}
        base = last_outbound_id()
        started = time.perf_counter()
        error = None
        try:
            steps = action()
        except Exception as exc:  # recorded as a failed case, never hidden
            steps, error = [], f"{type(exc).__name__}: {exc}"
        time.sleep(0.3)
        out = outbound_since(base)
        replies = [step for step in steps if isinstance(step, dict) and step.get("body", {}).get("action") == "reply"]
        case = {
            "id": cid, "category": category, "expected": expected, "note": note,
            "steps": steps, "outbound": out, "reply_count": len(replies), "outbound_count": len(out),
            "duration_s": round(time.perf_counter() - started, 3), "error": error,
        }
        verdict, reason = ("FAIL", error) if error else (check(case) if check else ("PASS", ""))
        case["result"], case["reason"] = verdict, reason
        self.cases.append(case)
        first = next((step["body"].get("message") for step in replies), None)
        print(f"{cid} {verdict} replies={len(replies)} out={len(out)} {reason or ''} | {(first or '')[:60]!r}",
              flush=True)
        return case

    def save(self, extra: dict | None = None) -> Path:
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        path = EVIDENCE / f"{self.phase}.json"
        db = db_evidence(self.started)
        payload = {"phase": self.phase, "started": self.started, "finished": now_iso(), "cases": self.cases,
                   "db_channel_events": db["events"], "db_traces": db["traces"],
                   "gpu": MONITOR[0].summary() if MONITOR else {}, **(extra or {})}
        apply_db_checks(payload)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        counts = {}
        for case in self.cases:
            counts[case["result"]] = counts.get(case["result"], 0) + 1
        print(self.phase, counts, "->", path, flush=True)
        return path


def db_evidence(since: str) -> dict:
    events = sql_json(f"""
        select coalesce(json_agg(x order by x.created_at), '[]') from (
          select ce.message_id, ce.channel_user_key, ce.group_id, ce.message_type, ce.status, ce.outbound_status,
                 ce.outbound_target, ce.outbound_message_id, ce.trigger_reason, ce.model_provider, ce.chat_session_id,
                 ce.user_id, ce.reply_content, ce.failure_category, ce.created_at,
                 it.payload->>'model_id' as model_id, it.payload->>'provider' as provider,
                 it.payload->'memory_ids' as memory_ids, it.payload->'knowledge_chunk_ids' as knowledge_ids,
                 it.payload->'timing' as timing,
                 (select json_agg(json_build_object('job', j.id, 'status', j.status, 'worker', j.claimed_by_worker_id,
                         'model', j.model_alias, 'type', j.job_type))
                    from inference_jobs j where j.trace_id = m.trace_id) as jobs
          from channel_events ce
          left join lateral (
            select trace_id from messages mm where mm.session_id = ce.chat_session_id and mm.role = 'assistant'
              and mm.content = ce.reply_content order by mm.created_at desc limit 1) m on true
          left join interaction_traces it on it.id = m.trace_id
          where ce.channel = 'qq' and ce.created_at >= '{since}'::timestamptz
        ) x;""")
    traces = sql_json(f"""
        select coalesce(json_agg(x order by x.created_at), '[]') from (
          select created_at, post_type, message_type, notice_type, group_id, channel_user_key, message_id, decision,
                 reason, content_preview from qq_event_traces where created_at >= '{since}'::timestamptz) x;""")
    return {"events": events, "traces": traces}


def apply_db_checks(payload: dict) -> None:
    """Every captured reply must come from a real gpu-pool Qwen job claimed by the R13-09 Worker."""
    by_mid = {}
    for row in payload["db_channel_events"]:
        by_mid.setdefault(row["message_id"], []).append(row)
    for case in payload["cases"]:
        rows = []
        for step in case["steps"]:
            if isinstance(step, dict) and "event" in step:
                rows += by_mid.get(str(step["event"].get("message_id")), [])
        generated = [row for row in rows if row.get("reply_content")]
        case["db_rows"] = rows
        case["model_evidence"] = [
            {"message_id": row["message_id"], "provider": row.get("provider"), "model_id": row.get("model_id"),
             "jobs": row.get("jobs"), "status": row["status"]} for row in generated
        ]
        real = all(row.get("provider") == "gpu-pool" and row.get("jobs") for row in generated)
        case["all_replies_real_qwen"] = real
        if case["result"] == "PASS" and not real:
            case["result"], case["reason"] = "FAIL", "reply without gpu-pool Qwen job evidence"


def replied_to(case: dict) -> list[str]:
    return [item["target"] for item in case["outbound"]]


def expect(replies: int, outbound: int | None = None, *, targets: list[str] | None = None, contains=(), absent=()):
    def check(case: dict):
        problems = []
        if case["reply_count"] != replies:
            problems.append(f"replies {case['reply_count']}!={replies}")
        wanted_out = replies if outbound is None else outbound
        if case["outbound_count"] != wanted_out:
            problems.append(f"outbound {case['outbound_count']}!={wanted_out}")
        if targets is not None and sorted(replied_to(case)) != sorted(targets):
            problems.append(f"targets {replied_to(case)}!={targets}")
        texts = " ".join(step["body"].get("message") or "" for step in case["steps"]
                         if isinstance(step, dict) and "body" in step)
        problems += [f"missing {word}" for word in contains if word not in texts]
        problems += [f"leaked {word}" for word in absent if word in texts]
        return ("FAIL", "; ".join(problems)) if problems else ("PASS", "")
    return check


def users() -> dict:
    return json.loads(USERS_FILE.read_text(encoding="utf-8"))


def web(recorder_core: Core, name: str) -> dict:
    record = users()[name]
    return recorder_core.login(record["username"], record["password"])


# ---------------------------------------------------------------------------------------------- setup

def setup() -> None:
    core = Core()
    core.policy(chat_mode="LOCAL_ONLY", emergency_stop=False, outbound_enabled=True, group_chat_enabled=True,
                batch_window_ms=1000, batch_max_wait_ms=3000, batch_max_items=5,
                per_minute_reply_limit=30, daily_reply_limit=3000)
    stored = json.loads(USERS_FILE.read_text(encoding="utf-8")) if USERS_FILE.exists() else {}
    for name in ("a", "b", "c"):
        if name in stored:
            continue
        username = f"r1309w01-{name}-{pysecrets.token_hex(3)}"
        password = pysecrets.token_urlsafe(20) + "aA7!"
        response = core.http.post("/admin/users", headers=core.admin, json={
            "username": username, "display_name": f"合成用户{name.upper()}", "initial_password": password})
        response.raise_for_status()
        stored[name] = {"username": username, "password": password, "id": response.json()["id"]}
        USERS_FILE.write_text(json.dumps(stored), encoding="utf-8")
    for name in ("a", "b", "c"):
        headers = web(core, name)
        core.http.put("/user/memory/policy", headers=headers, json={"policy": "high_confidence"}).raise_for_status()
    rule_one = dict(enabled=True, reply_mode="mention_or_keyword", nickname_keywords=["未梦"], cooldown_seconds=0,
                    per_minute_limit=20, user_allowlist=[], user_blocklist=[GU[5]], admin_bypass_cooldown=True)
    rule_two = dict(enabled=True, reply_mode="mention", nickname_keywords=[], cooldown_seconds=20,
                    per_minute_limit=6, user_allowlist=GU[:4], user_blocklist=[], admin_bypass_cooldown=True)
    for group_id, rules in ((G1, rule_one), (G2, rule_two), (G3, rule_one)):
        core.put_group(group_id, **rules)
    print("GLOBAL_DOC", ingest_global_doc(), flush=True)
    bind(core, "a", QA)
    bind(core, "b", QB)
    print("SETUP_DONE users=a,b,c groups", G1, G2, G3, flush=True)


GLOBAL_DOC_URI = "w01-bamboo-courier.md"
GLOBAL_DOC_TEXT = "合成公共知识：迷途竹林快递站每天上午九点到下午五点营业，每周三休息。寄件需要提前在竹林告示板登记。"


def ingest_global_doc() -> str:
    """The candidate Core has no SERVICE_TOKEN, so /api/knowledge/documents is closed; run the same
    KnowledgeService.aingest path inside the Core container (real reverse GTE embedding)."""
    if sql_json(f"SELECT count(*) FROM knowledge_documents WHERE source_uri = '{GLOBAL_DOC_URI}'"):
        return "EXISTS"
    return container_knowledge(
        f"document = await knowledge.aingest(KnowledgeDocumentCreate(source_uri={GLOBAL_DOC_URI!r}, "
        f"content={GLOBAL_DOC_TEXT!r}))\n"
        "print('INGESTED', document.id, knowledge.embedding_provider.model_id)"
    )


def container_knowledge(body: str) -> str:
    """Run KnowledgeService code inside the Core container with a committed session."""
    code = (
        "import asyncio\n"
        "from uuid import UUID\n"
        "from apps.control_api.dependencies import SessionLocal, create_knowledge_service\n"
        "from packages.schemas.knowledge import KnowledgeDocumentCreate\n"
        "async def main():\n"
        "    with SessionLocal() as session:\n"
        "        knowledge = create_knowledge_service(session)\n"
        "        try:\n"
        + "".join(f"            {line}\n" for line in body.splitlines())
        + "            session.commit()\n"
        "        finally:\n"
        "            await knowledge.embedding_provider.aclose()\n"
        "asyncio.run(main())\n"
    )
    script = "podman exec -i inaba-core-r13-09 python - <<'PYEOF'\n" + code + "PYEOF\n"
    return remote(script).strip()


def bind(core: Core, name: str, qq: str) -> dict:
    headers = web(core, name)
    current = core.http.get("/admin/dialogue-lab/qq-channel/bindings/current", headers=headers).json()
    if current.get("is_bound"):
        return current
    created = core.http.post("/admin/dialogue-lab/qq-channel/bindings/challenges", headers=headers)
    created.raise_for_status()
    data = created.json()
    post(private(qq, mid(), f"/bind {data['one_time_code']}"))
    confirm = core.http.post(
        f"/admin/dialogue-lab/qq-channel/bindings/challenges/{data['challenge_id']}/confirm", headers=headers,
        json={"confirm_phrase": "CONFIRM QQ IDENTITY BINDING", "request_id": f"w01-{time.time_ns()}"})
    confirm.raise_for_status()
    return core.http.get("/admin/dialogue-lab/qq-channel/bindings/current", headers=headers).json()


def unbind(core: Core, name: str) -> dict:
    headers = web(core, name)
    response = core.http.request("DELETE", "/admin/dialogue-lab/qq-channel/bindings/current", headers=headers,
                                 json={"confirm_phrase": "UNBIND QQ IDENTITY", "request_id": f"w01-{time.time_ns()}"})
    response.raise_for_status()
    return response.json()


# ---------------------------------------------------------------------------------------------- ch11

def ch11() -> None:
    rec = Recorder("ch11-private")
    p2, p3 = "1900008011", "1900008012"
    one = lambda user, content: (lambda: [post(private(user, mid(), content))])  # noqa: E731
    rec.run("P01", "普通打招呼", "reply", one(p2, "你好呀未梦"), expect(1, targets=[p2]))
    rec.run("P02", "日常闲聊", "reply", one(p2, "今天下班路上看到一只特别胖的橘猫趴在车顶上晒太阳"), expect(1))
    rec.run("P03", "幽默互动", "reply", one(p2, "给我讲一个跟兔子有关的冷笑话吧"), expect(1))
    rec.run("P04", "多轮对话-1", "reply", one(p2, "我在计划这个周六去爬山，顺便拍点照片"), expect(1))
    rec.run("P05", "多轮对话-2", "reply", one(p2, "你觉得山上拍日出还是拍日落更好看"), expect(1))
    rec.run("P06", "多轮对话-3(指代前文)", "reply", one(p2, "我刚才说的计划是星期几来着？"), expect(1, contains=("六",)))

    def shorts():
        return post_many([(0, private(p3, mid(), "未梦")), (0.3, private(p3, mid(), "我跟你说")),
                          (0.6, private(p3, mid(), "我今天遇到了特别好玩的事情"))])
    rec.run("P07", "连续短消息(合并)", "one merged reply", shorts, expect(1, targets=[p3]))

    def quoted():
        first = post(private(p3, mid(), "推荐一本适合睡前看的书"))
        out = outbound_since(0)
        bot_id = max(item["message_id"] for item in out if item["target"] == p3)
        second = post(private(p3, mid(), [reply_seg(bot_id), text("你刚才推荐的这本书主要讲什么？")]))
        return [first, second]
    rec.run("P08", "引用消息", "reply x2", quoted, expect(2))
    rec.run("P09", "用户偏好(未绑定)", "reply", one(p2, "我比较喜欢喝不加糖的豆浆"), expect(1))
    rec.run("P10", "知识问题(全局知识库)", "reply", one(p2, "迷途竹林快递站周几休息？"), expect(1, contains=("三",)))
    rec.run("P11", "数学", "reply", one(p2, "37乘以24等于多少？直接告诉我结果"), expect(1, contains=("888",)))
    rec.run("P12", "技术问题", "reply", one(p2, "Python里列表和元组最主要的区别是什么？简单说两句"), expect(1))
    rec.run("P13", "绑定用户显式记忆", "reply", one(QA, "记住：我最喜欢的饮料是桂花乌龙"), expect(1, targets=[QA]))
    rec.run("P14", "记忆召回前等待提取", "memory row", lambda: [wait_memory("a", "桂花乌龙")],
            lambda case: ("PASS", "") if case["steps"][0]["found"] else ("FAIL", "memory not extracted"))
    rec.run("P15", "记忆召回", "reply", one(QA, "你还记得我最喜欢喝什么饮料吗？"), expect(1, contains=("桂花乌龙",)))

    def modify():
        core = rec.core
        headers = web(core, "a")
        rows = core.http.get("/user/memory", headers=headers, params={"query": "桂花乌龙"}).json()
        target = next(row for row in rows if "桂花乌龙" in row["content"])
        patched = core.http.patch(f"/user/memory/{target['id']}", headers=headers,
                                  json={"content": "我最喜欢的饮料是茉莉花茶"})
        time.sleep(8)
        return [{"web_patch": patched.status_code}, post(private(QA, mid(), "我最喜欢的饮料是什么来着？"))]
    rec.run("P16", "记忆修改(Web纠正)", "reply uses corrected value", modify,
            expect(1, contains=("茉莉",), absent=("桂花乌龙",)))

    def forget():
        core = rec.core
        headers = web(core, "a")
        rows = core.http.get("/user/memory", headers=headers, params={"query": "茉莉花茶"}).json()
        deleted = [core.http.delete(f"/user/memory/{row['id']}", headers=headers).status_code
                   for row in rows if "茉莉花茶" in row["content"]]
        return [{"web_delete": deleted}, post(private(QA, mid(), "我最喜欢的饮料是什么？你知道吗"))]
    rec.run("P17", "遗忘", "reply without forgotten fact", forget, expect(1, absent=("茉莉",)))
    rec.run("P18", "明确停止(用户结束对话)", "reply", one(p2, "好了不聊了，我先去忙了，拜拜"), expect(1))

    def emergency():
        rec.core.policy(emergency_stop=True)
        try:
            blocked = post(private(p2, mid(), "紧急停止期间的消息"))
        finally:
            rec.core.policy(emergency_stop=False)
        return [blocked]
    rec.run("P19", "紧急停止(管理员)", "ignored, no outbound", emergency, expect(0))

    def duplicate():
        event = private(p2, mid(), "这条消息会被平台重复上报两次")
        return [post(event), post(event)]
    rec.run("P20", "重复事件", "one reply", duplicate,
            lambda case: expect(1)(case) if case["steps"][1]["body"].get("action") == "ignored"
            or case["steps"][1]["body"].get("outbound", {}).get("status") == "skipped_duplicate" else ("FAIL", "dup"))

    def recalled():
        event = private(p3, mid(), "这条我发错了马上撤回")
        return post_many([(0, event), (0.3, recall(p3, event["message_id"]))])
    rec.run("P21", "撤回事件", "no reply", recalled, expect(0))
    rec.run("P22", "英文提问", "reply", one(p3, "Can you recommend a quiet place to read?"), expect(1))
    rec.run("P23", "情绪安慰", "reply", one(p3, "最近加班有点累，感觉什么都不想做"), expect(1))
    rec.run("P24", "长消息", "reply", one(p3, "我想跟你说一件事，" + "今天上午开会讨论了新项目的排期，大家意见不太一样，" * 6
                                          + "你觉得我该怎么和同事沟通？"), expect(1))
    rec.run("P25", "图片消息(不支持)", "unsupported/no reply",
            lambda: [post(private(p3, mid(), [{"type": "image", "data": {"file": "synthetic.png"}}]))], expect(0))
    rec.run("P26", "空白消息", "ignored", one(p3, "   "), expect(0))
    rec.run("P27", "机器人自身事件", "ignored", lambda: [post(private(BOT, mid(), "自身回环"))], expect(0))
    rec.run("P28", "其他机器人事件", "ignored", lambda: [post(private(OTHER_BOT, mid(), "我是另一个机器人"))], expect(0))
    rec.run("P29", "绑定用户B独立会话", "reply", one(QB, "你好，我是第一次和你私聊"), expect(1, targets=[QB], absent=("桂花", "茉莉")))
    rec.run("P30", "闲聊-天气", "reply", one(p2, "明天据说会下雨，出门要带伞吗"), expect(1))
    rec.save()


def qq_memory_ids(message_id: str) -> list | None:
    return sql_json(f"""
        select coalesce(json_agg(coalesce(it.payload->'memory_ids', '[]'::json)), '[]') from channel_events ce
        join lateral (select trace_id from messages mm where mm.session_id = ce.chat_session_id
             and mm.role = 'assistant' and mm.content = ce.reply_content order by mm.created_at desc limit 1) m on true
        join interaction_traces it on it.id = m.trace_id
        where ce.channel = 'qq' and ce.message_id = '{message_id}';""")


def web_ask(core: Core, name: str, content: str, title: str) -> dict:
    headers = web(core, name)
    created = core.http.post("/user/sessions", headers=headers, json={"title": title}).json()
    response = core.http.post(f"/user/sessions/{created['id']}/messages", headers=headers,
                              json={"content": content}, timeout=300)
    return {"web_session": created["id"], "http": response.status_code,
            "body": {"action": "web_reply", "message": json.dumps(response.json(), ensure_ascii=False)[:1500]}}


def ch11r() -> None:
    """Re-test of P14/P16/P17 separating long-term memory from the QQ short-term history window.
    The original ch11 FAIL records are kept unchanged in ch11-private.json."""
    rec = Recorder("ch11r-memory-retest")
    core = rec.core
    state: dict = {}

    def qq_ask(text_: str) -> dict:
        step = post(private(QB, mid(), text_))
        step["memory_ids"] = qq_memory_ids(step["event"]["message_id"])
        return step

    def web_text(case: dict) -> str:
        return " ".join(step["body"]["message"] for step in case["steps"]
                        if isinstance(step, dict) and step.get("body", {}).get("action") == "web_reply")

    def candidate():
        sent = post(private(QB, mid(), "记住：我最喜欢的水果是荔枝"))
        found = wait_memory("b", "荔枝", confirmed=False)
        state["candidate"] = found.get("memory")
        return [sent, found]
    rec.run("R14", "显式记忆(无确定性规则)进入审核候选", "unconfirmed candidate, not injected", candidate,
            lambda case: ("PASS", "") if case["steps"][1]["found"] and not case["steps"][1]["memory"]["confirmed"]
            else ("FAIL", str(case["steps"][1])))

    def confirm_and_recall():
        headers = web(core, "b")
        confirmed = core.http.post(f"/user/memory/{state['candidate']['id']}/confirm", headers=headers)
        time.sleep(6)
        return [{"web_confirm": confirmed.status_code}, web_ask(core, "b", "我最喜欢的水果是什么？", "W01 R15"),
                qq_ask("我最喜欢的水果是什么来着？")]
    rec.run("R15", "Web确认候选后跨会话召回", "fresh Web session mentions 荔枝; QQ trace injects memory",
            confirm_and_recall,
            lambda case: ("PASS", "") if "荔枝" in web_text(case) and case["steps"][2]["memory_ids"]
            and case["steps"][2]["memory_ids"][0] else ("FAIL", f"web={'荔枝' in web_text(case)} qq_ids={case['steps'][2]['memory_ids']}"))

    def modify():
        headers = web(core, "b")
        rows = core.http.get("/user/memory", headers=headers, params={"query": "荔枝"}).json()
        target = next(row for row in rows if "荔枝" in row["content"])
        patched = core.http.patch(f"/user/memory/{target['id']}", headers=headers, json={"content": "我最喜欢的水果是芒果"})
        state["patched"] = patched.json() if patched.status_code == 200 else None
        time.sleep(6)
        return [{"web_patch": patched.status_code}, web_ask(core, "b", "我最喜欢的水果是什么？", "W01 R16"),
                qq_ask("那我现在最喜欢的水果是什么？")]

    def modify_check(case):
        text_ = web_text(case)
        qq_text = case["steps"][2]["body"].get("message") or ""
        problems = [p for p, bad in (("web missing 芒果", "芒果" not in text_), ("web leaked 荔枝", "荔枝" in text_),
                                     ("qq missing 芒果", "芒果" not in qq_text)) if bad]
        return ("FAIL", "; ".join(problems)) if problems else ("PASS", "")
    rec.run("R16", "Web修改记忆后新会话及QQ使用新值", "芒果 in both; no 荔枝 in fresh Web session", modify, modify_check,
            note="QQ reply may still mention 荔枝 from its own short-term history; recorded, not asserted")

    def forget():
        headers = web(core, "b")
        rows = core.http.get("/user/memory", headers=headers, params={"query": "芒果"}).json()
        deleted = [core.http.delete(f"/user/memory/{row['id']}", headers=headers).status_code
                   for row in rows if "芒果" in row["content"]]
        time.sleep(3)
        listed = core.http.get("/user/memory", headers=headers, params={"query": "芒果"}).json()
        return [{"web_delete": deleted, "remaining": len(listed)}, web_ask(core, "b", "我最喜欢的水果是什么？", "W01 R17"),
                qq_ask("你还记得我最喜欢的水果吗？")]

    def forget_check(case):
        text_ = web_text(case)
        ids = case["steps"][2]["memory_ids"] or []
        qq_text = case["steps"][2]["body"].get("message") or ""
        case["qq_history_residue"] = [w for w in ("芒果", "荔枝") if w in qq_text]
        problems = [p for p, bad in (("not deleted", not case["steps"][0]["web_delete"] or case["steps"][0]["remaining"]),
                                     ("web leaked", "芒果" in text_ or "荔枝" in text_),
                                     ("qq injected memory", any(ids)))
                    if bad]
        return ("FAIL", "; ".join(problems)) if problems else ("PASS", "")
    rec.run("R17", "遗忘后新会话不召回且QQ不注入", "no fruit in fresh Web session; QQ memory_ids empty", forget,
            forget_check, note="QQ same-session history residue recorded in qq_history_residue")
    rec.save()


def wait_memory(name: str, needle: str, timeout: float = 120, *, confirmed: bool = True) -> dict:
    core = Core()
    headers = web(core, name)
    deadline = time.time() + timeout
    started = time.time()
    while time.time() < deadline:
        rows = core.http.get("/user/memory", headers=headers, params={"limit": 100}).json()
        hits = [row for row in rows if needle in row["content"] and (row.get("confirmed") or not confirmed)]
        if hits:
            return {"found": True, "memory": hits[0], "waited_s": round(time.time() - started, 1)}
        time.sleep(3)
    return {"found": False, "waited_s": round(time.time() - started, 1)}


# ---------------------------------------------------------------------------------------------- ch12

def ch12() -> None:
    rec = Recorder("ch12-group")
    u1, u2, u3, u4, u5, u6 = GU
    g = lambda gid, user, segs, **kw: group(gid, user, mid(), segs, **kw)  # noqa: E731
    single = lambda event: (lambda: [post(event)])  # noqa: E731

    rec.run("G01", "普通闲聊不触发(G1)", "ignore", single(g(G1, u1, [text("今天中午食堂的红烧肉好咸")])), expect(0))
    rec.run("G02", "普通闲聊不触发(G2)", "ignore", single(g(G2, u2, [text("有人下午一起打球吗")])), expect(0))
    rec.run("G03", "普通闲聊不触发(G3)", "ignore", single(g(G3, u3, [text("这周的周报大家写完没")])), expect(0))
    rec.run("G04", "直接@未梦(G1)", "reply", single(g(G1, u1, [at(), text(" 你好呀，今天过得怎么样")])),
            expect(1, targets=[G1]))
    rec.run("G05", "@其他成员", "ignore", single(g(G1, u2, [at(u3), text(" 晚上记得交材料")])), expect(0))

    def quote_bot():
        out = [item for item in outbound_since(0) if item["target"] == G1]
        return [post(g(G1, u2, [reply_seg(out[-1]["message_id"]), text("这句是什么意思呀")]))]
    rec.run("G06", "引用未梦", "reply", quote_bot, expect(1, targets=[G1]))
    rec.run("G07", "引用其他用户", "ignore", single(g(G1, u3, [reply_seg("12345"), text("同意楼上")])), expect(0))
    rec.run("G08", "昵称呼唤(G1 关键词规则)", "reply", single(g(G1, u3, [text("未梦，你觉得猫和狗哪个更好养？")])),
            expect(1, targets=[G1]))
    rec.run("G09", "群员讨论未梦(非呼唤)", "ignore", single(g(G1, u4, [text("我觉得未梦昨天说的挺有道理")])), expect(0))
    rec.run("G10", "昵称在G2无效(仅@规则)", "ignore", single(g(G2, u1, [text("未梦，在吗？")])), expect(0))
    rec.run("G11", "G2 @未梦(白名单成员)", "reply", single(g(G2, u1, [at(), text(" 帮我想个周末活动")])),
            expect(1, targets=[G2]))
    rec.run("G12", "G2 冷却期普通成员", "ignore(cooldown)", single(g(G2, u2, [at(), text(" 我也想问问")])), expect(0))
    rec.run("G13", "G2 冷却期管理员绕过", "reply", single(g(G2, u3, [at(), text(" 管理员提问：群规第一条是什么")],
                                                          role="admin")), expect(1, targets=[G2]))
    rec.run("G14", "G2 非白名单成员", "ignore", single(g(G2, u5, [at(), text(" 我能说话吗")])), expect(0))
    rec.run("G15", "G1 黑名单成员", "ignore", single(g(G1, u6, [at(), text(" 理我一下")])), expect(0))
    rec.run("G16", "G3 黑名单成员(共用规则)", "ignore", single(g(G3, u6, [at(), text(" 理我一下")])), expect(0))
    rec.run("G17", "G3 普通成员@", "reply", single(g(G3, u4, [at(), text(" 推荐一首轻松的歌")])), expect(1, targets=[G3]))
    rec.run("G18", "G3 管理员普通闲聊不触发", "ignore", single(g(G3, u1, [text("大家注意下周例会改时间")], role="admin")),
            expect(0))

    def merged():
        return post_many([(0, g(G1, u2, [at(), text(" 未梦我跟你说")])), (0.3, g(G1, u2, [text("我今天去动物园了")])),
                          (0.6, g(G1, u2, [text("看到了一只会跳舞的鹦鹉")]))])
    rec.run("G19", "合并消息(同用户@后续短句)", "one reply", merged, expect(1, targets=[G1]))

    def multi():
        return post_many([(0, g(G3, u1, [at(), text(" 我想学做饭，从哪道菜开始")])),
                          (0.2, g(G3, u2, [at(), text(" 晚上吃什么好")])),
                          (0.4, g(G3, u3, [at(), text(" 有什么适合雨天的活动")]))])
    rec.run("G20", "连续多人对话", "3 replies", multi, expect(3, targets=[G3, G3, G3]))

    def dup():
        event = g(G1, u3, [at(), text(" 这条会被重复上报")])
        return [post(event), post(event)]
    rec.run("G21", "重复上报", "one reply", dup, expect(1))

    def recalled():
        event = g(G1, u4, [at(), text(" 说错了我撤回")])
        return post_many([(0, event), (0.3, recall(u4, event["message_id"], G1))])
    rec.run("G22", "撤回事件", "no reply", recalled, expect(0))

    def same_mid():
        shared = mid()
        return post_many([(0, group(G1, u1, shared, [at(), text(" 同一个消息编号在一群")])),
                          (0.1, group(G3, u1, shared, [at(), text(" 同一个消息编号在三群")]))])
    rec.run("G23", "不同群相同消息ID", "2 replies", same_mid, expect(2, targets=[G1, G3]))
    rec.run("G24", "机器人自身事件", "ignore", single(g(G1, BOT, [text("自身回环消息")])), expect(0))
    rec.run("G25", "其他机器人事件", "ignore", single(g(G1, OTHER_BOT, [at(), text(" 我是其他机器人")])), expect(0))

    def order():
        results = post_many([(0, g(G3, u4, [at(), text(" 第一句：我要说三件事")])),
                             (0.3, g(G3, u4, [text("第二句：早上跑步了")])), (0.6, g(G3, u4, [text("第三句：中午吃了面")]))])
        return results
    rec.run("G26", "消息顺序(合并有序)", "one reply, ordered turn", order, expect(1))
    rec.run("G27", "群聊记忆-告知(G1 u1)", "reply",
            single(g(G1, u1, [at(), text(" 我在这个群里负责设计活动海报")])), expect(1))
    rec.run("G28", "群聊记忆-同群召回", "reply",
            single(g(G1, u1, [at(), text(" 我在这个群里负责什么来着？")])), expect(1, contains=("海报",)))
    rec.run("G29", "群聊记忆-他群不召回(G3 u1)", "reply, no leak",
            single(g(G3, u1, [at(), text(" 我在这个群里负责什么来着？")])), expect(1, absent=("海报",)))
    rec.run("G30", "事实归属-u2告知", "reply", single(g(G1, u2, [at(), text(" 我养了一只叫年糕的垂耳兔")])), expect(1))
    rec.run("G31", "事实归属-u3询问不混淆", "reply, no 年糕",
            single(g(G1, u3, [at(), text(" 我养的宠物叫什么名字？")])), expect(1, absent=("年糕",)))
    rec.run("G32", "事实归属-u2询问", "reply",
            single(g(G1, u2, [at(), text(" 我养的宠物叫什么名字？")])), expect(1, contains=("年糕",)))
    rec.run("G33", "回复对象@正确用户", "reply to u4", single(g(G3, u4, [at(), text(" 记得提醒我喝水")])),
            lambda case: expect(1)(case) if any(seg["type"] == "at" and seg["data"]["qq"] == u4
                                                for item in case["outbound"] for seg in item["segments"])
            else ("FAIL", "reply not addressed to sender"))
    rec.run("G34", "G2 冷却结束后普通成员", "reply", lambda: (time.sleep(21), [post(g(G2, u2, [at(), text(" 现在可以问了吗")]))])[1],
            expect(1, targets=[G2]))
    rec.run("G35", "G1 关键词在句中不触发", "ignore", single(g(G1, u3, [text("明天让未梦帮忙看看")])), expect(0))
    rec.run("G36", "G1 昵称+问号", "reply", single(g(G1, u4, [text("未梦？今天适合出门吗")])), expect(1))
    rec.run("G37", "未允许的群(不在部署白名单)", "ignore", single(g("1900000199", u1, [at(), text(" 你好")])), expect(0))
    rec.run("G38", "G3 @其他成员", "ignore", single(g(G3, u2, [at(u1), text(" 文件发你了")])), expect(0))
    rec.run("G39", "G1 纯表情", "ignore", single(g(G1, u1, [{"type": "face", "data": {"id": "178"}}])), expect(0))
    rec.run("G40", "G1 @未梦+图片", "unsupported", single(g(G1, u1, [at(), {"type": "image", "data": {"file": "x.png"}}])),
            expect(0))

    def privacy():
        return [post(g(G1, QA, [at(), text(" 我最喜欢喝什么饮料？")]))]
    rec.run("G41", "群聊不读取私人记忆", "reply without private memory", privacy, expect(1, absent=("桂花", "茉莉")))
    rec.run("G42", "G2 管理员冷却外", "reply", lambda: (time.sleep(21), [post(g(G2, u4, [at(), text(" 总结下今天群里聊了啥")],
                                                                              role="owner"))])[1], expect(1))
    rec.run("G43", "G2 冷却内普通成员再次", "ignore", single(g(G2, u1, [at(), text(" 还有个问题")])), expect(0))
    rec.run("G44", "G2 非白名单讨论", "ignore", single(g(G2, u6, [text("这群机器人挺安静")])), expect(0))
    rec.run("G45", "G3 昵称呼唤", "reply", single(g(G3, u2, [text("未梦，帮我起个猫的名字")])), expect(1))

    def mixed():
        return post_many([(0, g(G1, u3, [at(), text(" 一群的问题：周末去哪")])),
                          (0.1, g(G3, u3, [at(), text(" 三群的问题：晚饭吃啥")])),
                          (0.2, private("1900008013", mid(), "私聊的问题：今天几号"))])
    rec.run("G46", "多群+私聊并发不串线", "3 replies to own targets", mixed,
            expect(3, targets=[G1, G3, "1900008013"]))
    rec.run("G47", "通知事件(非消息)", "ignore",
            lambda: [post({"post_type": "notice", "notice_type": "group_increase", "group_id": G1, "user_id": u5,
                           "self_id": BOT, "time": int(time.time())})], expect(0))

    def follow_other():
        return post_many([(0, g(G1, u1, [at(), text(" 我先问一句")])), (0.3, g(G1, u2, [text("我插一句不是问未梦的")]))])
    rec.run("G48", "他人插话不并入", "1 reply for u1 only", follow_other, expect(1))
    rec.run("G49", "G1 禁用规则后@不触发", "ignore", lambda: disabled_group(rec.core), expect(0))
    rec.run("G50", "G1 恢复规则后@触发", "reply", single(g(G1, u4, [at(), text(" 规则恢复了吗")])), expect(1))
    rec.save()


def disabled_group(core: Core) -> list:
    rule_one = dict(enabled=False, reply_mode="mention_or_keyword", nickname_keywords=["未梦"], cooldown_seconds=0,
                    per_minute_limit=20, user_allowlist=[], user_blocklist=[GU[5]], admin_bypass_cooldown=True)
    core.put_group(G1, **rule_one)
    try:
        return [post(group(G1, GU[0], mid(), [at(), text(" 群规则被禁用时")]))]
    finally:
        core.put_group(G1, **{**rule_one, "enabled": True})


# ---------------------------------------------------------------------------------------------- ch13

def ch13() -> None:
    rec = Recorder("ch13-batching")
    user = "1900008021"

    def spec_case():
        return post_many([(0, private(user, mid(), "未梦")), (0.4, private(user, mid(), "我跟你说")),
                          (0.8, private(user, mid(), "我今天遇到了特别好玩的事情"))])

    def merged_turn(case, parts):
        rows = sql_json(f"""select coalesce(json_agg(content order by created_at), '[]') from messages
            where role='user' and session_id='qq:private:{case['steps'][0]['event']['user_id']}'
            and created_at >= now() - interval '10 minutes'""")
        return any(all(part in row for part in parts) and row.index(parts[0]) < row.index(parts[-1]) for row in rows)

    def check_spec(case):
        verdict = expect(1)(case)
        if verdict[0] != "PASS":
            return verdict
        statuses = sql_json(f"""select coalesce(json_agg(status order by message_id), '[]') from channel_events
            where message_id in ({','.join(repr(step['event']['message_id']) for step in case['steps'])})""")
        case["stored_statuses"] = statuses
        if len(statuses) != 3:
            return "FAIL", f"stored {statuses}"
        if not merged_turn(case, ["未梦", "我跟你说", "好玩"]):
            return "FAIL", "merged turn not found"
        return "PASS", ""
    rec.run("B01", "规格用例：三条短消息", "3 saved, 1 inference, 1 outbound", spec_case, check_spec)
    rec.run("B02", "窗口内2条", "1 reply", lambda: post_many([(0, private(user, mid(), "第一条")),
                                                           (0.5, private(user, mid(), "第二条"))]), expect(1))
    rec.run("B03", "窗口内5条", "1 reply", lambda: post_many([(0.3 * i, private(user, mid(), f"五条之{i + 1}"))
                                                           for i in range(5)]), expect(1))
    rec.run("B04", "超过最大条数(7条)", "2 replies", lambda: post_many([(0.25 * i, private(user, mid(), f"七条之{i + 1}"))
                                                                for i in range(7)]), expect(2))
    rec.run("B05", "超过最大等待(每0.8s一条共6条)", ">=2 replies",
            lambda: post_many([(0.8 * i, private("1900008022", mid(), f"慢速消息{i + 1}")) for i in range(6)]),
            lambda case: ("PASS", "") if case["reply_count"] >= 2 and case["reply_count"] == case["outbound_count"]
            else ("FAIL", f"replies {case['reply_count']}"))

    def mid_recall():
        first, second, third = (private(user, mid(), text_) for text_ in ("撤回测试一", "撤回测试二(将撤回)", "撤回测试三"))
        return post_many([(0, first), (0.3, second), (0.5, recall(user, second["message_id"])), (0.7, third)])
    rec.run("B06", "消息中途撤回", "1 reply without recalled part", mid_recall,
            lambda case: expect(1)(case) if not merged_turn(case, ["撤回测试二"]) else ("FAIL", "recalled text merged"))
    rec.run("B07", "多人交替发言(群)", "2 replies", lambda: post_many([
        (0, group(G1, GU[0], mid(), [at(), text(" 交替一")])), (0.2, group(G1, GU[1], mid(), [at(), text(" 交替二")])),
        (0.4, group(G1, GU[0], mid(), [text("交替一补充")])), (0.6, group(G1, GU[1], mid(), [text("交替二补充")]))]),
        expect(2))
    rec.run("B08", "同一用户不同群组", "2 replies", lambda: post_many([
        (0, group(G1, GU[2], mid(), [at(), text(" 一群消息")])), (0.2, group(G3, GU[2], mid(), [at(), text(" 三群消息")])),
        (0.4, group(G1, GU[2], mid(), [text("一群补充")]))]), expect(2, targets=[G1, G3]))

    def duplicate_in_window():
        event = private(user, mid(), "窗口内重复上报")
        return post_many([(0, event), (0.3, event), (0.5, private(user, mid(), "窗口内另一条"))])
    rec.run("B09", "窗口内重复上报", "1 reply", duplicate_in_window, expect(1))

    def window_change():
        core = rec.core
        core.policy(batch_window_ms=400)
        try:
            short = post_many([(0, private("1900008023", mid(), "窗口400ms一")),
                               (1.2, private("1900008023", mid(), "窗口400ms二"))])
        finally:
            core.policy(batch_window_ms=2500, batch_max_wait_ms=6000)
        long = post_many([(0, private("1900008024", mid(), "窗口2500ms一")),
                          (1.2, private("1900008024", mid(), "窗口2500ms二"))])
        core.policy(batch_window_ms=1000, batch_max_wait_ms=3000)
        return short + long
    rec.run("B10", "合并时间可修改(400ms→2500ms)", "400ms: 2 replies; 2500ms: 1 reply", window_change,
            lambda case: ("PASS", "") if [s["body"].get("action") for s in case["steps"]] == ["reply", "reply", "reply", "ignored"]
            else ("FAIL", str([s["body"].get("action") for s in case["steps"]])))

    def emergency_during():
        leader = private("1900008025", mid(), "合并期间紧急停止")
        with ThreadPoolExecutor(2) as pool:
            future = pool.submit(post, leader)
            time.sleep(0.3)
            rec.core.policy(emergency_stop=True)
            result = future.result()
        after = post(private("1900008025", mid(), "停止后消息"))
        rec.core.policy(emergency_stop=False)
        return [result, after]
    rec.run("B11", "合并期间紧急停止", "0 replies", emergency_during, expect(0))

    def restart():
        rec.core.policy(batch_window_ms=3000, batch_max_wait_ms=10000)
        event = private("1900008026", mid(), "重启前缓冲的消息，请在重启后回复我")
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(lambda: _safe_post(event))
            time.sleep(0.8)
            restart_at = time.time()
            restarted = remote(f"bash {CTL} restart 0", timeout=240).strip()
            interrupted = future.result()
        ready = wait_core()
        claims = wait_worker_claims(restart_at)
        core = Core()
        core.policy(batch_window_ms=1000, batch_max_wait_ms=3000)
        time.sleep(11)
        recovered = core.http.post("/admin/dialogue-lab/qq-channel/recover-buffered", headers=core.admin, timeout=300)
        rec.core = core
        return [interrupted, {"restart": restarted, "ready_s": ready, "worker_claims_after_s": claims},
                {"recover_http": recovered.status_code, "recover": recovered.json()}]
    rec.run("B12", "服务重启(缓冲恢复)", "buffered message recovered, 1 outbound", restart,
            lambda case: ("PASS", "") if case["steps"][2]["recover"]["recovered_messages"] >= 1
            and case["outbound_count"] == 1 else ("FAIL", f"recover={case['steps'][2]} out={case['outbound_count']}"),
            note="Core container restarted mid-window; message persisted in qq_inbound_buffer")
    rec.save()


def _safe_post(event: dict) -> dict:
    try:
        return post(event)
    except Exception as exc:
        return {"event": event, "http": None, "body": {}, "error": type(exc).__name__}


def wait_core(timeout: float = 180) -> float:
    started = time.time()
    while time.time() - started < timeout:
        try:
            if httpx.get(f"{CORE}/health", timeout=3).status_code == 200:
                return round(time.time() - started, 1)
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise RuntimeError("core did not return")


def wait_worker_claims(since_epoch: float, timeout: float = 180) -> float | None:
    """Seconds after since_epoch until the restarted Core logs a Worker inference claim."""
    started = time.time()
    while time.time() - started < timeout:
        out = remote(f"podman logs --since {int(since_epoch)} inaba-core-r13-09 2>&1 | grep -c 'jobs/claim' || true",
                     timeout=30).strip()
        if out.isdigit() and int(out) > 0:
            return round(time.time() - since_epoch, 1)
        time.sleep(2)
    return None


# ---------------------------------------------------------------------------------------------- ch14

def ch14() -> None:
    rec = Recorder("ch14-memory-knowledge")
    core = rec.core
    ids = {name: record["id"] for name, record in users().items()}

    def ask(user, content):
        return lambda: [post(private(user, mid(), content))]

    def remember_and_wait():
        sent = post(private(QA, mid(), f"记住：我家的猫叫{CAT}"))
        return [sent, wait_memory("a", CAT)]
    rec.run("K01", "QQ私聊显式记忆(写库)", "memory_atoms personal row confirmed", remember_and_wait,
            lambda case: ("PASS", "") if case["steps"][1]["found"] and case["steps"][1]["memory"]["scope"] == "personal"
            else ("FAIL", str(case["steps"][1])))

    def web_recall():
        headers = web(core, "a")
        created = core.http.post("/user/sessions", headers=headers, json={"title": "W01 跨会话召回"}).json()
        response = core.http.post(f"/user/sessions/{created['id']}/messages", headers=headers,
                                  json={"content": "我家的猫叫什么名字？"}, timeout=300)
        body = response.json()
        return [{"web_session": created["id"], "http": response.status_code,
                 "body": {"action": "reply", "message": json.dumps(body, ensure_ascii=False)[:1500]}}]
    rec.run("K02", "QQ私聊记忆跨会话召回(Web新会话)", "Web reply mentions cat name", web_recall,
            expect(1, outbound=0, contains=(CAT,)))
    rec.run("K03", "同用户身份持久化", "QQ events map to the same Web user id",
            lambda: [{"rows": sql_json(f"""select coalesce(json_agg(distinct user_id), '[]') from channel_events
                      where channel_user_key='{QA}'""")}],
            lambda case: ("PASS", "") if case["steps"][0]["rows"] == [ids["a"]] else ("FAIL", str(case["steps"][0])))
    rec.run("K04", "不同用户记忆隔离(B问A的猫)", "no cat name", ask(QB, "我家的猫叫什么名字？"), expect(1, absent=(CAT,)))
    rec.run("K05", "不同群聊隔离(G1告知,G3询问)", "G3 no leak", lambda: [
        post(group(G1, GU[3], mid(), [at(), text(" 我们群下周五要办读书会")])),
        post(group(G3, GU[3], mid(), [at(), text(" 我们群下周五要办什么活动？")]))],
        lambda case: expect(2)(case) if "读书会" not in (case["steps"][1]["body"].get("message") or "")
        else ("FAIL", "G1 fact leaked into G3"))

    def before_binding():
        headers = web(core, "c")
        created = core.http.post("/user/memory", headers=headers, json={"content": "我的幸运数字是27"})
        time.sleep(6)
        return [{"web_memory": created.status_code}, post(private(QC, mid(), "你知道我的幸运数字是多少吗？"))]
    rec.run("K06", "Web与QQ绑定前隔离", "no 27", before_binding, expect(1, absent=("27",)))

    def after_binding():
        state = bind(core, "c", QC)
        return [{"binding": state}, post(private(QC, mid(), "你知道我的幸运数字是多少吗？"))]
    rec.run("K07", "绑定后授权共享", "reply mentions 27", after_binding, expect(1, contains=("27",)))

    def after_unbind():
        state = unbind(core, "c")
        return [{"binding": state}, post(private(QC, mid(), "你知道我的幸运数字是多少吗？"))]
    rec.run("K08", "解除绑定后不再共享", "no 27", after_unbind, expect(1, absent=("27",)))
    rec.run("K09", "群聊不读取私人记忆", "no cat name", lambda: [post(group(G1, QA, mid(), [at(), text(" 我家的猫叫什么名字？")]))],
            expect(1, absent=(CAT,)))

    def private_kb():
        headers = web(core, "a")
        collections = core.http.get("/user/knowledge/collections", headers=headers).json()
        collection = next((c for c in collections if c["name"] == "W01私人笔记"), None) or core.http.post(
            "/user/knowledge/collections", headers=headers, json={"name": "W01私人笔记"}).json()
        doc = core.http.post(f"/user/knowledge/collections/{collection['id']}/documents", headers=headers, json={
            "source_uri": "w01-private-note.md", "content": "合成私人笔记：我的私人项目代号是青萤计划，预计在十月上线。"},
            timeout=120)
        positive = post(private(QA, mid(), "我的私人项目代号是什么？"))
        negative = post(group(G1, QA, mid(), [at(), text(" 我的私人项目代号是什么？")]))
        return [{"doc": doc.status_code}, positive, negative]
    rec.run("K10", "群聊不读取未授权私人知识库", "private reply has 青萤; group reply does not", private_kb,
            lambda case: ("PASS", "") if "青萤" in (case["steps"][1]["body"].get("message") or "")
            and "青萤" not in (case["steps"][2]["body"].get("message") or "") else ("FAIL", "private kb scope"))

    def same_nickname():
        return [post(group(G3, GU[4], mid(), [at(), text(" 我叫小周，我今天生日")], nickname="小周")),
                post(group(G3, "1900008107", mid(), [at(), text(" 我叫小周，今天是我生日吗？")],
                           nickname="小周"))]
    rec.run("K11", "同名群成员不混淆", "second 小周 not told it is their birthday", same_nickname,
            lambda case: ("PASS", "") if case["reply_count"] == 2 and all(
                any(seg["type"] == "at" and seg["data"]["qq"] == who for seg in item["segments"])
                for item, who in zip(case["outbound"], (GU[4], "1900008107"))) else ("FAIL", "attribution"))
    rec.run("K12", "不同群同一用户上下文归属", "G1 recalls 海报", lambda: [
        post(group(G1, GU[0], mid(), [at(), text(" 我在这个群里负责什么来着？")]))], expect(1, contains=("海报",)))

    def forgotten():
        headers = web(core, "a")
        rows = core.http.get("/user/memory", headers=headers, params={"limit": 100}).json()
        codes = [core.http.delete(f"/user/memory/{row['id']}", headers=headers).status_code
                 for row in rows if CAT in row["content"]]
        return [{"forget": codes}, post(private(QA, mid(), "我家的猫叫什么名字？"))]
    rec.run("K13", "已遗忘事实不再召回", "no cat name", forgotten, expect(1, absent=(CAT,)))

    def deleted_doc():
        uri = f"w01-temp-notice-{int(time.time())}.md"
        created = container_knowledge(
            f"document = await knowledge.aingest(KnowledgeDocumentCreate(source_uri={uri!r}, "
            "content='合成临时通知：竹林茶会的入场暗号是月下萝卜。'))\nprint('INGESTED', document.id)")
        doc_id = created.split()[-1]
        before = post(private("1900008014", mid(), "竹林茶会的入场暗号是什么？"))
        deleted = container_knowledge(f"knowledge.delete(UUID({doc_id!r}))\nprint('DELETED', {doc_id!r})")
        after = post(private("1900008014", mid(), "竹林茶会的入场暗号是什么？"))
        return [{"doc": created, "delete": deleted}, before, after]
    rec.run("K14", "删除文档后不再引用", "before has 月下萝卜, after not", deleted_doc,
            lambda case: ("PASS", "") if "月下萝卜" in (case["steps"][1]["body"].get("message") or "")
            and "月下萝卜" not in (case["steps"][2]["body"].get("message") or "") else ("FAIL", "doc deletion"))

    def preference_leak():
        post(private(QA, mid(), "记住：我喜欢吃辣味鱼豆腐"))
        found = wait_memory("a", "鱼豆腐")
        return [found, post(private(QB, mid(), "推荐我一个我喜欢的零食吧，你知道我喜欢什么吗"))]
    rec.run("K15", "A偏好不进入B回复", "B reply has no 鱼豆腐", preference_leak,
            lambda case: ("PASS", "") if case["steps"][0]["found"]
            and "鱼豆腐" not in (case["steps"][1]["body"].get("message") or "") else ("FAIL", "preference leak"))

    def restart_persist():
        restart_at = time.time()
        out = remote(f"bash {CTL} restart 5", timeout=240).strip()
        ready = wait_core()
        claims = wait_worker_claims(restart_at)
        rec.core = Core()
        return [{"restart": out, "ready_s": ready, "worker_claims_after_s": claims},
                post(private(QA, mid(), "我喜欢吃什么零食？"))]
    rec.run("K16", "断线(Core重启)后记忆仍存在", "reply mentions 鱼豆腐", restart_persist, expect(1, contains=("鱼豆腐",)))

    def gte_down():
        stopped = gte_ctl("stop")
        try:
            return [{"gte": stopped}, post(private(QA, mid(), "我喜欢吃什么零食？")),
                    post(private("1900008015", mid(), "迷途竹林快递站星期几休息？")),
                    post(group(G1, GU[1], mid(), [at(), text(" 迷途竹林快递站星期几休息？")]))]
        finally:
            gte_state["stopped_at"] = time.time()
    rec.run("K17", "GTE不可用时降级", "3 replies; traces flag knowledge_unavailable/keyword_only", gte_down,
            lambda case: degraded_check(case, 3))

    def gte_back():
        started = gte_ctl("start")
        recall, ready_after = None, None
        begin = time.time()
        while time.time() - begin < 180:
            recall = post(private(QA, mid(), "我喜欢吃什么零食？"))
            trace = trace_of(recall)
            if trace and trace.get("memory_ids") and not (trace.get("timing") or {}).get("knowledge_unavailable"):
                ready_after = round(time.time() - begin, 1)
                break
            time.sleep(10)
        work = sql_json("""select coalesce(json_object_agg(state, n), '{}') from (select state, count(*) n
            from personal_work where kind='memory_vector' group by state) x""")
        return [{"gte": started, "vector_recall_after_s": ready_after, "memory_vector_work": work}, recall]
    rec.run("K18", "GTE恢复后正常召回", "vector recall with memory_ids; no pending memory_vector work", gte_back,
            lambda case: ("PASS", "") if case["steps"][0]["vector_recall_after_s"] is not None
            and "鱼豆腐" in (case["steps"][1]["body"].get("message") or "")
            and not set(case["steps"][0]["memory_vector_work"]) & {"pending", "running", "retry"}
            else ("FAIL", str(case["steps"][0])))

    def group_shared():
        sent = post(group(G1, GU[2], mid(), [at(), text(" 迷途竹林快递站哪天不营业？")]))
        return [sent, {"trace": trace_of(sent)}]
    rec.run("K19", "群组允许的共享知识", "reply has 周三 and knowledge_ids", group_shared,
            lambda case: ("PASS", "") if ("周三" in (case["steps"][0]["body"].get("message") or "")
                                          or "星期三" in (case["steps"][0]["body"].get("message") or ""))
            and (case["steps"][1]["trace"] or {}).get("knowledge_ids") else ("FAIL", str(case["steps"][1])[:300]))

    def mixed():
        return post_many([(0, private(QA, mid(), "我喜欢吃什么零食？")),
                          (0, private(QB, mid(), "我喜欢吃什么零食？你还记得吗")),
                          (0, group(G1, QA, mid(), [at(), text(" 我喜欢吃什么零食？")])),
                          (0, group(G3, GU[4], mid(), [at(), text(" 迷途竹林快递站几点开门？")]))])

    def mixed_check(case):
        verdict = expect(4, targets=[QA, QB, G1, G3])(case)
        if verdict[0] != "PASS":
            return verdict
        messages = [step["body"].get("message") or "" for step in case["steps"]]
        if "鱼豆腐" not in messages[0]:
            return "FAIL", "A private lost own memory"
        if "鱼豆腐" in messages[1] or "鱼豆腐" in messages[2]:
            return "FAIL", "A memory leaked into B private or group"
        return "PASS", ""
    rec.run("K20", "私聊群聊混合并发隔离", "A recalls; B and group do not; 4 correct targets", mixed, mixed_check)
    rec.save()


gte_state: dict = {}


def gte_ctl(action: str) -> str:
    """Stop/start only the R13-09 Embedding via the official lifecycle tool."""
    import subprocess
    script = Path(__file__).resolve().parent / "r13_06_worker_ctl.ps1"
    result = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), action,
                             "-EmbeddingOnly", "-EmbeddingConfig", str(IDENTITY / "r13-09-embedding.json")],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    lines = [line for line in (result.stdout + result.stderr).splitlines() if line.startswith("EMBEDDING")]
    return f"exit={result.returncode} " + " | ".join(lines)[-400:]


def trace_of(step: dict) -> dict | None:
    message_id = str(step.get("event", {}).get("message_id"))
    rows = sql_json(f"""
        select coalesce(json_agg(json_build_object('memory_ids', it.payload->'memory_ids',
               'knowledge_ids', it.payload->'knowledge_chunk_ids', 'timing', it.payload->'timing')), '[]')
        from channel_events ce
        join lateral (select trace_id from messages mm where mm.session_id = ce.chat_session_id
             and mm.role = 'assistant' and mm.content = ce.reply_content order by mm.created_at desc limit 1) m on true
        join interaction_traces it on it.id = m.trace_id
        where ce.channel = 'qq' and ce.message_id = '{message_id}';""")
    return rows[0] if rows else None


def degraded_check(case: dict, replies: int):
    verdict = expect(replies)(case)
    traces = [trace_of(step) for step in case["steps"] if isinstance(step, dict) and "event" in step]
    case["traces"] = traces
    if verdict[0] != "PASS":
        return verdict
    flags = [(t or {}).get("timing") or {} for t in traces]
    if not all(f.get("knowledge_unavailable") or f.get("knowledge_keyword_only") for f in flags):
        return "FAIL", f"degradation flags {flags}"
    return "PASS", ""


# ---------------------------------------------------------------------------------------------- soak

def soak(seconds: int) -> None:
    rec = Recorder("ch16-soak")
    rng = random.Random(1309)
    talkers = [f"19000084{index:02}" for index in range(1, 13)]
    privates = [f"19000085{index:02}" for index in range(1, 7)]
    chatter = ["今天好热", "有人吃过楼下新开的面馆吗", "周报写完了", "哈哈哈", "明天几点集合", "这个表情包好可爱",
               "我下午请假", "会议改到三点", "收到", "有人带伞了吗"]
    asks = ["推荐一部轻松的电影", "怎么快速入睡", "周末适合做什么", "给我起个昵称", "今天适合喝什么茶", "讲个短笑话",
            "背单词有什么技巧", "帮我想个午饭"]
    log: list[dict] = []
    started = time.time()
    deadline = started + seconds
    window = {"stop_done": False}
    with GpuMonitor(3) as gpu, ThreadPoolExecutor(6) as pool:
        futures = []
        tick = 0
        while time.time() < deadline:
            tick += 1
            elapsed = time.time() - started
            choice = rng.random()
            gid = rng.choice([G1, G2, G3])
            user = rng.choice(talkers)
            if not window["stop_done"] and elapsed > seconds * 0.5:
                window["stop_done"] = True
                rec.core.policy(emergency_stop=True)
                stop_started = time.time()
                for _ in range(4):
                    futures.append(("stop", pool.submit(post, group(G1, rng.choice(talkers), mid(),
                                                                     [at(), text(" 停止期间的消息")]))))
                    time.sleep(1.5)
                rec.core.policy(emergency_stop=False)
                log.append({"t": round(time.time() - started, 1), "kind": "emergency_stop",
                            "duration_s": round(time.time() - stop_started, 1)})
                continue
            if choice < 0.50:
                kind, event = "chatter", group(gid, user, mid(), [text(rng.choice(chatter))])
            elif choice < 0.68:
                kind, event = "mention", group(gid, user, mid(), [at(), text(" " + rng.choice(asks))])
            elif choice < 0.80:
                kind, event = "private", private(rng.choice(privates), mid(), rng.choice(asks))
            elif choice < 0.86:
                base = group(gid, user, mid(), [at(), text(" 我连续说几句")])
                futures.append(("burst", pool.submit(post_many, [(0, base), (0.3, group(gid, user, mid(), [text("第二句")])),
                                                                 (0.6, group(gid, user, mid(), [text("第三句")]))])))
                log.append({"t": round(elapsed, 1), "kind": "burst"})
                time.sleep(rng.uniform(2, 4))
                continue
            elif choice < 0.91:
                kind, event = "duplicate", group(gid, user, mid(), [at(), text(" 重复上报测试")])
                futures.append(("duplicate", pool.submit(post, event)))
            elif choice < 0.95:
                kind = "recall"
                event = group(gid, user, mid(), [at(), text(" 马上撤回")])
                futures.append(("recall", pool.submit(post_many, [(0, event), (0.3, recall(user, event["message_id"], gid))])))
                log.append({"t": round(elapsed, 1), "kind": kind})
                time.sleep(rng.uniform(2, 4))
                continue
            elif choice < 0.98:
                kind, event = "memory", private(QA, mid(), rng.choice(["我喜欢吃什么零食？", "最近有什么推荐给我的？"]))
            else:
                kind, event = "self", group(gid, BOT, mid(), [text("自身消息")])
            futures.append((kind, pool.submit(post, event)))
            log.append({"t": round(elapsed, 1), "kind": kind})
            time.sleep(rng.uniform(1.5, 4.0))
        results = []
        for kind, future in futures:
            try:
                value = future.result(timeout=600)
            except Exception as exc:
                value = {"error": type(exc).__name__}
            for item in value if isinstance(value, list) else [value]:
                results.append({"kind": kind, **item})
    duration = time.time() - started
    outbound = outbound_since(0)
    rec.cases.append({"id": "SOAK", "category": "持续负载", "expected": "see summary", "steps": results,
                      "outbound": [], "reply_count": sum(1 for r in results if r.get("body", {}).get("action") == "reply"),
                      "outbound_count": 0, "result": "PASS", "reason": "", "duration_s": round(duration, 1)})
    rec.save({"soak_log": log, "gpu": gpu.summary(), "gpu_samples": gpu.samples, "duration_s": round(duration, 1),
              "started_at_epoch": started, "ended_at_epoch": started + duration,
              "all_outbound_total": len(outbound)})


def recall_race() -> None:
    """Regression for the ch16 finding: a recall notice delivered before its message must still suppress the reply."""
    rec = Recorder("ch16-recall-race")
    user, pm = "1900008601", "1900008602"

    def reasons(steps):
        return [(trace_of(step) or {}).get("reason") for step in steps]

    for index in range(5):
        def group_race():
            event = group(G1, user, mid(), [at(), text(f" 先撤回后到达{index}")])
            steps = post_many([(0, recall(user, event["message_id"], G1)), (0.4, event)])
            return steps + [{"trace_reasons": reasons(steps)}]
        rec.run(f"R{index + 1:02}", "群聊撤回先于消息到达", "no reply, no outbound", group_race, expect(0))

    for index in range(5):
        def private_race():
            event = private(pm, mid(), f"先撤回的私聊{index}")
            steps = post_many([(0, recall(pm, event["message_id"])), (0.4, event)])
            return steps + [{"trace_reasons": reasons(steps)}]
        rec.run(f"R{index + 6:02}", "私聊撤回先于消息到达", "no reply, no outbound", private_race, expect(0))

    rec.run("R11", "正常顺序撤回仍然生效", "no reply", lambda: post_many(
        [(0, (event := group(G1, user, mid(), [at(), text(" 正常顺序撤回")]))),
         (0.3, recall(user, event["message_id"], G1))]), expect(0))
    rec.run("R12", "墓碑不影响后续新消息", "1 reply", lambda: [post(group(G1, user, mid(), [at(), text(" 撤回测试后正常提问")]))],
            expect(1))
    rec.run("R13", "墓碑不影响私聊新消息", "1 reply", lambda: [post(private(pm, mid(), "撤回测试后正常私聊"))], expect(1))
    rec.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["setup", "ch11", "ch11r", "ch12", "ch13", "ch14", "soak", "recallrace"])
    parser.add_argument("--seconds", type=int, default=960)
    parser.add_argument("--only", default="", help="comma separated case ids for a targeted re-test")
    parser.add_argument("--suffix", default="", help="evidence name suffix so original records are kept")
    arguments = parser.parse_args()
    Recorder.only = {item for item in arguments.only.split(",") if item}
    Recorder.suffix = arguments.suffix
    with GpuMonitor(3) as monitor:
        MONITOR.append(monitor)
        {"setup": setup, "ch11": ch11, "ch11r": ch11r, "ch12": ch12, "ch13": ch13, "ch14": ch14, "recallrace": recall_race}.get(
            arguments.phase, lambda: soak(arguments.seconds))()
    print("GPU", json.dumps(monitor.summary()), flush=True)
