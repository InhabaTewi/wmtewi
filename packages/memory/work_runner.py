import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from packages.context_builder.history import summarize_history, visible_history
from packages.embedding_contract import GTE_MODEL_ID
from packages.knowledge.embedding import EmbeddingProvider
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService, PreparedDocument
from packages.memory.extraction import (
    SEMANTIC_EXTRACTION_PROMPT, ExtractedFact, SemanticExtraction, extract_fact, grounded_semantic_fact,
    semantic_eligible,
)
from packages.memory.service import MemoryNotFoundError, MemoryService, personal_memory_session_condition
from packages.memory.work_queue import MEMORY_WORK, claim, enqueue, finish, leased, record_failure
from packages.persistence.models import KnowledgeCollection, Message, PersonalSessionSummary, PersonalWork, SessionRecord, User
from packages.providers.base import LLMProvider, ProviderError, ProviderResponseError, ProviderUnavailableError
from packages.schemas.knowledge import KnowledgeDocumentCreate
from packages.schemas.memory import MemoryAtom, MemoryPolicy

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkInput:
    owner: UUID
    kind: str
    target: UUID
    data: dict[str, Any]
    policy: MemoryPolicy | None
    text: str
    session_id: str
    memory: MemoryAtom | None
    document: KnowledgeDocumentCreate | None


class PersonalWorkRunner:
    def __init__(self, sessions: sessionmaker[Session], embedding: EmbeddingProvider,
                 semantic: LLMProvider | None = None, *,
                 dependency_readiness: Callable[[], Awaitable[bool]] | None = None,
                 dependency_failure_pause_seconds: float = 45.0) -> None:
        if dependency_failure_pause_seconds <= 0:
            raise ValueError("Dependency failure pause must be positive")
        self.sessions = sessions
        self.embedding = embedding
        self.semantic = semantic
        self.dependency_readiness = dependency_readiness
        self.dependency_failure_pause_seconds = dependency_failure_pause_seconds
        self._last_readiness_check: float | None = None
        self._dependencies_available = False
        self._dependencies_paused = False
        self._pause_until = 0.0

    async def serve(self) -> None:
        while True:
            try:
                worked = await self.step()
            except SQLAlchemyError as exc:
                logger.error("Personal work database unavailable: %s", type(exc).__name__)
                worked = False
            if not worked:
                await asyncio.sleep(1)

    async def step(self) -> bool:
        if not await self._can_process():
            return False
        claimed = await asyncio.to_thread(self._claim)
        if claimed is None:
            return False
        job_id, token = claimed
        try:
            async with asyncio.timeout(150):
                await self._execute(job_id, token)
        except (KnowledgeNotFoundError, MemoryNotFoundError):
            await asyncio.to_thread(self._resolve_failure, job_id, token, None)
        except (ProviderError, TimeoutError, SQLAlchemyError) as exc:
            logger.warning("Personal work failed job=%s kind=%s", job_id, type(exc).__name__)
            self._pause_after_dependency_failure()
            await asyncio.to_thread(self._resolve_failure, job_id, token, exc)
        return True

    async def _can_process(self) -> bool:
        if self.dependency_readiness is None:
            return True
        now = asyncio.get_running_loop().time()
        if now < self._pause_until:
            return False
        if (
            self._last_readiness_check is None
            or now - self._last_readiness_check >= 5
        ):
            self._last_readiness_check = now
            self._dependencies_available = await self.dependency_readiness()
        if not self._dependencies_available:
            if not self._dependencies_paused:
                logger.info("Personal work consumer paused: inference dependencies unavailable")
                self._dependencies_paused = True
            return False
        if self._dependencies_paused:
            logger.info("Personal work consumer resumed: inference dependencies available")
            self._dependencies_paused = False
        return True

    def _pause_after_dependency_failure(self) -> None:
        if self.dependency_readiness is None:
            return
        self._dependencies_available = False
        self._dependencies_paused = True
        self._last_readiness_check = None
        self._pause_until = (
            asyncio.get_running_loop().time() + self.dependency_failure_pause_seconds
        )

    def _claim(self) -> tuple[UUID, UUID] | None:
        with self.sessions.begin() as session:
            return claim(session, datetime.now(UTC))

    def _resolve_failure(self, job_id: UUID, token: UUID, exc: Exception | None) -> None:
        with self.sessions.begin() as session:
            row = leased(session, job_id, token, lock=True)
            if row is not None:
                if exc is None:
                    finish(row, "cancelled")
                else:
                    record_failure(row, exc)

    def _allowed(self, session: Session, row: PersonalWork) -> bool:
        owner = session.scalar(select(User.id).where(User.id == row.owner_id, User.is_active.is_(True)))
        if owner is None:
            return False
        if row.kind in MEMORY_WORK:
            return MemoryService(session).policy(owner) != "off"
        return session.scalar(select(KnowledgeCollection.id).where(
            KnowledgeCollection.id == row.target_id, KnowledgeCollection.owner_user_id == owner,
        )) is not None

    def _load(self, job_id: UUID, token: UUID) -> WorkInput | None:
        text, session_id = "", ""
        memory = None
        document = None
        with self.sessions.begin() as session:
            row = leased(session, job_id, token)
            if row is None:
                return None
            if not self._allowed(session, row):
                raise MemoryNotFoundError(str(row.target_id))
            owner, kind, target, data = row.owner_id, row.kind, row.target_id, row.data
            policy = MemoryService(session).policy(owner) if kind == "extract" else None
            if kind in {"extract", "summary"}:
                message = session.scalar(select(Message).join(SessionRecord, SessionRecord.id == Message.session_id).where(
                    Message.id == target, Message.role == "user", SessionRecord.owner_user_id == owner,
                    personal_memory_session_condition(),
                ))
                if message is None:
                    raise MemoryNotFoundError(str(target))
                text, session_id = message.content, message.session_id
            elif kind == "memory_vector":
                memory = MemoryService(session).personal_for_index(owner, target, data["version"])
            elif kind in {"index_document", "reindex_document"}:
                store = KnowledgeService(session, self.embedding, target)
                if store.document_baseline(data["source"]) != (data["base_id"], data["next_version"]):
                    raise KnowledgeNotFoundError(data["source"])
                if kind == "reindex_document":
                    record = store.repository.active_by_source(data["source"])
                    if record is None:
                        raise KnowledgeNotFoundError(data["source"])
                    document = KnowledgeDocumentCreate(source_uri=record.source_uri, content=record.content)
                else:
                    document = KnowledgeDocumentCreate(source_uri=data["source"], content=data["content"])
            return WorkInput(owner, kind, target, data, policy, text, session_id, memory, document)

    async def _execute(self, job_id: UUID, token: UUID) -> None:
        job = await asyncio.to_thread(self._load, job_id, token)
        if job is None:
            return
        proposed = None
        vectors = None
        prepared = None
        if job.kind == "extract":
            if (
                job.data["local"] and job.policy != "explicit" and self.semantic is not None
                and extract_fact(job.text, []) is None and semantic_eligible(job.text)
            ):
                result = await self.semantic.generate([
                    {"role": "system", "content": SEMANTIC_EXTRACTION_PROMPT},
                    {"role": "user", "content": job.text},
                ], SemanticExtraction, str(job_id))
                if not isinstance(result, SemanticExtraction):
                    raise ProviderResponseError("Invalid memory extraction response")
                proposed = grounded_semantic_fact(job.text, result)
        elif job.memory is not None or job.document is not None:
            if self.embedding.model_id != GTE_MODEL_ID:
                raise ProviderUnavailableError("Private GTE indexing is not configured")
            if job.memory is not None:
                vectors = await self.embedding.aembed([job.memory.content])
            elif job.document is not None:
                prepared = await KnowledgeService.prepare_document(job.document, self.embedding)
        await asyncio.to_thread(self._commit, job_id, token, job, proposed, vectors, prepared)

    def _commit(
        self, job_id: UUID, token: UUID, job: WorkInput, proposed: ExtractedFact | None,
        vectors: list[list[float]] | None, prepared: PreparedDocument | None,
    ) -> None:
        owner, kind, target, data = job.owner, job.kind, job.target, job.data
        with self.sessions.begin() as session:
            service = MemoryService(session)
            service.lock_owner(owner)
            row = leased(session, job_id, token, lock=True)
            if row is None:
                return
            if not self._allowed(session, row):
                finish(row, "cancelled")
                return
            result_id = None
            if kind == "extract":
                extracted = service.extract_personal(
                    owner=owner, persona_id=data["persona"], session_id=job.session_id,
                    source_message_id=target, source_event_id=UUID(data["event"]), text=job.text,
                    proposals=[], runtime_mode=data["runtime"], review_fact=proposed,
                )
                if extracted is not None:
                    result_id = extracted.id
                    if data["embed"]:
                        enqueue(session, owner, "memory_vector", result_id, {"version": extracted.version})
            elif job.memory is not None and vectors is not None:
                service.store_personal_vector(owner, job.memory, self.embedding.model_id, vectors)
                result_id = job.memory.id
            elif kind == "summary":
                channel = session.scalar(select(SessionRecord.channel).where(
                    SessionRecord.id == job.session_id, SessionRecord.owner_user_id == owner,
                    personal_memory_session_condition(),
                ))
                if channel is None:
                    raise MemoryNotFoundError(job.session_id)
                entries = summarize_history(session, visible_history(job.session_id, str(owner), channel))
                session.merge(PersonalSessionSummary(
                    session_id=job.session_id, owner_id=owner, source_ids=[str(entry.source_message_id) for entry in entries],
                ))
            elif prepared is not None:
                result_id = KnowledgeService(session, self.embedding, target).store_prepared(
                    prepared, force_reindex=kind == "reindex_document",
                    baseline=(data["base_id"], data["next_version"]),
                ).id
            else:
                logger.error("Unrecognized personal work kind job=%s", job_id)
                finish(row, "failed")
                row.error = "InvalidWorkKind"
                return
            finish(row, "completed", result_id=result_id)
