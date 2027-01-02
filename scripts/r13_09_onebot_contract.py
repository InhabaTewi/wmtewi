"""Synthetic OneBot HTTP sink and deterministic model for the isolated candidate."""

from collections import Counter
from typing import Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()
calls: Counter[str] = Counter()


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
    return {"status": "ok", "retcode": 0, "data": {"message_id": calls[f"send_{kind}"]}}


@app.get("/v1/models")
def models():
    return {"data": [{"id": "r1309-contract"}]}


@app.post("/v1/chat/completions")
def complete():
    calls["model"] += 1
    return {"choices": [{"message": {"content": '{"speech":"R13-09 synthetic reply"}'}}]}
