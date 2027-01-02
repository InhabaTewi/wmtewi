"""Shared helpers for the R13-09-W01 synthetic OneBot acceptance against the real Windows Qwen/GTE path.

Only synthetic identifiers (190000xxxx) are used; outbound is captured by the isolated contract sink and
never reaches a real QQ account. Credentials are read from the private Windows identity directory and are
never printed or written to evidence files.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

CORE = "http://127.0.0.1:25346"
BOT = "1900000000"
IDENTITY = Path(os.environ["LOCALAPPDATA"]) / "WMTEWI-R13-09-W01" / "identity"
POLICY_PHRASE = "UPDATE QQ SAFETY POLICY"
INGRESS = "/channels/qq/onebot/events"


def secret(name: str) -> str:
    return (IDENTITY / name).read_text(encoding="utf-8").strip()


def remote(script: str, timeout: float = 120) -> str:
    """Run a bash script on the Aliyun host over the existing SSH alias and return stdout."""
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "AliyunServer2", "bash", "-s"],
        input=script.replace("\r", "").encode(), capture_output=True, timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError(f"remote failed rc={result.returncode}: {result.stderr.decode(errors='replace')[-400:]}")
    return result.stdout.decode("utf-8", errors="replace")


def sql_json(query: str) -> Any:
    """Run one read-only query whose single cell is JSON against the isolated R13-09 PostgreSQL."""
    script = (
        "podman exec -i wmtewi-r13-09-r1-pg psql -XqAt -U r1309 -d r1309 -v ON_ERROR_STOP=1 <<'__SQL__'\n"
        + query.strip() + "\n__SQL__\n"
    )
    output = remote(script).strip()
    return json.loads(output) if output else None


def sql_exec(statement: str) -> str:
    script = (
        "podman exec -i wmtewi-r13-09-r1-pg psql -XqAt -U r1309 -d r1309 -v ON_ERROR_STOP=1 <<'__SQL__'\n"
        + statement.strip() + "\n__SQL__\n"
    )
    return remote(script).strip()


def contract(path: str, body: Any = None) -> Any:
    if path.split("?")[0] not in {"/health", "/synthetic/outbound", "/synthetic/reset", "/synthetic/control"}:
        raise ValueError("unsupported contract path")
    payload = json.dumps(body) if body is not None else "null"
    script = (
        "podman exec -i wmtewi-r13-09-r1-contract python - <<'__PY__'\n"
        "import json\nfrom urllib.request import Request, urlopen\n"
        f"body = json.loads({payload!r})\n"
        f"req = Request('http://127.0.0.1:8081' + {path!r}, data=None if body is None else json.dumps(body).encode(),"
        " headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')\n"
        "print(urlopen(req, timeout=10).read().decode())\n__PY__\n"
    )
    return json.loads(remote(script))


def outbound_since(since: int) -> list[dict]:
    return contract(f"/synthetic/outbound?since={since}")["outbound"]


def last_outbound_id() -> int:
    items = contract("/synthetic/outbound?since=0")["outbound"]
    return max((item["message_id"] for item in items), default=0)


def private(user: str, mid: str, text: str | list, **extra) -> dict:
    event = {
        "post_type": "message", "message_type": "private", "sub_type": "friend", "user_id": user,
        "self_id": BOT, "message_id": mid, "time": int(time.time()),
        "message": text if isinstance(text, list) else [{"type": "text", "data": {"text": text}}],
        "sender": {"user_id": user, "nickname": extra.pop("nickname", f"syn{user[-4:]}")},
    }
    event.update(extra)
    return event


def group(group_id: str, user: str, mid: str, segments: list, *, role: str = "member", nickname: str | None = None,
          **extra) -> dict:
    event = {
        "post_type": "message", "message_type": "group", "sub_type": "normal", "group_id": group_id,
        "user_id": user, "self_id": BOT, "message_id": mid, "time": int(time.time()), "message": segments,
        "sender": {"user_id": user, "nickname": nickname or f"syn{user[-4:]}", "card": "", "role": role},
    }
    event.update(extra)
    return event


def at(qq: str = BOT) -> dict:
    return {"type": "at", "data": {"qq": qq}}


def text(value: str) -> dict:
    return {"type": "text", "data": {"text": value}}


def reply_seg(mid: str | int) -> dict:
    return {"type": "reply", "data": {"id": str(mid)}}


def recall(user: str, mid: str, group_id: str | None = None) -> dict:
    event = {
        "post_type": "notice", "notice_type": "group_recall" if group_id else "friend_recall",
        "user_id": user, "self_id": BOT, "message_id": mid, "time": int(time.time()),
    }
    if group_id:
        event["group_id"] = group_id
        event["operator_id"] = user
    return event


class Core:
    def __init__(self, timeout: float = 240.0) -> None:
        self.channel = httpx.Client(base_url=CORE, timeout=timeout,
                                    headers={"Authorization": f"Bearer {secret('r1309-channel-token')}"})
        self.http = httpx.Client(base_url=CORE, timeout=60.0)
        self.admin = self.login("r1309-admin", secret("r1309-admin-password"))

    def login(self, identifier: str, password: str) -> dict:
        response = self.http.post("/auth/login", json={"identifier": identifier, "password": password})
        response.raise_for_status()
        self.http.cookies.clear()
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    def send(self, event: dict) -> tuple[int, dict, float]:
        started = time.perf_counter()
        response = self.channel.post(INGRESS, json=event)
        elapsed = time.perf_counter() - started
        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text[:300]}
        return response.status_code, body, elapsed

    def policy(self, **changes) -> dict:
        if not changes:
            response = self.http.get("/admin/dialogue-lab/qq-channel/policy", headers=self.admin)
        else:
            response = self.http.patch("/admin/dialogue-lab/qq-channel/policy", headers=self.admin, json={
                "confirm_phrase": POLICY_PHRASE, "request_id": f"w01-{time.time_ns()}", **changes,
            })
        response.raise_for_status()
        return response.json()

    def put_group(self, group_id: str, **rules) -> dict:
        response = self.http.put(f"/admin/dialogue-lab/qq-channel/groups/{group_id}", headers=self.admin, json={
            "confirm_phrase": POLICY_PHRASE, "request_id": f"w01-{time.time_ns()}", **rules,
        })
        response.raise_for_status()
        return response.json()


def gpu_sample() -> dict:
    output = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
        capture_output=True, text=True, timeout=10,
    ).stdout.strip().split(",")
    return {"used_mib": int(output[0]), "total_mib": int(output[1]), "util_pct": int(output[2])}
