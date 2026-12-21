import hashlib
import json
import re
from dataclasses import dataclass
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from packages.persistence.models import ExternalChatReservation
from packages.schemas.chat import ChatRequest


class IdempotencyConflict(Exception):
    pass


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    kind: Literal["user", "service"]
    identifier: str


@dataclass(frozen=True)
class Reservation:
    request_id: UUID
    trace_id: UUID
    created: bool


def reserve(
    session: Session,
    principal: AuthenticatedPrincipal,
    key: str,
    request: ChatRequest,
) -> Reservation:
    """Reserve identifiers in the caller's transaction; do not dispatch from this helper."""
    if session.get_bind().dialect.name != "postgresql":
        raise RuntimeError("External chat reservation requires PostgreSQL")
    if principal.kind not in {"user", "service"} or not 1 <= len(principal.identifier) <= 128:
        raise ValueError("Invalid authenticated principal")
    if not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", key):
        raise ValueError("Invalid idempotency key")

    key_digest = hashlib.sha256(key.encode("ascii")).hexdigest()
    canonical = json.dumps(
        {"version": 1, "request": request.model_dump(mode="json")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    request_digest = hashlib.sha256(canonical).hexdigest()
    request_id, trace_id = uuid4(), uuid4()
    inserted = session.scalar(
        insert(ExternalChatReservation)
        .values(
            request_id=request_id,
            trace_id=trace_id,
            principal_kind=principal.kind,
            principal_id=principal.identifier,
            key_digest=key_digest,
            request_digest=request_digest,
        )
        .on_conflict_do_nothing(
            constraint="uq_external_chat_principal_key",
        )
        .returning(ExternalChatReservation.request_id)
    )
    if inserted is not None:
        return Reservation(request_id=request_id, trace_id=trace_id, created=True)

    existing = session.scalar(
        select(ExternalChatReservation).where(
            ExternalChatReservation.principal_kind == principal.kind,
            ExternalChatReservation.principal_id == principal.identifier,
            ExternalChatReservation.key_digest == key_digest,
        )
    )
    if existing is None:
        raise RuntimeError("Idempotency reservation not visible in current transaction")
    if existing.request_digest != request_digest:
        raise IdempotencyConflict("Idempotency key already used for a different request")
    return Reservation(request_id=existing.request_id, trace_id=existing.trace_id, created=False)
