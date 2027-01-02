"""Run independently identified synthetic cases and update the existing workbook in place."""

import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import secrets
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4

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
        "podman", "exec", "-i", "wmtewi-r13-09-r1-pg", "psql", "-XqAt",
        "-U", "r1309", "-d", "r1309", "-v", "ON_ERROR_STOP=1",
        *(item for key, value in variables.items() for item in ("-v", f"{key}={value}")),
    ], input=query, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def contract_request(path="/health", body=None):
    if path not in {"/health", "/synthetic/prompts", "/synthetic/control"}:
        raise ValueError("Unsupported synthetic contract path")
    result = subprocess.run([
        "podman", "exec", "wmtewi-r13-09-r1-contract", "python", "-c",
        "import json, sys; from urllib.request import Request, urlopen; "
        "body=json.loads(sys.argv[2]); "
        "request=Request('http://127.0.0.1:8081'+sys.argv[1], "
        "data=json.dumps(body).encode() if body is not None else None, "
        "headers={'Content-Type':'application/json'}); "
        "print(urlopen(request, timeout=5).read().decode())",
        path, json.dumps(body),
    ], check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def contract_calls():
    return contract_request()["calls"]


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


async def remaining_cases(client, ws, rows, counts):
    def record(identifier, label, expected, passed, evidence, model=False, scope="none"):
        row = rows[identifier]
        result = "PASS" if passed else "FAIL"
        for column, value in enumerate((
            label, "R1 synthetic seeded PostgreSQL; internal model/embedding contract; outbound disabled",
            expected, evidence, str(model).lower(), str(model).lower(), scope, "none", result,
            "" if passed else "Response, model prompt, trace or persisted state differed",
        ), start=3):
            ws.cell(row, column).value = value
        counts[result] += 1
        print(identifier, result, flush=True)

    async def send(user, mid, text, group=None):
        event = {
            "post_type": "message", "message_type": "private", "self_id": "1900000000",
            "user_id": user, "message_id": str(mid), "message": text,
        }
        if group:
            event.update(message_type="group", group_id=group, message=f"[CQ:at,qq=1900000000]{text}")
        response = await client.post("/channels/qq/onebot/events", json=event)
        return event, response, observed(event, include_turns=True, include_scope=True)

    def trace_for(saved):
        return database("""
            select coalesce(json_agg(t.payload order by m.created_at), '[]') from messages m
            join interaction_traces t on t.id=m.trace_id
            where m.session_id=:'session' and m.role='user';
        """, session=saved["chat_session_id"])[-1]

    memory_kinds = (
        ("confirmed session memory", True), ("different subject", False),
        ("different session", False), ("different persona", False),
        ("unconfirmed memory", False), ("future memory", False),
        ("expired memory", False), ("same owner's personal memory", False),
        ("other owner's personal memory", False), ("same group memory", True),
        ("other group member memory", True), ("different group memory", False),
        ("group memory other persona", False), ("unconfirmed group memory", False),
        ("future group memory", False),
    )
    for index, (label, expected) in enumerate(memory_kinds, start=6):
        identifier = f"MEM-{index:03}"
        if ws.cell(rows[identifier], 11).value == "PASS":
            continue
        user = "190003" + str(secrets.randbelow(10**12)).zfill(12)
        group = "1900000100" if index >= 15 else None
        marker = "r1-memory-" + uuid4().hex
        _, setup, saved = await send(user, 1, "synthetic setup " + "x" * 257, group)
        if setup.status_code != 200 or len(saved) != 1:
            raise RuntimeError(f"{identifier}: scope setup failed (HTTP {setup.status_code})")
        owner, session_id = saved[0]["user_id"], saved[0]["chat_session_id"]
        memory_id = str(uuid4())
        subject = str(uuid4()) if index in {7, 14, 16} else owner
        target_session = session_id + ":unrelated" if index == 8 else session_id
        persona = "unrelated-persona" if index in {9, 18} else "inaba"
        scope = "personal" if index in {13, 14} else "group" if group else "session"
        group_key = "qq:1900000101" if index == 17 else "qq:1900000100" if group else ""
        seed = database("""
            insert into memory_atoms (
                id,type,subject_id,persona_id,session_id,content,scope,importance,confidence,
                confirmed,source_runtime_mode,version,group_key,valid_from,valid_to
            ) values (
                :'id'::uuid,'stable_fact',:'subject',:'persona',:'session',:'content',:'scope',1,1,
                :'confirmed'::boolean,'human',1,nullif(:'group',''),
                case when :'future'::boolean then now()+interval '1 day' else null end,
                case when :'expired'::boolean then now()-interval '1 day' else null end
            ) returning json_build_array(id,scope,confirmed);
        """, id=memory_id, subject=subject, persona=persona, session=target_session, content=marker,
            scope=scope, confirmed=str(index not in {10, 19}).lower(), group=group_key,
            future=str(index in {11, 20}).lower(), expired=str(index == 12).lower())
        _, response, after = await send(user, 2, "synthetic memory probe " + "x" * 257, group)
        trace = trace_for(after[0]) if len(after) == 1 else {}
        captured = contract_request("/synthetic/prompts")["prompts"]
        in_prompt = bool(captured and marker in captured[-1])
        in_trace = memory_id in trace.get("memory_ids", [])
        generated = response.status_code == 200 and response.json().get("message") == "R13-09 synthetic reply"
        record(identifier, label, f"Seeded memory included={expected} in model input and trace",
               generated and in_prompt == in_trace == expected and seed[0] == memory_id,
               f"HTTP {response.status_code}; prompt={in_prompt}; trace={in_trace}; seed verified",
               model=generated, scope="QQ model memory context")

    for index, label in enumerate((
        "public global document", "same owner's private collection",
        "other owner's private collection", "inactive global document", "inactive private document",
    ), start=21):
        identifier = f"MEM-{index:03}"
        if ws.cell(rows[identifier], 11).value == "PASS":
            continue
        user = "190004" + str(secrets.randbelow(10**12)).zfill(12)
        marker = "r1knowledge" + uuid4().hex
        _, setup, saved = await send(user, 1, "synthetic knowledge setup " + "x" * 257)
        if setup.status_code != 200 or len(saved) != 1:
            raise RuntimeError(f"{identifier}: knowledge setup failed")
        owner = saved[0]["user_id"]
        collection = str(uuid4()) if index in {22, 23, 25} else ""
        if collection:
            if index == 23:
                _, _, other = await send("190005" + str(secrets.randbelow(10**12)).zfill(12), 1,
                                        "other synthetic owner " + "x" * 257)
                owner = other[0]["user_id"]
            database("""
                insert into knowledge_collections (id,owner_user_id,name)
                values (:'id'::uuid,:'owner'::uuid,:'name') returning to_json(id);
            """, id=collection, owner=owner, name=marker)
        document, chunk = str(uuid4()), str(uuid4())
        database("""
            insert into knowledge_documents (id,collection_id,source_uri,sha256,version,content,is_active,collection_active)
            values (:'id'::uuid,nullif(:'collection','')::uuid,:'uri',:'hash',1,:'content',
                    :'active'::boolean,:'collection_active'::boolean) returning to_json(id);
        """, id=document, collection=collection, uri=f"synthetic://{marker}",
            hash=sha256(marker.encode()).hexdigest(), content=marker,
            active=str(index != 24).lower(), collection_active=str(index in {22, 23}).lower())
        database("""
            insert into knowledge_chunks (id,document_id,ordinal,content)
            values (:'id'::uuid,:'document'::uuid,0,:'content') returning to_json(id);
        """, id=chunk, document=document, content=marker)
        database("""
            insert into knowledge_embeddings (id,chunk_id,embedding,embedding_model)
            values (:'id'::uuid,:'chunk'::uuid,:'vector'::vector,'r1309-contract') returning to_json(id);
        """, id=str(uuid4()), chunk=chunk, vector=json.dumps([1.0] + [0.0] * 1535))
        try:
            before = contract_calls()
            _, response, after = await send(user, 2, f"synthetic knowledge probe {marker} " + "x" * 257)
            trace = trace_for(after[0]) if len(after) == 1 else {}
            prompts = contract_request("/synthetic/prompts")["prompts"]
            # The query includes the marker; source URI proves the document was actually injected.
            in_prompt = bool(prompts and f"synthetic://{marker}" in prompts[-1])
            in_trace = chunk in trace.get("knowledge_chunk_ids", [])
            embedding_calls = contract_calls().get("embedding", 0) - before.get("embedding", 0)
            expected = index == 21
            generated = response.status_code == 200 and response.json().get("message") == "R13-09 synthetic reply"
            record(identifier, label, f"Document injected={expected}; synthetic embedding calls={int(expected)}",
                   generated and in_prompt == in_trace == expected and embedding_calls == int(expected),
                   f"HTTP {response.status_code}; prompt source={in_prompt}; trace={in_trace}; embedding={embedding_calls}",
                   model=generated, scope="QQ knowledge retrieval context")
        finally:
            database("""
                update knowledge_documents set is_active=false,collection_active=false
                where id=:'id'::uuid returning to_json(id);
            """, id=document)


async def recovery_cases(client, ws, rows, counts):
    def pending(index):
        return ws.cell(rows[f"REC-{index:03}"], 11).value != "PASS"

    def record(index, label, expected, passed, evidence, model=False):
        if not pending(index):
            return
        identifier = f"REC-{index:03}"
        result = "PASS" if passed else "FAIL"
        for column, value in enumerate((
            label, "Isolated R1 only; synthetic provider fault or bounded container restart; outbound disabled",
            expected, evidence, str(model).lower(), "false", "persisted QQ session", "none", result,
            "" if passed else "Error, recovery response, model count or database state differed",
        ), start=3):
            ws.cell(rows[identifier], column).value = value
        counts[result] += 1
        print(identifier, result, flush=True)

    def new_event(mid=1):
        return {
            "post_type": "message", "message_type": "private", "self_id": "1900000000",
            "user_id": "190007" + str(secrets.randbelow(10**12)).zfill(12),
            "message_id": str(mid), "message": "synthetic recovery " + "x" * 257,
        }

    async def restart(name):
        if name not in {"wmtewi-r13-09-r1-core", "wmtewi-r13-09-r1-contract", "wmtewi-r13-09-r1-pg"}:
            raise ValueError("Only isolated R1 services may be restarted")
        subprocess.run(["podman", "restart", name], check=True, capture_output=True)
        for _ in range(30):
            if name.endswith("-pg"):
                result = subprocess.run([
                    "podman", "exec", name, "pg_isready", "-U", "r1309", "-d", "r1309",
                ], capture_output=True)
                if result.returncode == 0:
                    return
            elif name.endswith("-contract"):
                try:
                    contract_calls()
                except subprocess.CalledProcessError:
                    pass
                else:
                    return
            else:
                try:
                    response = await client.get("/health", timeout=2)
                except httpx.TransportError:
                    pass
                else:
                    if response.status_code == 200:
                        return
            await asyncio.sleep(1)
        raise RuntimeError(f"{name} did not recover within 30 probes")

    async def post(event):
        response = await client.post("/channels/qq/onebot/events", json=event)
        return response, observed(event, include_turns=True, include_scope=True)

    def generated(response, saved):
        return (
            response.status_code == 200 and response.json().get("message") == "R13-09 synthetic reply"
            and response.json().get("outbound") == {"enabled": False, "status": "disabled"}
            and len(saved) == 1 and saved[0]["status"] == "GENERATED"
        )

    for start, fault in ((3, "http_503"), (6, "invalid_response")):
        if not any(pending(index) for index in range(start, start + 3)):
            continue
        event = new_event()
        before = contract_calls()
        contract_request("/synthetic/control", {"failure": fault, "count": 3})
        try:
            response, saved = await post(event)
        finally:
            contract_request("/synthetic/control", {"failure": None})
        after = contract_calls()
        failed = (
            response.status_code >= 500 and len(saved) == 1 and saved[0]["status"] == "FAILED"
            and not saved[0]["turns"] and after.get("model", 0) > before.get("model", 0)
            and not saved[0]["outbound_status"]
        )
        record(start, f"Provider {fault}", "Explicit failure; FAILED event; no user turn or outbound",
               failed, f"HTTP {response.status_code}; FAILED={failed}; model "
               f"{before.get('model', 0)} -> {after.get('model', 0)}", model=True)
        replay, unchanged = await post(event)
        replay_calls = contract_calls()
        suppressed = (
            replay.status_code == 200 and replay.json() == {"action": "ignored"}
            and unchanged == saved and replay_calls == after
        )
        record(start + 1, f"Replay after {fault}", "No automatic generation retry for terminal FAILED event",
               suppressed, f"HTTP {replay.status_code}; DB and contract unchanged={suppressed}")
        recovered, fresh = await post({**event, "message_id": "2"})
        new_calls = contract_calls()
        good = generated(recovered, fresh) and new_calls.get("model", 0) == replay_calls.get("model", 0) + 1
        record(start + 2, f"New event after clearing {fault}", "New event generates once without sending",
               good, f"HTTP {recovered.status_code}; one generation={good}", model=True)

    for start, name in ((9, "wmtewi-r13-09-r1-contract"), (11, "wmtewi-r13-09-r1-pg")):
        if not pending(start) and not pending(start + 1):
            continue
        event = new_event()
        response, saved = await post(event)
        if not generated(response, saved):
            raise RuntimeError(f"REC-{start:03}: restart setup did not generate")
        await restart(name)
        before = contract_calls()
        replay, unchanged = await post(event)
        after = contract_calls()
        preserved = (
            replay.status_code == 200 and replay.json().get("outbound", {}).get("status") == "skipped_duplicate"
            and saved == unchanged and before == after
        )
        record(start, f"Committed event replay after {name} restart",
               "Durable deduplication; no model call or send", preserved,
               f"HTTP {replay.status_code}; DB and contract unchanged={preserved}")
        fresh_response, fresh = await post({**event, "message_id": "2"})
        new_calls = contract_calls()
        good = (
            generated(fresh_response, fresh) and fresh[0]["chat_session_id"] == saved[0]["chat_session_id"]
            and len(fresh[0]["turns"]) == len(saved[0]["turns"]) + 1
            and new_calls.get("model", 0) == after.get("model", 0) + 1
        )
        record(start + 1, f"New event after {name} restart", "Previous history intact; exactly one new generation",
               good, f"HTTP {fresh_response.status_code}; session, history and model count checked={good}", model=True)

    if pending(13):
        event = new_event()
        before = contract_calls()
        response = await client.post("/channels/qq/onebot/events", json={**event, "post_type": ["invalid"]})
        no_write = not observed(event) and contract_calls() == before
        fresh_response, saved = await post(event)
        good = response.status_code == 422 and no_write and generated(fresh_response, saved)
        record(13, "Malformed callback followed by valid callback",
               "HTTP 422 without write/inference; subsequent valid request works",
               good, f"HTTP {response.status_code}/{fresh_response.status_code}; rejected without side effects={no_write}",
               model=True)
    if pending(14):
        event = new_event()
        before = contract_calls()
        response = await client.post("/channels/qq/onebot/events", json={
            **event, "post_type": "notice", "notice_type": "friend_recall",
        })
        good = response.status_code == 200 and response.json() == {"action": "ignored"} and (
            not observed(event) and contract_calls() == before
        )
        record(14, "Recall for unknown event", "Ignored without ledger or inference side effects",
               good, f"HTTP {response.status_code}; no event or contract change={good}")
    if pending(15):
        event = new_event()
        response, saved = await post(event)
        if not generated(response, saved):
            raise RuntimeError("REC-015: recall setup did not generate")
        recall = await client.post("/channels/qq/onebot/events", json={
            **event, "post_type": "notice", "notice_type": "friend_recall",
        })
        cancelled = observed(event, include_turns=True, include_scope=True)
        await restart("wmtewi-r13-09-r1-core")
        before = contract_calls()
        replay, after = await post(event)
        good = (
            recall.status_code == 200 and len(cancelled) == 1 and cancelled[0]["status"] == "CANCELLED"
            and replay.status_code == 200 and replay.json() == {"action": "ignored"}
            and after == cancelled and contract_calls() == before
        )
        record(15, "Recall committed event then restart Core and replay",
               "CANCELLED state survives restart; no inference or outbound", good,
               f"HTTP {recall.status_code}/{replay.status_code}; durable cancellation={good}")


async def run(base, token, workbook, admin_password, *, restart_core=False, remaining=False):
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
            if remaining:
                await remaining_cases(client, ws, rows, counts)
                if restart_core:
                    await recovery_cases(client, ws, rows, counts)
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
    parser.add_argument("--remaining", action="store_true", help="Run seeded memory and knowledge context scenarios")
    parser.add_argument("workbook", type=Path)
    args = parser.parse_args()
    address = urlsplit(args.base)
    if (address.scheme, address.netloc, address.path) != ("http", "127.0.0.1:25247", "/tewi"):
        parser.error("acceptance may only target the isolated R1 loopback listener")
    config = dict(line.split("=", 1) for line in (args.state / "core.env").read_text().splitlines())
    password = (args.state / "admin-password").read_text().strip()
    raise SystemExit(asyncio.run(run(
        args.base, config["QQ_CHANNEL_TOKEN"], args.workbook, password,
        restart_core=args.restart_core, remaining=args.remaining,
    )))
