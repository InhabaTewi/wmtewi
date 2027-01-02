"""Run independently identified synthetic cases and update the existing workbook in place."""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import secrets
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


def database(query, **variables):
    result = subprocess.run([
        "podman", "exec", "-i", "wmtewi-r13-09-r1-pg", "psql", "-XAt",
        "-U", "r1309", "-d", "r1309", "-v", "ON_ERROR_STOP=1",
        *(item for key, value in variables.items() for item in ("-v", f"{key}={value}")),
    ], input=query, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def contract_calls():
    result = subprocess.run([
        "podman", "exec", "wmtewi-r13-09-r1-contract", "python", "-c",
        "from urllib.request import urlopen; "
        "print(urlopen('http://127.0.0.1:8081/health', timeout=5).read().decode())",
    ], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)["calls"]


def observed(event, *, include_turns=False, include_scope=False):
    fields = "status, outbound_status"
    if include_scope:
        fields += ", user_id, chat_session_id"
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
    return database(query, who=event["user_id"], mid=event["message_id"])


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


async def binding_cases(client, ws, rows, counts, admin_password):
    root = "/admin/dialogue-lab/qq-channel/bindings"
    current = root + "/current"
    challenges = root + "/challenges"
    run_id = secrets.token_hex(6)
    subject = "19" + str(int(run_id, 16)).zfill(15)
    alternate = "18" + subject[2:]
    mask = "***" + subject[-4:]
    index = 0

    def record(label, expected, response, passed, evidence=None):
        nonlocal index
        index += 1
        identifier = f"BIND-{index:03}"
        if ws.cell(rows[identifier], 11).value == "PASS":
            return
        result = "PASS" if passed else "FAIL"
        values = (
            f"{label}; synthetic run {run_id}", "R1 Web API and PostgreSQL; synthetic accounts; outbound disabled",
            expected, f"HTTP {response.status_code}; {evidence or 'response checked'}",
            "false", "false", "none", "none", result,
            "" if passed else "HTTP response or PostgreSQL state differed",
        )
        for column, value in enumerate(values, start=3):
            ws.cell(rows[identifier], column).value = value
        counts[result] += 1
        print(identifier, result, flush=True)

    async def login(username, password):
        response = await client.post("/auth/login", json={"identifier": username, "password": password})
        response.raise_for_status()
        payload = response.json()
        client.cookies.clear()
        return {"Authorization": "Bearer " + payload["access_token"]}, payload["user"]["id"]

    async def callback(qq, message_id, code):
        event = {
            "post_type": "message", "message_type": "private", "user_id": qq,
            "self_id": "1900000000", "message_id": message_id, "message": f"/bind {code}",
        }
        response = await client.post("/channels/qq/onebot/events", json=event)
        return response, not observed(event)

    def binding_state():
        return database("""
            select coalesce(json_agg(json_build_array(user_id, revoked_at is not null)), '[]')
            from qq_identity_bindings where provider_subject=:'subject';
        """, subject=subject)

    async def new_challenge(headers):
        response = await client.post(challenges, headers=headers)
        response.raise_for_status()
        data = response.json()
        return response, f"{challenges}/{data['challenge_id']}", data["challenge_id"], data["one_time_code"]

    def confirmation(phrase="CONFIRM QQ IDENTITY BINDING"):
        return {"confirm_phrase": phrase, "request_id": f"r1-{run_id}-{index + 1}"}

    admin, _ = await login("r1309-admin", admin_password)
    accounts = []
    for suffix in ("a", "b"):
        username = f"r1-bind-{run_id}-{suffix}"
        password = secrets.token_urlsafe(24) + "aA7!"
        response = await client.post("/admin/users", headers=admin, json={
            "username": username, "display_name": username, "initial_password": password,
        })
        response.raise_for_status()
        accounts.append(await login(username, password))
    (alice, alice_id), (bob, _) = accounts

    response = await client.post(challenges, headers={"Authorization": ""})
    record("Unauthenticated challenge creation", "HTTP 401", response, response.status_code == 401)
    response = await client.get(current, headers=alice)
    record("New account status", "Unbound", response,
           response.status_code == 200 and response.json().get("is_bound") is False)
    response, path, challenge_id, code = await new_challenge(alice)
    stored = database("""
        select json_build_array(user_id, code_hash, expires_at > now())
        from qq_binding_challenges where id=:'id'::uuid;
    """, id=challenge_id)
    record("Create challenge", "Future expiry; only SHA-256 stored", response,
           stored == [alice_id, sha256(code.encode()).hexdigest(), True], "Owner, digest and expiry checked")
    response = await client.get(path, headers=alice)
    record("Status before proof", "waiting_for_qq", response,
           response.status_code == 200 and response.json().get("state") == "waiting_for_qq")
    response = await client.get(path, headers=bob)
    record("Other account reads challenge", "HTTP 404", response, response.status_code == 404)
    response = await client.post(path + "/confirm", headers=alice, json=confirmation())
    record("Confirm before proof", "HTTP 422; no binding", response,
           response.status_code == 422 and not binding_state())
    response, no_event = await callback(subject, "1", "invalid-" + run_id)
    attempts = database("""
        select coalesce(json_agg(succeeded order by created_at), '[]')
        from qq_binding_attempts where channel_user_key=:'subject';
    """, subject=subject)
    record("Incorrect QQ proof", "One failed attempt; no chat event", response,
           response.status_code == 200 and response.json() == {"action": "ignored"} and no_event
           and attempts == [False], f"DB attempts={attempts}; no chat event={no_event}")
    response, no_event = await callback(subject, "2", code)
    proof = database("""
        select json_build_array(qq_subject, qq_proof_at is not null, consumed_at is null)
        from qq_binding_challenges where id=:'id'::uuid;
    """, id=challenge_id)
    record("Correct QQ proof", "Proof recorded without chat event or automatic binding", response,
           response.status_code == 200 and response.json() == {"action": "ignored"} and no_event
           and proof == [subject, True, True] and not binding_state(), "Database proof checked")
    response = await client.get(path, headers=alice)
    record("Status after proof", "Waiting for Web confirmation; masked ID", response,
           response.status_code == 200 and response.json().get("state") == "waiting_for_web_confirmation"
           and response.json().get("qq_subject_masked") == mask)
    response = await client.post(path + "/confirm", headers=alice, json=confirmation("incorrect"))
    record("Wrong confirmation phrase", "HTTP 422; no binding", response,
           response.status_code == 422 and not binding_state())
    response = await client.post(path + "/confirm", headers=alice, json=confirmation())
    record("Confirm with both proofs", "Masked binding in API; matching owner in PostgreSQL", response,
           response.status_code == 200 and response.json().get("qq_subject_masked") == mask
           and binding_state() == [[alice_id, False]], "Binding owner and active state checked")
    response = await client.post(path + "/confirm", headers=alice, json=confirmation())
    record("Reconfirm consumed challenge", "HTTP 422", response, response.status_code == 422)
    response = await client.get(path, headers=alice)
    record("Consumed challenge status", "completed", response,
           response.status_code == 200 and response.json().get("state") == "completed")
    _, bob_path, _, bob_code = await new_challenge(bob)
    proof_response, no_event = await callback(subject, "3", bob_code)
    response = await client.post(bob_path + "/confirm", headers=bob, json=confirmation())
    record("Subject already belongs to another account", "HTTP 409; owner unchanged", response,
           proof_response.status_code == 200 and no_event and response.status_code == 409
           and response.json().get("detail") == "identity_already_bound"
           and binding_state() == [[alice_id, False]])
    _, another_path, _, another_code = await new_challenge(alice)
    proof_response, no_event = await callback(alternate, "4", another_code)
    response = await client.post(another_path + "/confirm", headers=alice, json=confirmation())
    record("Account already bound to another subject", "HTTP 409; owner unchanged", response,
           proof_response.status_code == 200 and no_event and response.status_code == 409
           and response.json().get("detail") == "account_already_bound"
           and binding_state() == [[alice_id, False]])
    response = await client.request("DELETE", current, headers=alice, json=confirmation("incorrect"))
    record("Wrong revoke phrase", "HTTP 422; binding remains active", response,
           response.status_code == 422 and binding_state() == [[alice_id, False]])
    response = await client.request("DELETE", current, headers=alice, json=confirmation("UNBIND QQ IDENTITY"))
    record("Revoke binding", "Unbound response and revoked timestamp in PostgreSQL", response,
           response.status_code == 200 and response.json().get("is_bound") is False
           and binding_state() == [[alice_id, True]])
    response = await client.get(current, headers=alice)
    record("Status after revoke", "Unbound with no QQ identifier", response,
           response.status_code == 200 and response.json().get("is_bound") is False
           and response.json().get("qq_subject_masked") is None)
    _, rebind_path, _, rebind_code = await new_challenge(alice)
    proof_response, no_event = await callback(subject, "5", rebind_code)
    response = await client.post(rebind_path + "/confirm", headers=alice, json=confirmation())
    record("Original account rebinds with new proof", "Same owner; revoked timestamp cleared", response,
           proof_response.status_code == 200 and no_event and response.status_code == 200
           and binding_state() == [[alice_id, False]])
    response = await client.post(challenges, headers=alice)
    record("Fourth challenge within one hour", "HTTP 429 after three challenges", response,
           response.status_code == 429)


async def scope_and_restart_cases(client, ws, rows, counts, *, restart_core):
    nonce = secrets.randbelow(10**12)
    alice = f"190001{nonce:012}"
    bob = f"190002{nonce:012}"

    async def message(index, user, group=None):
        text = f"r1 synthetic scope {nonce} {index} " + "x" * 257
        event = {
            "post_type": "message", "user_id": user, "self_id": "1900000000",
            "message_id": str(index), "message_type": "private", "message": text,
            "sender": {"nickname": "same-synthetic-display-name"},
        }
        if group:
            event.update(message_type="group", group_id=group, message=f"[CQ:at,qq=1900000000]{text}")
        response = await client.post("/channels/qq/onebot/events", json=event)
        saved = observed(event, include_turns=True, include_scope=True)
        generated = (
            response.status_code == 200 and response.json().get("message") == "R13-09 synthetic reply"
            and response.json().get("outbound") == {"enabled": False, "status": "disabled"}
            and len(saved) == 1 and saved[0]["status"] == "GENERATED"
            and text in saved[0]["turns"]
        )
        return event, response, saved[0] if len(saved) == 1 else {}, generated

    def record(identifier, label, expected, passed, evidence, *, model, scope):
        row = rows[identifier]
        if ws.cell(row, 11).value == "PASS":
            return
        result = "PASS" if passed else "FAIL"
        values = (
            label, "R1 isolated candidate; synthetic model; outbound disabled",
            expected, evidence, str(model).lower(), str(model).lower(),
            scope, "none", result, "" if passed else "Observed response or persisted state differed",
        )
        for column, value in enumerate(values, start=3):
            ws.cell(row, column).value = value
        counts[result] += 1
        print(identifier, result, flush=True)

    def compare(identifier, label, first, second, *, same_user, same_session):
        left, right = first[2], second[2]
        both_generated = first[3] and second[3]
        passed = (
            both_generated and ((left["user_id"] == right["user_id"]) == same_user)
            and ((left["chat_session_id"] == right["chat_session_id"]) == same_session)
            and (not same_session or len(right["turns"]) == 2 and set(left["turns"]) < set(right["turns"]))
            and (same_session or len(left["turns"]) == len(right["turns"]) == 1 and left["turns"] != right["turns"])
        )
        record(identifier, label, f"Same DB owner={same_user}; shared persisted history={same_session}", passed,
               f"HTTP {first[1].status_code}/{second[1].status_code}; "
               f"sessions {left.get('chat_session_id')}, {right.get('chat_session_id')}; "
               f"turn counts {len(left.get('turns') or [])}/{len(right.get('turns') or [])}",
               model=both_generated, scope="persisted QQ session history only")

    if any(ws.cell(rows[f"MEM-{index:03}"], 11).value != "PASS" for index in range(1, 6)):
        private = await message(1, alice)
        other_private = await message(2, bob)
        resumed_private = await message(3, alice)
        group = await message(4, alice, "1900000100")
        other_group = await message(5, alice, "1900000101")
        same_group_other_user = await message(6, bob, "1900000100")
        compare("MEM-001", "Private sessions for two QQ users with same nickname",
                private, other_private, same_user=False, same_session=False)
        compare("MEM-002", "Second private turn by same QQ user",
                private, resumed_private, same_user=True, same_session=True)
        compare("MEM-003", "One QQ user's private vs group turns",
                private, group, same_user=True, same_session=False)
        compare("MEM-004", "One QQ user's turns across two groups",
                group, other_group, same_user=True, same_session=False)
        compare("MEM-005", "Two QQ users with same nickname in one group",
                group, same_group_other_user, same_user=False, same_session=False)

    if restart_core and any(ws.cell(rows[f"REC-{index:03}"], 11).value != "PASS" for index in (1, 2)):
        event, response, saved, generated = await message(7, alice)
        if not generated:
            raise RuntimeError(f"Recovery setup did not persist the initial event (HTTP {response.status_code})")
        subprocess.run(["podman", "restart", "wmtewi-r13-09-r1-core"], check=True, capture_output=True)
        for _ in range(30):
            try:
                health = await client.get("/health", timeout=2)
            except httpx.TransportError:
                pass
            else:
                if health.status_code == 200:
                    break
            await asyncio.sleep(1)
        else:
            raise RuntimeError("R1 Core liveness did not recover after restart")
        before = contract_calls()
        replay = await client.post("/channels/qq/onebot/events", json=event)
        after = observed(event, include_turns=True, include_scope=True)
        after_replay = contract_calls()
        skipped = replay.status_code == 200 and replay.json().get("outbound", {}).get("status") == "skipped_duplicate"
        record("REC-001", "Replay committed event after isolated Core restart",
               "Duplicate result; original event and one user turn intact; no model or send call",
               skipped and after == [saved] and before == after_replay,
               f"Liveness HTTP {health.status_code}; replay HTTP {replay.status_code}; "
               f"duplicate={skipped}, database unchanged={after == [saved]}, "
               f"contract unchanged={before == after_replay}",
               model=before.get("model", 0) != after_replay.get("model", 0), scope="persisted QQ session")
        _, resumed, new, new_generated = await message(8, alice)
        after_new = contract_calls()
        continued = new_generated and new["chat_session_id"] == saved["chat_session_id"] and (
            len(new["turns"]) == len(saved["turns"]) + 1 and set(saved["turns"]) < set(new["turns"])
        )
        record("REC-002", "New event after isolated Core restart",
               "New turn in same session; previous history intact; exactly one model call",
               continued and after_new == {**after_replay, "model": after_replay.get("model", 0) + 1},
               f"HTTP {resumed.status_code}; history and session preserved={continued}; "
               f"model count {after_replay.get('model', 0)} -> {after_new.get('model', 0)}",
               model=new_generated, scope="persisted QQ session")


async def run(base, token, workbook, admin_password, *, restart_core=False):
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
            if any(ws.cell(rows[f"BIND-{index:03}"], 11).value != "PASS" for index in range(1, 21)):
                await binding_cases(client, ws, rows, counts, admin_password)
            await scope_and_restart_cases(client, ws, rows, counts, restart_core=restart_core)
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
    parser.add_argument("--restart-core", action="store_true", help="Allow restart of only the isolated R1 Core")
    parser.add_argument("workbook", type=Path)
    args = parser.parse_args()
    address = urlsplit(args.base)
    if (address.scheme, address.netloc, address.path) != ("http", "127.0.0.1:25247", "/tewi"):
        parser.error("acceptance may only target the isolated R1 loopback listener")
    config = dict(line.split("=", 1) for line in (args.state / "core.env").read_text().splitlines())
    password = (args.state / "admin-password").read_text().strip()
    raise SystemExit(asyncio.run(run(
        args.base, config["QQ_CHANNEL_TOKEN"], args.workbook, password, restart_core=args.restart_core,
    )))
