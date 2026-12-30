from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.persistence.models import AdminOperationAuditEvent, User, WorkerControlTask, WorkerNode
from packages.schemas.worker import (
    WorkerCapabilityStatus,
    WorkerControlAction,
    WorkerControlTaskCreate,
    WorkerControlTaskRead,
    WorkerControlTaskResultRequest,
    WorkerControlTaskStatus,
    WorkerInfo,
    WorkerStatus,
)
from packages.worker_nodes.service import WorkerRegistryService


CONTROL_TASK_TTL = timedelta(minutes=5)


class WorkerControlError(Exception):
    pass


class WorkerControlConflictError(WorkerControlError):
    pass


class WorkerControlConfirmationError(WorkerControlError):
    pass


class WorkerControlTaskService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        worker: WorkerInfo,
        request: WorkerControlTaskCreate,
        idempotency_key: str,
        actor: User,
        now: datetime | None = None,
    ) -> tuple[WorkerControlTask, bool]:
        timestamp = _utc(now)
        locked_worker = self.session.scalar(
            select(WorkerNode)
            .where(WorkerNode.worker_id == worker.worker_id)
            .with_for_update()
        )
        if locked_worker is None:
            raise WorkerControlConflictError("worker not found")
        worker = WorkerRegistryService(self.session).get(worker.worker_id, timestamp)
        expected_phrase = f"CONFIRM {request.action.value.upper()} {worker.worker_id}"
        if request.confirmation_phrase != expected_phrase:
            raise WorkerControlConfirmationError("confirmation phrase rejected")

        existing = self.session.scalar(
            select(WorkerControlTask).where(
                WorkerControlTask.worker_id == worker.worker_id,
                WorkerControlTask.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.action != request.action.value or existing.capability != request.capability.value:
                raise WorkerControlConflictError("idempotency key was already used for a different request")
            return existing, False

        if request.capability.value not in worker.capabilities:
            raise WorkerControlConflictError("worker has not declared this capability")
        capability_status = worker.capability_statuses.get(request.capability)
        if capability_status is None:
            raise WorkerControlConflictError("worker has not reported this capability status")
        if worker.effective_status != WorkerStatus.OFFLINE and (
            worker.status in {WorkerStatus.BUSY, WorkerStatus.TRAINING} or worker.current_task_id is not None
        ):
            raise WorkerControlConflictError("worker is busy; control action was not queued")

        if request.action == WorkerControlAction.START:
            if capability_status not in {WorkerCapabilityStatus.INSTALLED, WorkerCapabilityStatus.AVAILABLE}:
                raise WorkerControlConflictError("capability is not in a startable state")
        elif capability_status != WorkerCapabilityStatus.RUNNING:
            raise WorkerControlConflictError("capability is not running")
        elif worker.effective_status != WorkerStatus.ONLINE:
            raise WorkerControlConflictError("worker must be online before stopping or restarting a capability")

        self._expire_old_tasks(worker.worker_id, timestamp)
        pending = self.session.scalar(
            select(WorkerControlTask).where(
                WorkerControlTask.worker_id == worker.worker_id,
                WorkerControlTask.status.in_(
                    [WorkerControlTaskStatus.PENDING.value, WorkerControlTaskStatus.CLAIMED.value]
                ),
                WorkerControlTask.expires_at > timestamp,
            )
        )
        if pending is not None:
            raise WorkerControlConflictError("worker already has an outstanding control task")

        task = WorkerControlTask(
            worker_id=worker.worker_id,
            action=request.action.value,
            capability=request.capability.value,
            status=WorkerControlTaskStatus.PENDING.value,
            idempotency_key=idempotency_key,
            requested_by_user_id=actor.id,
            expires_at=timestamp + CONTROL_TASK_TTL,
        )
        self.session.add(task)
        self.session.flush()
        self.session.add(
            AdminOperationAuditEvent(
                actor_user_id=actor.id,
                action="worker.control.request",
                target="worker.control",
                result="accepted",
                request_id=idempotency_key,
                confirmation_matched=True,
                redacted_summary=f"{request.action.value} {request.capability.value} for {worker.worker_id}",
                metadata_={
                    "worker_id": worker.worker_id,
                    "action": request.action.value,
                    "capability": request.capability.value,
                    "task_id": str(task.id),
                    "expires_at": task.expires_at.isoformat(),
                },
            )
        )
        self.session.flush()
        return task, True

    def list_for_worker(
        self,
        worker_id: str,
        limit: int = 20,
        now: datetime | None = None,
    ) -> list[WorkerControlTask]:
        self._expire_old_tasks(worker_id, _utc(now))
        return list(
            self.session.scalars(
                select(WorkerControlTask)
                .where(WorkerControlTask.worker_id == worker_id)
                .order_by(WorkerControlTask.created_at.desc())
                .limit(limit)
            ).all()
        )

    def claim(self, worker_id: str, now: datetime | None = None) -> WorkerControlTask | None:
        timestamp = _utc(now)
        self._expire_old_tasks(worker_id, timestamp)
        active = self.session.scalar(
            select(WorkerControlTask)
            .where(
                WorkerControlTask.worker_id == worker_id,
                WorkerControlTask.status.in_(
                    [WorkerControlTaskStatus.PENDING.value, WorkerControlTaskStatus.CLAIMED.value]
                ),
                WorkerControlTask.expires_at > timestamp,
            )
            .order_by(WorkerControlTask.created_at.asc())
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if active is not None and active.status == WorkerControlTaskStatus.PENDING.value:
            active.status = WorkerControlTaskStatus.CLAIMED.value
            active.claimed_at = timestamp
            self.session.flush()
        return active

    def complete(
        self,
        worker_id: str,
        task_id: UUID,
        request: WorkerControlTaskResultRequest,
        now: datetime | None = None,
    ) -> WorkerControlTask:
        task = self.session.get(WorkerControlTask, task_id)
        if task is None or task.worker_id != worker_id:
            raise WorkerControlConflictError("control task not found for this worker")

        requested_status = request.status.value
        if task.status in {
            WorkerControlTaskStatus.SUCCEEDED.value,
            WorkerControlTaskStatus.FAILED.value,
        }:
            if task.status == requested_status and task.error_category == request.error_category:
                return task
            raise WorkerControlConflictError("control task already has a different result")

        timestamp = _utc(now)
        if _utc(task.expires_at) <= timestamp:
            task.status = WorkerControlTaskStatus.EXPIRED.value
            self.session.flush()
            return task
        if task.status != WorkerControlTaskStatus.CLAIMED.value:
            raise WorkerControlConflictError("control task must be claimed before completion")

        task.status = requested_status
        task.error_category = request.error_category.value if request.error_category is not None else None
        task.completed_at = timestamp
        self.session.flush()
        return task

    def _expire_old_tasks(self, worker_id: str, now: datetime) -> None:
        expired = self.session.scalars(
            select(WorkerControlTask).where(
                WorkerControlTask.worker_id == worker_id,
                WorkerControlTask.status.in_(
                    [WorkerControlTaskStatus.PENDING.value, WorkerControlTaskStatus.CLAIMED.value]
                ),
                WorkerControlTask.expires_at <= now,
            )
        ).all()
        for task in expired:
            task.status = WorkerControlTaskStatus.EXPIRED.value
        if expired:
            self.session.flush()


def task_read(task: WorkerControlTask) -> WorkerControlTaskRead:
    return WorkerControlTaskRead(
        task_id=task.id,
        worker_id=task.worker_id,
        action=task.action,
        capability=task.capability,
        status=task.status,
        idempotency_key=task.idempotency_key,
        requested_by_user_id=task.requested_by_user_id,
        created_at=task.created_at,
        expires_at=task.expires_at,
        claimed_at=task.claimed_at,
        completed_at=task.completed_at,
        error_category=task.error_category,
    )


def _utc(value: datetime | None) -> datetime:
    timestamp = value or datetime.now(UTC)
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)
