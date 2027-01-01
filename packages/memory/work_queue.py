import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from packages.persistence.models import PersonalWork

MAX_ATTEMPTS = 5
WORK_LEASE = timedelta(minutes=3)
MEMORY_WORK = ("extract", "memory_vector", "summary")


def enqueue(
    session: Session, owner: UUID, kind: str, target: UUID, data: dict,
) -> PersonalWork:
    key = hashlib.sha256(json.dumps([str(owner), kind, str(target), data], sort_keys=True).encode()).hexdigest()
    query = select(PersonalWork).where(PersonalWork.dedup_key == key)
    existing = session.scalar(query)
    if existing is not None:
        return existing
    row = PersonalWork(owner_id=owner, kind=kind, target_id=target, dedup_key=key, data=data,
                       state="pending", attempts=0, available_at=datetime.now(UTC))
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
    except IntegrityError:
        existing = session.scalar(query)
        if existing is None:
            raise
        return existing
    return row


def claim(session: Session, now: datetime) -> tuple[UUID, UUID] | None:
    expired = and_(PersonalWork.state == "running", PersonalWork.lease_until <= now)
    session.execute(update(PersonalWork).where(expired, PersonalWork.attempts >= MAX_ATTEMPTS).values(
        state="failed", error="LeaseExpired", lease_token=None, lease_until=None,
    ))
    eligible = or_(expired, and_(PersonalWork.state.in_(("pending", "retry")), PersonalWork.available_at <= now))
    job_id = session.scalar(select(PersonalWork.id).where(eligible).order_by(
        PersonalWork.available_at, PersonalWork.id,
    ).limit(1).with_for_update(skip_locked=True))
    if job_id is None:
        return None
    token = uuid4()
    transition = update(PersonalWork).where(PersonalWork.id == job_id, eligible).values(
        state="running", attempts=PersonalWork.attempts + 1, lease_until=now + WORK_LEASE, lease_token=token,
    )
    if session.get_bind().dialect.name == "sqlite":
        # The preceding UPDATE already holds SQLite's write lock. Count only the guarded transition.
        updated = session.execute(transition.execution_options(synchronize_session=False))
        if updated.rowcount != 1:
            return None
        session.expire_all()
    elif session.execute(transition.returning(PersonalWork.id)).scalar_one_or_none() is None:
        return None
    return job_id, token


def leased(session: Session, job_id: UUID, token: UUID, *, lock: bool = False) -> PersonalWork | None:
    query = select(PersonalWork).where(
        PersonalWork.id == job_id, PersonalWork.state == "running", PersonalWork.lease_token == token,
        PersonalWork.lease_until > datetime.now(UTC),
    )
    return session.scalar(query.with_for_update() if lock else query)


def finish(row: PersonalWork, state: str, *, result_id: UUID | None = None) -> None:
    row.state, row.result_id = state, result_id
    row.lease_token, row.lease_until, row.error = None, None, None
    row.data = {}


def record_failure(row: PersonalWork, error: Exception) -> None:
    row.error = type(error).__name__
    row.state = "failed" if row.attempts >= MAX_ATTEMPTS else "retry"
    row.available_at = datetime.now(UTC) + timedelta(seconds=5 * 2 ** (row.attempts - 1))
    row.lease_token, row.lease_until = None, None


def cancel_memory_work(session: Session, owner: UUID, target: UUID | None = None) -> None:
    query = update(PersonalWork).where(
        PersonalWork.owner_id == owner, PersonalWork.kind.in_(MEMORY_WORK),
        PersonalWork.state.in_(("pending", "running", "retry", "failed")),
    )
    if target is not None:
        query = query.where(PersonalWork.target_id == target)
    session.execute(query.values(state="cancelled", lease_token=None, lease_until=None, data={}, error=None))
