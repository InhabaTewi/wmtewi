from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.operations.alerts import AlertService
from packages.persistence.models import WorkerNode
from packages.schemas.worker import WorkerStatus, effective_worker_status


def scan_worker_alerts(session: Session, *, heartbeat_timeout_seconds: int, now: datetime | None = None) -> int:
    observed_at = now or datetime.now(UTC)
    if observed_at.utcoffset() is None:
        raise ValueError("Worker scan time must include a timezone")
    if not 1 <= heartbeat_timeout_seconds <= 3600:
        raise ValueError("Worker heartbeat timeout must be between 1 and 3600 seconds")
    workers = session.execute(
        select(WorkerNode.id, WorkerNode.status, WorkerNode.last_heartbeat_at)
    ).all()
    alerts = AlertService(session)
    for worker in workers:
        status = effective_worker_status(
            WorkerStatus(worker.status), worker.last_heartbeat_at, observed_at, heartbeat_timeout_seconds,
        )
        alerts.observe_worker(worker.id, status == WorkerStatus.OFFLINE, observed_at)
    session.flush()
    return len(workers)
