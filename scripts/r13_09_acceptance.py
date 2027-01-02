"""Run independently identified synthetic cases and update the existing workbook in place."""

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

import httpx
from openpyxl import load_workbook


def cases():
    bot = "1900000000"
    for index in range(30):
        kind, wire = divmod(index, 3)
        user = f"190000{1000 + index}"
        event = {
            "post_type": "message", "message_type": "private", "user_id": user,
            "self_id": bot, "message_id": str(11000 + index),
        }
        content = (
            "synthetic plain", "synthetic 中文", "synthetic\nmultiline", "",
            "    ", "[CQ:image,file=synthetic]", "synthetic self",
            "synthetic non-message", "synthetic invalid user", "x" * 257,
        )[kind]
        if wire == 0:
            event["message"] = content
        elif wire == 1:
            event["message"] = (
                [{"type": "image", "data": {"file": "synthetic"}}] if kind == 5
                else [{"type": "text", "data": {"text": content}}]
            )
        else:
            event["raw_message"] = content
        if kind == 6:
            event["self_id"] = user
        if kind == 7:
            event["post_type"] = "meta_event"
        if kind == 8:
            event["user_id"] = "not-a-number"
        yield f"DM-{index + 1:03}", event, (
            "reply" if kind in {0, 1, 2, 9} else "unsupported" if kind == 5 else "ignored"
        )
    for index in range(40):
        kind, variant = divmod(index, 5)
        user = f"190000{2000 + index}"
        group = "1900000100" if variant % 2 == 0 else "1900000101"
        mention = [{"type": "at", "data": {"qq": bot}}]
        body = [{"type": "text", "data": {"text": f"synthetic group {variant}"}}]
        group_event = {
            "post_type": "message", "message_type": "group", "user_id": user, "self_id": bot,
            "message_id": str(12000 + index), "group_id": group, "message": mention + body,
        }
        match kind:
            case 1:
                group_event["message"] = body
            case 2:
                group_event["group_id"] = f"190000{3000 + variant}"
            case 3:
                group_event["sub_type"] = "anonymous"
            case 4:
                group_event["sender"] = {"role": "bot"}
            case 5:
                group_event["message"] = f"[CQ:at,qq={bot}]quoted [CQ:reply,id={variant + 1}]"
            case 6:
                group_event["message"] = mention + [{"type": "image", "data": {"file": "synthetic"}}]
            case 7:
                del group_event["group_id"]
        yield f"GROUP-{index + 1:03}", group_event, (
            "reply" if kind in {0, 5} else "unsupported" if kind == 6 else "ignored"
        )


def observed(event, *, include_turns=False):
    fields = "status, outbound_status"
    if include_turns:
        fields += """, (
            select json_agg(content) from messages
            where session_id=channel_events.chat_session_id and role='user'
        ) as turns"""
    query = """
        select coalesce(json_agg(events), '[]') from (
            select """ + fields + """ from channel_events
            where channel='qq' and channel_user_key=:'who' and message_id=:'mid'
        ) as events;
    """
    result = subprocess.run([
        "podman", "exec", "-i", "wmtewi-r13-09-r1-pg", "psql", "-XAt",
        "-U", "r1309", "-d", "r1309", "-v", "ON_ERROR_STOP=1",
        "-v", f"who={event['user_id']}", "-v", f"mid={event['message_id']}",
    ], input=query, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


async def batch_case(client, ws, row):
    path = "/channels/qq/onebot/events"
    first, second, third = [
        {
            "post_type": "message", "message_type": "private", "user_id": "1900003401",
            "self_id": "1900000000", "message_id": str(13400 + index), "message": value,
        }
        for index, value in enumerate(("first", "second", "third"))
    ]
    leader = asyncio.create_task(client.post(path, json=first))
    await asyncio.sleep(0.2)
    middle = await client.post(path, json=second)
    tail = await client.post(path, json=third)
    lead = await leader
    replay = await client.post(path, json=second)
    records = [observed(event) for event in (first, second, third)]
    turns = observed(first, include_turns=True)
    passed = (
        all(response.status_code == 200 for response in (lead, middle, tail, replay))
        and lead.json().get("message") == "R13-09 synthetic reply"
        and lead.json().get("outbound") == {"enabled": False, "status": "disabled"}
        and all(response.json() == {"action": "ignored"} for response in (middle, tail, replay))
        and records == [
            [{"status": "GENERATED", "outbound_status": "disabled"}],
            [{"status": "MERGED", "outbound_status": None}],
            [{"status": "MERGED", "outbound_status": None}],
        ]
        and len(turns) == 1 and turns[0]["turns"] == ["first\nsecond\nthird"]
    )
    values = (
        json.dumps([first, second, third, second]), "R1 PostgreSQL; window=1000ms; outbound disabled",
        "One ordered reply; persist all original IDs; suppress replay", f"{records}; {turns}",
        str(lead.json().get("message") == "R13-09 synthetic reply").lower(),
        str(lead.json().get("action") == "reply").lower(), "qq-private-session", "none",
        "PASS" if passed else "FAIL", "" if passed else "Unexpected webhook response or persisted state",
    )
    for column, value in enumerate(values, start=3):
        ws.cell(row, column).value = value
    return values[-2]


async def dedup_case(client, ws, row, index):
    user = f"190000{4000 + index}"
    event = {
        "post_type": "message", "message_type": "private", "user_id": user,
        "self_id": "1900000000", "message_id": str(14000 + index), "message": "original " + "x" * 257,
    }
    replay_event = {**event, "message": f"replayed variant {index}"}
    if index % 2:
        responses = await asyncio.gather(*(
            client.post("/channels/qq/onebot/events", json=item) for item in (event, replay_event)
        ))
    else:
        responses = [await client.post("/channels/qq/onebot/events", json=item) for item in (event, replay_event)]
    records = observed(event, include_turns=True)
    replies = [response.json() for response in responses]
    outbound_statuses = [reply.get("outbound", {}).get("status") for reply in replies]
    one_turn = len(records) == 1 and records[0]["turns"] in ([event["message"]], [replay_event["message"]])
    passed = (
        all(response.status_code == 200 for response in responses)
        and outbound_statuses.count("disabled") == 1
        and all(status in {"disabled", "skipped_duplicate", None} for status in outbound_statuses)
        and one_turn and records[0]["status"] == "GENERATED"
    )
    values = (
        json.dumps([event, replay_event]), f"R1 isolated candidate; {'overlapping' if index % 2 else 'sequential'} callbacks",
        "Same event key produces exactly one persisted user turn", str(records),
        str(one_turn).lower(), str("disabled" in outbound_statuses).lower(),
        "qq-private-session", "none", "PASS" if passed else "FAIL",
        "" if passed else f"unexpected callbacks: {replies}",
    )
    for column, value in enumerate(values, start=3):
        ws.cell(row, column).value = value
    return values[-2]


async def security_case(client, ws, row, index):
    path, verb = (
        ("/channels/qq/onebot/events", "POST"),
        ("/admin/dialogue-lab/qq-channel/policy", "GET"),
        ("/admin/dialogue-lab/qq-channel/events", "GET"),
        ("/admin/dialogue-lab/qq-channel/bindings/challenges", "POST"),
    )[index // 5]
    name, credential = (
        ("missing", None), ("wrong scheme", "Basic c3ludGhldGlj"),
        ("invalid bearer", "Bearer synthetic-invalid"),
        ("missing bearer token", "Bearer"), ("wrong token case", "Bearer SYNTHETIC-INVALID"),
    )[index % 5]
    event = {
        "post_type": "message", "message_type": "private", "user_id": f"190000{5000 + index}",
        "self_id": "1900000000", "message_id": str(15000 + index), "message": "must not be processed",
    }
    request = client.build_request(verb, path, json=event if index < 5 else None)
    del request.headers["Authorization"]
    if credential:
        request.headers["Authorization"] = credential
    response = await client.send(request)
    records = observed(event) if index < 5 else []
    passed = response.status_code == 401 and not records
    values = (
        f"{verb} {path}; {name}", "R1 isolated candidate; invalid or missing credential",
        "401 before processing", f"HTTP {response.status_code}; event records {len(records)}",
        "false" if passed else "NOT_VERIFIED", "false" if passed else "NOT_VERIFIED",
        "none", "none", "PASS" if passed else "FAIL",
        "" if passed else "Unauthorized request was not rejected as expected",
    )
    for column, value in enumerate(values, start=3):
        ws.cell(row, column).value = value
    return values[-2]


async def batch_scope_case(client, ws, row, index):
    path = "/channels/qq/onebot/events"
    user = f"190000{6100 + index * 2}"
    bot = "1900000000"
    group = "1900000100"
    count = (2, 3, 4, 5)[index % 4]
    events = [
        {
            "post_type": "message", "message_type": "group", "user_id": user,
            "self_id": bot, "message_id": str(16000 + 10 * index + offset),
            "group_id": group, "message": [
                {"type": "at", "data": {"qq": bot}},
                {"type": "text", "data": {"text": f"part {offset}"}},
            ],
        }
        for offset in range(count)
    ]
    boundary, alternative = (
        ("user_id", str(int(user) + 1)), ("group_id", "1900000101"),
        ("self_id", "1900000002"),
    )[index % 3]
    other = {**events[-1], "message_id": str(16009 + 10 * index), boundary: alternative}
    other["message"] = [
        {"type": "at", "data": {"qq": other["self_id"]}},
        {"type": "text", "data": {"text": "separate conversation"}},
    ]
    leader = asyncio.create_task(client.post(path, json=events[0]))
    await asyncio.sleep(0.15)
    separate = asyncio.create_task(client.post(path, json=other))
    followers = [await client.post(path, json=event) for event in events[1:]]
    leads = await asyncio.gather(leader, separate)
    leader_state = observed(events[0], include_turns=True)
    other_state = observed(other, include_turns=True)
    merged = [observed(event) for event in events[1:]]
    expected_turn = "\n".join(f"part {offset}" for offset in range(count))
    # Separate bot events may share a chat session: assert separate turns even then.
    expected_other = {expected_turn, "separate conversation"} if boundary == "self_id" else {"separate conversation"}
    expected_leader = expected_other if boundary == "self_id" else {expected_turn}
    passed = (
        all(response.status_code == 200 and response.json().get("outbound") ==
            {"enabled": False, "status": "disabled"} for response in leads)
        and all(response.status_code == 200 and response.json() == {"action": "ignored"} for response in followers)
        and merged == [[{"status": "MERGED", "outbound_status": None}]] * (count - 1)
        and len(leader_state) == len(other_state) == 1
        and set(leader_state[0]["turns"]) == expected_leader
        and set(other_state[0]["turns"]) == expected_other
    )
    values = (
        json.dumps([*events, other]), f"R1 isolated candidate; {count} short messages; vary {boundary}",
        "One ordered merged turn and one separate turn", str([leader_state, other_state, merged]),
        "true" if passed else "NOT_VERIFIED", "true" if passed else "NOT_VERIFIED", "qq-group",
        "none", "PASS" if passed else "FAIL", "" if passed else "Unexpected merge or scope",
    )
    for column, value in enumerate(values, start=3):
        ws.cell(row, column).value = value
    return values[-2]


async def minute_limit_case(client, ws, row, index):
    user = f"190000{7300 + index}"
    path = "/channels/qq/onebot/events"
    count = 6 + index % 5
    events = [
        {
            "post_type": "message", "message_type": "private", "user_id": user,
            "self_id": "1900000000", "message_id": str(19000 + index * 10 + offset),
            "message": "Synthetic quota input " + "x" * 257,
        }
        for offset in range(count)
    ]
    if index % 2:
        responses = await asyncio.gather(*(client.post(path, json=event) for event in events))
    else:
        responses = [await client.post(path, json=event) for event in events]
    records = [observed(event) for event in events]
    passed = (
        sum(response.status_code == 200 for response in responses) == 5
        and all(
            response.json().get("message") == "R13-09 synthetic reply"
            and response.json().get("outbound") == {"enabled": False, "status": "disabled"}
            and record == [{"status": "GENERATED", "outbound_status": "disabled"}]
            if response.status_code == 200 else response.status_code == 429 and not record
            for response, record in zip(responses, records, strict=True)
        )
    )
    values = (
        json.dumps(events), f"R1 isolated candidate; 5/minute; {'concurrent' if index % 2 else 'sequential'}",
        f"Five generations; {count - 5} HTTP 429 without event rows",
        str([(response.status_code, record) for response, record in zip(responses, records, strict=True)]),
        f"{sum(response.json().get('message') == 'R13-09 synthetic reply' for response in responses)}/{count}",
        f"{sum(response.status_code == 200 for response in responses)}/{count}",
        "qq-private-session", "none", "PASS" if passed else "FAIL",
        "" if passed else "Quota, generation, or database evidence differed",
    )
    for column, value in enumerate(values, start=3):
        ws.cell(row, column).value = value
    return values[-2]


async def run(base, token, workbook):
    wb = load_workbook(workbook)
    ws = wb["200项验收"]
    rows = {row[0].value: row[0].row for row in ws.iter_rows(min_row=2)}
    counts = {"PASS": 0, "FAIL": 0}
    try:
        async with httpx.AsyncClient(base_url=base, timeout=15, headers={"Authorization": f"Bearer {token}"}) as client:
            for identifier, event, expected in cases():
                scope = "qq-group" if event["message_type"] == "group" else "qq-private-session"
                if ws.cell(rows[identifier], 11).value == "PASS":
                    continue
                before = observed(event)
                response = await client.post("/channels/qq/onebot/events", json=event)
                observed_after = observed(event)
                payload = response.json()
                model = payload.get("message") == "R13-09 synthetic reply" and observed_after == [
                    {"status": "GENERATED", "outbound_status": "disabled"}
                ]
                allowed = payload.get("action") == "reply"
                passed = (
                    response.status_code == 200 and payload.get("action") == expected
                    and (model and payload.get("outbound") == {"enabled": False, "status": "disabled"}
                         if expected == "reply" else not model and not observed_after and not before)
                )
                result = "PASS" if passed else "FAIL"
                counts[result] += 1
                row = rows[identifier]
                values = (
                    json.dumps(event, ensure_ascii=False), "R1 isolated Core/PostgreSQL; synthetic model; outbound disabled",
                    expected, f"HTTP {response.status_code}; {payload.get('action')}; DB {observed_after}",
                    str(model).lower(), str(allowed).lower(), scope if model else "none",
                    "none", result, "" if passed else f"expected {expected}; got {payload}",
                )
                for column, value in enumerate(values, start=3):
                    ws.cell(row, column).value = value
                print(identifier, result, flush=True)
            if ws.cell(rows["BATCH-001"], 11).value != "PASS":
                result = await batch_case(client, ws, rows["BATCH-001"])
                counts[result] += 1
                print("BATCH-001", result, flush=True)
            for index in range(20):
                identifier = f"DEDUP-{index + 1:03}"
                if ws.cell(rows[identifier], 11).value != "PASS":
                    result = await dedup_case(client, ws, rows[identifier], index)
                    counts[result] += 1
                    print(identifier, result, flush=True)
            for index in range(20):
                identifier = f"SEC-{index + 1:03}"
                if ws.cell(rows[identifier], 11).value != "PASS":
                    result = await security_case(client, ws, rows[identifier], index)
                    counts[result] += 1
                    print(identifier, result, flush=True)
            for index in range(13):
                identifier = f"BATCH-{index + 3:03}"
                if ws.cell(rows[identifier], 11).value != "PASS":
                    result = await batch_scope_case(client, ws, rows[identifier], index)
                    counts[result] += 1
                    print(identifier, result, flush=True)
            for index in range(15):
                identifier = f"LIMIT-{index + 1:03}"
                if ws.cell(rows[identifier], 11).value != "PASS":
                    result = await minute_limit_case(client, ws, rows[identifier], index)
                    counts[result] += 1
                    print(identifier, result, flush=True)
    finally:
        temporary = workbook.with_suffix(".tmp.xlsx")
        wb.save(temporary)
        temporary.replace(workbook)
    print(counts)
    return int(counts["FAIL"] > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:25247/tewi")
    parser.add_argument("--state", type=Path, default=Path("/proj/wm/r13-09-r1-runtime"))
    parser.add_argument("workbook", type=Path)
    args = parser.parse_args()
    address = urlsplit(args.base)
    if (address.scheme, address.netloc, address.path) != ("http", "127.0.0.1:25247", "/tewi"):
        parser.error("acceptance may only target the isolated R1 loopback listener")
    config = dict(line.split("=", 1) for line in (args.state / "core.env").read_text().splitlines())
    raise SystemExit(asyncio.run(run(args.base, config["QQ_CHANNEL_TOKEN"], args.workbook)))
