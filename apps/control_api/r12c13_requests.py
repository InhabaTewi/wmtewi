"""Authenticated synthetic service requests for isolated R12-C staging."""

import hashlib
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from apps.control_api.r12c13_identity import require_r12c13_service
from packages.chat.request_reservations import AuthenticatedPrincipal, IdempotencyConflict, reserve
from packages.chat.service import ChatService
from packages.inference_jobs.service import InferenceJobService
from packages.persistence.models import (
    ExternalChatReservation,
    InferenceJob,
    InteractionTrace,
    R12C13RequestExecution,
    WorkerNode,
)
from packages.schemas.chat import ChatRequest
from packages.schemas.inference import InferenceJobStatus

router = APIRouter()


class SyntheticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=8192)


def _read_request(session: Session, principal: AuthenticatedPrincipal, request_id: UUID) -> dict[str, object]:
    reservation = session.scalar(select(ExternalChatReservation).where(
        ExternalChatReservation.request_id == request_id,
        ExternalChatReservation.principal_kind == principal.kind,
        ExternalChatReservation.principal_id == principal.identifier,
    ))
    if reservation is None:
        raise HTTPException(status_code=404, detail="Request not found")
    execution = session.get(R12C13RequestExecution, request_id)
    if execution is None:
        raise HTTPException(status_code=503, detail="Request execution requires recovery")
    job = session.get(InferenceJob, execution.job_id)
    trace = session.get(InteractionTrace, execution.trace_id)
    if (
        job is None or trace is None or execution.trace_id != reservation.trace_id
        or job.trace_id != execution.trace_id or job.request_id != request_id
    ):
        raise HTTPException(status_code=503, detail="Request execution requires recovery")
    now = datetime.now(UTC)
    deadline = job.expires_at if job.status == InferenceJobStatus.QUEUED.value else job.lease_expires_at
    if job.status in {InferenceJobStatus.QUEUED.value, InferenceJobStatus.CLAIMED.value} and deadline is not None:
        deadline = deadline.replace(tzinfo=UTC) if deadline.tzinfo is None else deadline
        if deadline <= now:
            InferenceJobService(session, scope_claim_validation_expiry=True).expire_due(
                now, job_id=job.id, worker_id=job.target_worker_id, only_exact_only=True,
            )
            session.commit()
            session.refresh(job)
    return {
        "request_id": str(request_id), "trace_id": str(execution.trace_id), "job_id": str(execution.job_id),
        "worker_id": job.target_worker_id, "status": job.status,
        "result": job.result_payload if job.status == InferenceJobStatus.SUCCEEDED.value else None,
        "error_code": job.error_code,
    }


@router.post("/r12c13/requests")
def create_request(
    payload: SyntheticRequest,
    response: Response,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_r12c13_service),
    session: Session = Depends(dependencies.get_session),
) -> dict[str, object]:
    key_scope = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()
    request = ChatRequest(
        channel="web", session_id=f"r12c13:{principal.identifier}:{key_scope}",
        user_id=f"r12c13-service:{principal.identifier}", text=payload.text,
        metadata={"synthetic": True},
    )
    try:
        reservation = reserve(session, principal, idempotency_key, request)
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail="Idempotency key conflicts with a previous request") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid idempotency key") from exc
    if reservation.created:
        worker_id = dependencies.settings.r12c10_exact_worker_id
        worker = session.scalar(select(WorkerNode).where(WorkerNode.worker_id == worker_id)) if worker_id else None
        if worker is None or not worker.model_alias or not worker.model_version or not worker.loaded_model:
            session.rollback()
            raise HTTPException(status_code=503, detail="Configured R12-C Worker model is unavailable")
        try:
            ChatService.queue_r12c13(
                session, request, request_id=reservation.request_id, trace_id=reservation.trace_id,
                worker_id=worker.worker_id, model_alias=worker.model_alias, model_source=worker.loaded_model,
                model_version=worker.model_version,
                ttl_seconds=dependencies.settings.local_worker_job_ttl_seconds,
            )
        except LookupError as exc:
            session.rollback()
            raise HTTPException(status_code=503, detail="Active persona is unavailable") from exc
        session.commit()
    result = _read_request(session, principal, reservation.request_id)
    response.status_code = 200 if result["status"] in {
        InferenceJobStatus.SUCCEEDED.value, InferenceJobStatus.FAILED.value, InferenceJobStatus.EXPIRED.value,
    } else 202
    return result


@router.get("/r12c13/requests/{request_id}")
def read_request(
    request_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_r12c13_service),
    session: Session = Depends(dependencies.get_session),
) -> dict[str, object]:
    return _read_request(session, principal, request_id)
