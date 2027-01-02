"""Synthetic OneBot HTTP sink and deterministic model for the isolated candidate."""

from collections import Counter
from typing import Literal

from fastapi import Body, FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
calls: Counter[str] = Counter()
prompts: list[str] = []
outbound: list[dict] = []
next_failure: str | None = None
failure_count = 0
next_message_id = 900000


class Segment(BaseModel):
    type: Literal["text", "at", "reply"]
    data: dict[str, str]


class Send(BaseModel):
    user_id: str | None = None
    group_id: str | None = None
    message: list[Segment]


@app.get("/health")
def health():
    return {"kind": "synthetic-contract", "calls": dict(calls)}


@app.post("/send_{kind}_msg")
def send(kind: Literal["private", "group"], body: Send):
    target = body.user_id if kind == "private" else body.group_id
    if target is None or len(target) != 10 or not target.startswith("190000") or not target.isascii() or not target.isdecimal():
        raise HTTPException(422, "synthetic target required")
    if not body.message or any(
        set(segment.data) != {{"text": "text", "at": "qq", "reply": "id"}[segment.type]}
        for segment in body.message
    ):
        raise HTTPException(422, "invalid OneBot segments")
    calls[f"send_{kind}"] += 1
    global next_message_id
    next_message_id += 1
    outbound.append({
        "message_id": next_message_id,
        "kind": kind,
        "target": target,
        "segments": [segment.model_dump() for segment in body.message],
    })
    del outbound[:-2000]
    return {"status": "ok", "retcode": 0, "data": {"message_id": next_message_id}}


@app.get("/synthetic/outbound")
def captured_outbound(since: int = 0):
    """Captured synthetic sends; nothing here ever reaches a real QQ account."""
    return {"outbound": [item for item in outbound if item["message_id"] > since]}


@app.post("/synthetic/reset")
def reset():
    calls.clear()
    prompts.clear()
    outbound.clear()
    return {"reset": True}


@app.get("/v1/models")
def models():
    return {"data": [{"id": "r1309-contract"}]}


@app.get("/synthetic/prompts")
def captured_prompts():
    return {"prompts": prompts}


class Control(BaseModel):
    failure: Literal["http_503", "invalid_response"] | None = None
    count: int = Field(default=1, ge=1, le=5)


@app.post("/synthetic/control")
def control(body: Control):
    global next_failure, failure_count
    next_failure = body.failure
    failure_count = body.count if body.failure else 0
    return {"failure": next_failure}


@app.post("/v1/embeddings")
def embed(body: dict = Body()):
    inputs = body.get("input")
    if not isinstance(inputs, list) or not inputs or not all(isinstance(item, str) for item in inputs):
        raise HTTPException(422, "synthetic text list required")
    calls["embedding"] += 1
    return {"data": [
        {"index": index, "embedding": [1.0] + [0.0] * 1535}
        for index in range(len(inputs))
    ]}


@app.post("/v1/chat/completions")
def complete(body: dict = Body()):
    global next_failure, failure_count
    calls["model"] += 1
    prompts.append(str(body.get("messages", [])))
    del prompts[:-128]
    failure = next_failure
    failure_count -= int(failure_count > 0)
    if failure_count == 0:
        next_failure = None
    if failure == "http_503":
        raise HTTPException(503, "synthetic provider outage")
    if failure == "invalid_response":
        return {"choices": [{"message": {"content": "not valid agent JSON"}}]}
    return {"choices": [{"message": {"content": '{"speech":"R13-09 synthetic reply"}'}}]}
