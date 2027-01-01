from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.knowledge.service import KnowledgeService
from packages.memory.service import MemoryNotFoundError, MemoryService, MemoryWriteError
from packages.memory.work_queue import enqueue
from packages.persistence.config import settings
from packages.persistence.models import User
from packages.schemas.memory import MemoryAtom, MemoryPolicy, MemoryType

router = APIRouter(prefix="/user/memory", tags=["personal-memory"])
Owner = Annotated[User, Depends(dependencies.require_current_user)]
Database = Annotated[Session, Depends(dependencies.get_session)]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: MemoryPolicy


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str = Field(min_length=1, max_length=512)


class ManualMemory(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    type: MemoryType = "stable_fact"
    content: str = Field(min_length=1, max_length=512)


@router.get("/policy")
def get_policy(owner: Owner, session: Database) -> Policy:
    return Policy(policy=MemoryService(session).policy(owner.id))


@router.put("/policy")
def put_policy(payload: Policy, owner: Owner, session: Database) -> Policy:
    MemoryService(session).set_policy(owner.id, payload.policy)
    session.commit()
    return payload


@router.get("")
def list_memories(
    owner: Owner, session: Database, query: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50, history: bool = False,
) -> list[MemoryAtom]:
    return MemoryService(session).personal_memories(owner.id, query=query, limit=limit, include_history=history)


@router.post("", status_code=201)
async def create_memory(
    payload: ManualMemory, owner: Owner, session: Database,
    knowledge: Annotated[KnowledgeService, Depends(dependencies.get_knowledge_service)],
) -> MemoryAtom:
    memory_service = MemoryService(session)
    try:
        memory = memory_service.create_personal(owner.id, content=payload.content, fact_type=payload.type)
    except MemoryNotFoundError as exc:
        raise HTTPException(404, "Memory owner not found") from exc
    except MemoryWriteError as exc:
        raise HTTPException(409, str(exc)) from exc
    index = dependencies.personal_gte_available(knowledge)
    if memory.confirmed and index and settings.personal_background_work_enabled:
        enqueue(session, owner.id, "memory_vector", memory.id, {"version": memory.version})
    session.commit()
    if memory.confirmed and index and not settings.personal_background_work_enabled:
        await memory_service.index_personal(owner.id, memory, knowledge.embedding_provider)
    return memory


@router.post("/{memory_id}/confirm")
async def confirm(
    memory_id: UUID, owner: Owner, session: Database,
    knowledge: Annotated[KnowledgeService, Depends(dependencies.get_knowledge_service)],
) -> MemoryAtom:
    memory_service = MemoryService(session)
    try:
        memory = memory_service.confirm_personal(owner.id, memory_id)
    except MemoryNotFoundError as exc:
        raise HTTPException(404, "Memory not found") from exc
    except MemoryWriteError as exc:
        raise HTTPException(409, str(exc)) from exc
    index = dependencies.personal_gte_available(knowledge)
    manually_authored = memory.source_runtime_mode == "human"
    if index and settings.personal_background_work_enabled and (
        manually_authored or memory_service.policy(owner.id) != "off"
    ):
        enqueue(session, owner.id, "memory_vector", memory.id, {"version": memory.version})
    session.commit()
    if index and not settings.personal_background_work_enabled and manually_authored:
        await memory_service.index_personal(owner.id, memory, knowledge.embedding_provider)
    return memory


@router.patch("/{memory_id}")
async def correct(
    memory_id: UUID, payload: Correction, owner: Owner, session: Database,
    knowledge: Annotated[KnowledgeService, Depends(dependencies.get_knowledge_service)],
) -> MemoryAtom:
    memory_service = MemoryService(session)
    try:
        memory = memory_service.correct_personal(owner.id, memory_id, payload.content)
    except MemoryNotFoundError as exc:
        raise HTTPException(404, "Memory not found") from exc
    except MemoryWriteError as exc:
        raise HTTPException(422, str(exc)) from exc
    index = dependencies.personal_gte_available(knowledge)
    if index and settings.personal_background_work_enabled and memory_service.policy(owner.id) != "off":
        enqueue(session, owner.id, "memory_vector", memory.id, {"version": memory.version})
    session.commit()
    if index and not settings.personal_background_work_enabled:
        await memory_service.index_personal(owner.id, memory, knowledge.embedding_provider)
    return memory


@router.delete("/{memory_id}", status_code=204)
def forget(memory_id: UUID, owner: Owner, session: Database) -> Response:
    try:
        MemoryService(session).forget_personal(owner.id, memory_id)
    except MemoryNotFoundError as exc:
        raise HTTPException(404, "Memory not found") from exc
    session.commit()
    return Response(status_code=204)
