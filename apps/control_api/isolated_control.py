"""Versioned, opt-in control of one isolated Windows fixture."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.persistence.models import (
    IsolatedControlDeclaration,
    IsolatedControlEvent,
    IsolatedControlTask,
    User,
    WorkerNode,
)
from packages.schemas.worker import WorkerControlAction, WorkerControlTaskResultRequest, WorkerStatus
from packages.worker_nodes.service import WorkerNotFoundError, WorkerRegistryService

logger = logging.getLogger(__name__)


class FixtureAuditRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def audited(request: Request) -> Response:
            try:
                response = await handler(request)
            except HTTPException as error:
                logger.warning("fixture_control rejected status=%s", error.status_code)
                raise
            except RequestValidationError:
                logger.warning("fixture_control rejected status=422")
                raise
            response.headers["Cache-Control"] = "no-store"
            logger.info("fixture_control handled status=%s", response.status_code)
            return response

        return audited


router = APIRouter(tags=["isolated-fixture-control-v1"], route_class=FixtureAuditRoute)
SERVICE = "r11-control-fixture"
CAPABILITY = "fixture.control.v1"
TTL = timedelta(minutes=5)


class FixtureModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Declaration(FixtureModel):
    contract_version: Literal["1"] = "1"
    service: Literal["r11-control-fixture"]
    capability: Literal["fixture.control.v1"]
    state: Literal["available", "running", "unavailable"]


class CreateTask(FixtureModel):
    contract_version: Literal["1"] = "1"
    service: Literal["r11-control-fixture"]
    action: WorkerControlAction
    confirmation_phrase: str = Field(min_length=1, max_length=256)


class TaskRead(FixtureModel):
    contract_version: Literal["1"] = "1"
    service: Literal["r11-control-fixture"] = SERVICE
    capability: Literal["fixture.control.v1"] = CAPABILITY
    task_id: UUID
    worker_id: str
    action: WorkerControlAction
    status: Literal["PENDING", "CLAIMED", "SUCCEEDED", "FAILED", "EXPIRED"]
    idempotency_key: str
    expires_at: datetime
    claimed_at: datetime | None
    completed_at: datetime | None
    error_category: str | None


class EventRead(FixtureModel):
    task_id: UUID | None
    actor_kind: str
    actor_id: str
    event: str
    occurred_at: datetime


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _scope(worker_id: str) -> None:
    settings = dependencies.settings
    if (
        settings.app_env != "test"
        or not settings.isolated_control_worker_id
        or not settings.isolated_control_operator_user_id
        or worker_id != settings.isolated_control_worker_id
    ):
        raise HTTPException(404, "Not found")


def _operator(worker_id: str, user: User) -> None:
    _scope(worker_id)
    settings = dependencies.settings
    if (
        user.is_admin
        or user.role != "viewer"
        or str(user.id) != settings.isolated_control_operator_user_id
        or str(user.id) in settings.isolated_worker_observer_user_ids
    ):
        raise HTTPException(403, "Fixture operator access required")


def _worker(worker_id: str, authorization: str | None, session: Session) -> None:
    _scope(worker_id)
    if dependencies.resolve_bound_worker_id(authorization, session) != worker_id:
        raise HTTPException(403, "Worker identity required")
    _locked_worker(session, worker_id)
    if dependencies.resolve_bound_worker_id(authorization, session) != worker_id:
        raise HTTPException(403, "Worker identity required")


def _locked_worker(session: Session, worker_id: str) -> WorkerNode:
    worker = session.scalar(
        select(WorkerNode).where(WorkerNode.worker_id == worker_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if worker is None:
        raise HTTPException(404, "Worker not found")
    return worker


def _ready(session: Session, worker_id: str, now: datetime, action: str | None = None) -> None:
    try:
        worker = WorkerRegistryService(session).get(worker_id, now)
    except WorkerNotFoundError:
        raise HTTPException(404, "Worker not found") from None
    declaration = session.get(IsolatedControlDeclaration, worker_id)
    if worker.effective_status != WorkerStatus.ONLINE or worker.current_task_id is not None:
        raise HTTPException(409, "Worker not online and idle")
    if (
        declaration is None
        or _utc(declaration.declared_at) <= now - timedelta(seconds=dependencies.settings.worker_heartbeat_timeout_seconds)
        or declaration.state == "unavailable"
    ):
        raise HTTPException(409, "Fixture capability unavailable or stale")
    if action is not None and declaration.state != ("available" if action == "start" else "running"):
        raise HTTPException(409, "Fixture state does not permit action")


def _event(session: Session, worker_id: str, task_id: UUID | None, kind: str, actor: str, event: str) -> None:
    session.add(IsolatedControlEvent(
        worker_id=worker_id, task_id=task_id, actor_kind=kind, actor_id=actor,
        event=event, occurred_at=datetime.now(UTC),
    ))


def _read(task: IsolatedControlTask) -> TaskRead:
    status = task.status
    if status in {"PENDING", "CLAIMED"} and _utc(task.expires_at) <= datetime.now(UTC):
        status = "EXPIRED"
    return TaskRead(
        task_id=task.id, worker_id=task.worker_id, action=task.action, status=status,
        idempotency_key=task.idempotency_key, expires_at=task.expires_at,
        claimed_at=task.claimed_at, completed_at=task.completed_at, error_category=task.error_category,
    )


def _expire(session: Session, worker_id: str, now: datetime) -> None:
    tasks = session.scalars(select(IsolatedControlTask).where(
        IsolatedControlTask.worker_id == worker_id,
        IsolatedControlTask.status.in_(["PENDING", "CLAIMED"]),
        IsolatedControlTask.expires_at <= now,
    )).all()
    for task in tasks:
        task.status = "EXPIRED"
        _event(session, worker_id, task.id, "system", "expiry", "expired")
    session.flush()


@router.post("/api/workers/{worker_id}/fixture-control/v1/declaration", response_model=Declaration)
def declare_fixture(
    worker_id: str, request: Declaration, authorization: str | None = Header(default=None),
    session: Session = Depends(dependencies.get_session),
) -> Declaration:
    _worker(worker_id, authorization, session)
    declaration = session.get(IsolatedControlDeclaration, worker_id)
    if declaration is None:
        declaration = IsolatedControlDeclaration(worker_id=worker_id, state=request.state, declared_at=datetime.now(UTC))
        session.add(declaration)
    else:
        declaration.state, declaration.declared_at = request.state, datetime.now(UTC)
    _event(session, worker_id, None, "worker", worker_id, "declared")
    session.commit()
    return request


@router.post("/admin/fixture-control/v1/workers/{worker_id}/tasks", response_model=TaskRead)
def create_task(
    worker_id: str, request: CreateTask,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"),
    user: User = Depends(dependencies.require_current_user), session: Session = Depends(dependencies.get_session),
) -> TaskRead:
    _operator(worker_id, user)
    _locked_worker(session, worker_id)
    if request.confirmation_phrase != f"CONFIRM {request.action.value.upper()} {SERVICE} {worker_id}":
        raise HTTPException(422, "Confirmation phrase rejected")
    existing = session.scalar(select(IsolatedControlTask).where(
        IsolatedControlTask.worker_id == worker_id, IsolatedControlTask.idempotency_key == idempotency_key,
    ))
    if existing is not None:
        if existing.action != request.action.value:
            raise HTTPException(409, "Idempotency key already used")
        _expire(session, worker_id, datetime.now(UTC))
        session.commit()
        return _read(existing)
    now = datetime.now(UTC)
    _ready(session, worker_id, now, request.action.value)
    _expire(session, worker_id, now)
    pending = session.scalar(select(IsolatedControlTask.id).where(
        IsolatedControlTask.worker_id == worker_id, IsolatedControlTask.status.in_(["PENDING", "CLAIMED"]),
    ))
    if pending is not None:
        raise HTTPException(409, "Outstanding fixture task")
    task = IsolatedControlTask(
        worker_id=worker_id, action=request.action.value, status="PENDING", idempotency_key=idempotency_key,
        requested_by_user_id=user.id, expires_at=now + TTL,
    )
    session.add(task)
    session.flush()
    _event(session, worker_id, task.id, "operator", str(user.id), "created")
    session.commit()
    return _read(task)


@router.get("/admin/fixture-control/v1/workers/{worker_id}/tasks", response_model=list[TaskRead])
def list_tasks(
    worker_id: str, limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(dependencies.require_current_user), session: Session = Depends(dependencies.get_session),
) -> list[TaskRead]:
    _operator(worker_id, user)
    tasks = session.scalars(select(IsolatedControlTask).where(
        IsolatedControlTask.worker_id == worker_id,
    ).order_by(IsolatedControlTask.created_at.desc(), IsolatedControlTask.id.desc()).limit(limit)).all()
    _event(session, worker_id, None, "operator", str(user.id), "history_read")
    session.commit()
    return [_read(task) for task in tasks]


@router.get("/admin/fixture-control/v1/workers/{worker_id}/tasks/{task_id}", response_model=TaskRead)
def get_task(
    worker_id: str, task_id: UUID,
    user: User = Depends(dependencies.require_current_user), session: Session = Depends(dependencies.get_session),
) -> TaskRead:
    _operator(worker_id, user)
    task = session.scalar(select(IsolatedControlTask).where(
        IsolatedControlTask.worker_id == worker_id, IsolatedControlTask.id == task_id,
    ))
    if task is None:
        raise HTTPException(404, "Task not found")
    _event(session, worker_id, task.id, "operator", str(user.id), "task_read")
    session.commit()
    return _read(task)


@router.get("/admin/fixture-control/v1/workers/{worker_id}/events", response_model=list[EventRead])
def list_events(
    worker_id: str, limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(dependencies.require_current_user), session: Session = Depends(dependencies.get_session),
) -> list[EventRead]:
    _operator(worker_id, user)
    events = session.scalars(select(IsolatedControlEvent).where(
        IsolatedControlEvent.worker_id == worker_id,
    ).order_by(IsolatedControlEvent.occurred_at.desc(), IsolatedControlEvent.id.desc()).limit(limit)).all()
    _event(session, worker_id, None, "operator", str(user.id), "events_read")
    session.commit()
    return [EventRead(
        task_id=event.task_id, actor_kind=event.actor_kind, actor_id=event.actor_id,
        event=event.event, occurred_at=event.occurred_at,
    ) for event in events]


@router.post(
    "/api/workers/{worker_id}/fixture-control/v1/claim", response_model=TaskRead,
    responses={204: {"description": "No eligible task"}},
)
def claim_task(
    worker_id: str, authorization: str | None = Header(default=None),
    session: Session = Depends(dependencies.get_session),
) -> TaskRead | Response:
    _worker(worker_id, authorization, session)
    now = datetime.now(UTC)
    _expire(session, worker_id, now)
    task = session.scalar(select(IsolatedControlTask).where(
        IsolatedControlTask.worker_id == worker_id,
        IsolatedControlTask.status.in_(["PENDING", "CLAIMED"]),
    ).order_by(IsolatedControlTask.created_at.asc()).limit(1))
    if task is None:
        session.commit()
        return Response(status_code=204)
    _ready(session, worker_id, now, task.action if task.status == "PENDING" else None)
    if task.status == "PENDING":
        task.status, task.claimed_at = "CLAIMED", now
    _event(session, worker_id, task.id, "worker", worker_id, "claimed")
    session.commit()
    return _read(task)


@router.post("/api/workers/{worker_id}/fixture-control/v1/tasks/{task_id}/result", response_model=TaskRead)
def complete_task(
    worker_id: str, task_id: UUID, request: WorkerControlTaskResultRequest,
    authorization: str | None = Header(default=None), session: Session = Depends(dependencies.get_session),
) -> TaskRead:
    _worker(worker_id, authorization, session)
    task = session.scalar(select(IsolatedControlTask).where(
        IsolatedControlTask.id == task_id, IsolatedControlTask.worker_id == worker_id,
    ).with_for_update())
    if task is None:
        raise HTTPException(404, "Task not found")
    category = request.error_category.value if request.error_category else None
    if task.status in {"SUCCEEDED", "FAILED"}:
        if task.status != request.status.value or task.error_category != category:
            raise HTTPException(409, "Conflicting task result")
        _event(session, worker_id, task.id, "worker", worker_id, "result_replayed")
        session.commit()
        return _read(task)
    now = datetime.now(UTC)
    if _utc(task.expires_at) <= now:
        task.status = "EXPIRED"
        _event(session, worker_id, task.id, "worker", worker_id, "expired")
    elif task.status != "CLAIMED":
        raise HTTPException(409, "Task not claimed")
    else:
        task.status, task.completed_at, task.error_category = request.status.value, now, category
        _event(session, worker_id, task.id, "worker", worker_id, "result")
    session.commit()
    return _read(task)
