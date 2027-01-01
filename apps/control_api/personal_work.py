import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from apps.control_api import dependencies
from apps.control_api.personal_memory import Database, Owner
from packages.embedding_contract import GTE_MODEL_ID
from packages.memory.service import MemoryService
from packages.memory.work_queue import MEMORY_WORK, finish
from packages.memory.work_runner import PersonalWorkRunner
from packages.persistence.models import PersonalWork
from packages.providers.pool_chat import PoolExtractionProvider

router = APIRouter(prefix="/user/work", tags=["personal-work"])


class WorkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: str
    state: str
    attempts: int
    error: str | None
    result_id: UUID | None
    created_at: datetime


@asynccontextmanager
async def lifespan(_app) -> AsyncIterator[None]:
    settings = dependencies.settings
    if not settings.personal_background_work_enabled:
        yield
        return
    with dependencies.SessionLocal() as session:
        embedding = dependencies.create_knowledge_service(session).embedding_provider
    semantic = PoolExtractionProvider(
        dependencies.SessionLocal, settings.web_pool_worker_id,
    ) if settings.web_pool_worker_id else None

    async def dependencies_ready() -> bool:
        if not settings.personal_gte_enabled or settings.embedding_model != GTE_MODEL_ID:
            return False
        if await dependencies.check_embedding_readiness() != "healthy":
            return False
        return semantic is None or await semantic.health()

    runner = PersonalWorkRunner(
        dependencies.SessionLocal,
        embedding,
        semantic,
        dependency_readiness=dependencies_ready,
        dependency_failure_pause_seconds=settings.worker_heartbeat_timeout_seconds,
    )
    task = asyncio.create_task(runner.serve())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await embedding.aclose()
        if semantic is not None:
            await semantic.aclose()


def _enabled() -> None:
    if not dependencies.settings.personal_background_work_enabled:
        raise HTTPException(503, "Personal work is not enabled")


@router.get("")
def list_work(owner: Owner, session: Database, limit: Annotated[int, Query(ge=1, le=100)] = 30) -> list[WorkRead]:
    _enabled()
    return [WorkRead.model_validate(row) for row in session.scalars(select(PersonalWork).where(
        PersonalWork.owner_id == owner.id,
    ).order_by(PersonalWork.created_at.desc(), PersonalWork.id).limit(limit))]


def _owned_job(job_id: UUID, owner: Owner, session: Database) -> PersonalWork:
    _enabled()
    MemoryService(session).lock_owner(owner.id)
    row = session.scalar(select(PersonalWork).where(
        PersonalWork.owner_id == owner.id, PersonalWork.id == job_id,
    ).with_for_update())
    if row is None:
        raise HTTPException(404, "Work not found")
    return row


@router.post("/{job_id}/retry")
def retry(job_id: UUID, owner: Owner, session: Database) -> WorkRead:
    row = _owned_job(job_id, owner, session)
    if row.state != "failed" or row.error == "InvalidWorkKind" or (
        row.kind in MEMORY_WORK and MemoryService(session).policy(owner.id) == "off"
    ):
        raise HTTPException(409, "Work cannot be retried")
    row.state, row.attempts, row.error = "pending", 0, None
    row.available_at = datetime.now(UTC)
    session.commit()
    return WorkRead.model_validate(row)


@router.post("/{job_id}/cancel")
def cancel(job_id: UUID, owner: Owner, session: Database) -> WorkRead:
    row = _owned_job(job_id, owner, session)
    if row.state not in {"pending", "retry", "running", "failed"}:
        raise HTTPException(409, "Work cannot be cancelled")
    finish(row, "cancelled")
    session.commit()
    return WorkRead.model_validate(row)
