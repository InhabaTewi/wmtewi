from datetime import UTC, datetime
import hashlib
import json
import logging
import re
from uuid import UUID

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from packages.knowledge.embedding import EmbeddingProvider, cosine_similarity, validate_embeddings
from packages.memory.extraction import ExtractedFact, extract_fact, fact_slot, fact_text, may_store
from packages.memory.repository import MemoryRepository
from packages.memory.work_queue import cancel_memory_work
from packages.persistence.config import settings
from packages.persistence.models import (
    MemoryAtomRecord, PersonalMemoryEmbedding, PersonalMemoryPreference, SessionRecord, User,
)
from packages.providers.base import ProviderError
from packages.schemas.memory import (
    MemoryAtom,
    MemoryCandidate,
    MemoryCandidateCreate,
    MemoryImportAtom,
    MemoryPolicy,
    MemorySearchRequest,
    MemorySupersedeRequest,
    MemoryType,
)

logger = logging.getLogger(__name__)
_GREETING = re.compile(r"(?:早|早安|你好|你好呀|晚上好|晚安|hi|hello|hey|good (?:morning|evening|night))[!！.。？?\s]*", re.I)
_STOP_WORDS = {"what", "which", "who", "why", "the", "me", "my", "we", "is", "a", "do", "i", "you", "did", "name"}


def personal_recall_requested(text: str) -> bool:
    return _GREETING.fullmatch(text.strip()) is None


def _recall_terms(text: str) -> set[str]:
    terms = set()
    for word in re.findall(r"[a-z]{2,}|[0-9]{2,}|[\u3400-\u9fff]+", fact_text(text)):
        if "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[index:index + 2] for index in range(len(word) - 1))
        elif word not in _STOP_WORDS:
            terms.add(word.removesuffix("s") if len(word) > 4 else word)
    return terms


QQ_PRIVATE_SESSION_PREFIX = "qq:private:"


def personal_memory_session(record: SessionRecord | None) -> bool:
    """Sessions whose owner may use personal memory: Web sessions and owned QQ private chats."""
    if record is None or record.owner_user_id is None:
        return False
    return record.channel == "web" or (
        record.channel == "qq" and record.id.startswith(QQ_PRIVATE_SESSION_PREFIX)
    )


def personal_memory_session_condition():
    return or_(
        SessionRecord.channel == "web",
        and_(SessionRecord.channel == "qq", SessionRecord.id.startswith(QQ_PRIVATE_SESSION_PREFIX)),
    )


class MemoryNotFoundError(Exception):
    pass


class MemoryWriteError(ValueError):
    pass


def qq_memory_group(record: SessionRecord | None) -> str | None:
    if record is None or record.channel != "qq" or not record.channel_user_key:
        return None
    prefix, separator, remainder = record.id.partition(":user:")
    if not separator or not prefix.startswith("qq:group:"):
        return None
    user_key, owner_separator, owner_id = remainder.partition(":owner:")
    if user_key != record.channel_user_key or (owner_separator and not owner_id):
        return None
    group_id = prefix.removeprefix("qq:group:")
    return f"qq:{group_id}" if group_id.isascii() and group_id.isdecimal() else None


class MemoryService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repository = MemoryRepository(session)

    def search(self, request: MemorySearchRequest) -> list[MemoryAtom]:
        return [self._to_dto(record) for record in self.repository.search(**request.model_dump())]

    def create_candidate(self, candidate: MemoryCandidateCreate) -> MemoryAtom:
        if candidate.scope == "personal":
            raise MemoryWriteError("Personal memory requires an authenticated owner")
        group_key = self._candidate_group(candidate)
        duplicate = self.repository.find_duplicate(
            content=candidate.content,
            scope=candidate.scope,
            subject_id=candidate.subject_id,
            persona_id=candidate.persona_id,
            session_id=candidate.session_id,
        )
        if duplicate is not None:
            return self._to_dto(duplicate)

        record = MemoryAtomRecord(
            type=candidate.type,
            subject_id=candidate.subject_id,
            object_id=candidate.object_id,
            persona_id=candidate.persona_id,
            session_id=candidate.session_id,
            content=candidate.content,
            scope=candidate.scope,
            group_key=group_key,
            importance=candidate.importance,
            confidence=candidate.confidence,
            confirmed=False,
            source_event_id=candidate.source_event_id,
            source_runtime_mode=candidate.source_runtime_mode,
        )
        return self._to_dto(self.repository.add(record))

    def confirm(self, memory_id: UUID) -> MemoryAtom:
        record = self._require(memory_id)
        record.confirmed = True
        self.session.flush()
        return self._to_dto(record)

    def supersede(self, memory_id: UUID, replacement: MemorySupersedeRequest) -> MemoryAtom:
        previous = self._require(memory_id)
        if replacement.scope == "personal":
            raise MemoryWriteError("Personal memory requires an authenticated owner")
        group_key = self._candidate_group(replacement)
        previous.valid_to = datetime.now(UTC)
        record = MemoryAtomRecord(
            type=replacement.type,
            subject_id=replacement.subject_id,
            object_id=replacement.object_id,
            persona_id=replacement.persona_id,
            session_id=replacement.session_id,
            content=replacement.content,
            scope=replacement.scope,
            group_key=group_key,
            importance=replacement.importance,
            confidence=replacement.confidence,
            confirmed=False,
            source_event_id=replacement.source_event_id,
            source_runtime_mode=replacement.source_runtime_mode,
            version=previous.version + 1,
            supersedes_id=previous.id,
        )
        return self._to_dto(self.repository.add(record))

    def _candidate_group(self, candidate: MemoryCandidateCreate) -> str | None:
        if candidate.scope != "group" or candidate.session_id is None:
            return None
        source = self.session.get(SessionRecord, candidate.session_id)
        group_key = qq_memory_group(source)
        if group_key is not None and (source is None or source.user_id != candidate.subject_id):
            raise MemoryWriteError("Group memory subject does not match its source session")
        return group_key

    def by_subject(self, subject_id: str) -> list[MemoryAtom]:
        return self.search(MemorySearchRequest(subject_id=subject_id))

    def by_context(
        self, *, persona_id: str, subject_id: str, session_id: str, allow_personal: bool = False,
        query: str | None = None, query_embedding: tuple[str, list[float]] | None = None,
    ) -> list[MemoryAtom]:
        record = self.session.get(SessionRecord, session_id)
        if record is not None and record.user_id != subject_id:
            return []
        group_key = qq_memory_group(record)
        personal = (
            allow_personal and personal_memory_session(record)
            and str(record.owner_user_id) == subject_id
        )
        if query is not None and not personal_recall_requested(query):
            personal = False
        atoms = self.repository.search_for_context(
            persona_id=persona_id, subject_id=subject_id, session_id=session_id,
            allow_personal=personal, group_key=group_key,
            limit=settings.personal_memory_candidate_limit if personal and query is not None else 20,
        )
        if personal and query is not None:
            scoped = [atom for atom in atoms if atom.scope == "personal"]
            legacy = [atom for atom in atoms if atom.scope != "personal"][:20]
            atoms = self._rank_personal(scoped, query, query_embedding) + legacy
        return [self._to_dto(atom) for atom in atoms]

    def _rank_personal(
        self, atoms: list[MemoryAtomRecord], query: str, query_embedding: tuple[str, list[float]] | None,
    ) -> list[MemoryAtomRecord]:
        model, vector = query_embedding if query_embedding is not None else ("", [])
        embeddings = self.repository.personal_embeddings({atom.id for atom in atoms}, model) if vector else {}
        query_terms = _recall_terms(query)
        ranked: list[tuple[float, MemoryAtomRecord]] = []
        for atom in atoms:
            keyword = len(query_terms & _recall_terms(atom.content))
            embedding = embeddings.get(atom.id)
            semantic = cosine_similarity(vector, embedding) if embedding is not None else 0.0
            if keyword or semantic >= 0.37:
                score = semantic + 0.22 * min(keyword, 4) + 0.06 * atom.importance + 0.04 * atom.confidence
                ranked.append((score, atom))
        ranked.sort(key=lambda result: -result[0])
        return [atom for _, atom in ranked[:settings.personal_memory_context_limit]]

    def policy(self, user_id: UUID) -> MemoryPolicy:
        record = self.session.get(PersonalMemoryPreference, user_id)
        value = record.policy if record else "review"
        if value == "high_confidence":
            return "high_confidence"
        if value == "explicit":
            return "explicit"
        if value == "review":
            return "review"
        return "off"

    def set_policy(self, user_id: UUID, policy: MemoryPolicy) -> None:
        self.lock_owner(user_id)
        self.session.merge(PersonalMemoryPreference(user_id=user_id, policy=policy))
        if policy == "off" and settings.personal_background_work_enabled:
            cancel_memory_work(self.session, user_id)

    def create_personal(self, owner: UUID, *, content: str, fact_type: MemoryType) -> MemoryAtom:
        content = content.strip()
        if not may_store(content):
            raise MemoryWriteError("Memory is empty, too large, or may contain credentials")
        self.lock_owner(owner)
        key = self._fact_key(owner, None, content)
        if self._has_fact(key):
            raise MemoryWriteError("A matching fact already exists or was forgotten")
        conflict = self._conflicting_fact(owner, None, fact_type, content)
        record = self.repository.add(MemoryAtomRecord(
            type=fact_type,
            subject_id=str(owner),
            content=content,
            scope="personal",
            importance=0.7,
            confidence=1.0,
            confirmed=conflict is None,
            source_runtime_mode="human",
            active_fact_key=key,
            supersedes_id=conflict.id if conflict is not None else None,
        ))
        return self._to_dto(record)

    def extract_personal(
        self,
        *,
        owner: UUID,
        persona_id: str,
        session_id: str,
        source_message_id: UUID,
        source_event_id: UUID,
        text: str,
        proposals: list[MemoryCandidate],
        runtime_mode: str,
        review_fact: ExtractedFact | None = None,
    ) -> MemoryAtom | None:
        fact = extract_fact(text, proposals) or review_fact
        if fact is None:
            return None
        self.lock_owner(owner)
        policy = self.policy(owner)
        if policy == "off" or (policy == "explicit" and not fact.explicit):
            return None
        if self.session.scalar(select(MemoryAtomRecord.id).where(
            MemoryAtomRecord.source_message_id == source_message_id,
            MemoryAtomRecord.scope == "personal", MemoryAtomRecord.subject_id == str(owner),
            MemoryAtomRecord.persona_id == persona_id,
        ).limit(1)) is not None:
            return None
        key = self._fact_key(owner, persona_id, fact.content)
        if self._has_fact(key):
            return None
        conflict = self._conflicting_fact(owner, persona_id, fact.type, fact.content)
        record = self.repository.add(MemoryAtomRecord(
            type=fact.type,
            subject_id=str(owner),
            persona_id=persona_id,
            session_id=session_id,
            content=fact.content,
            scope="personal",
            importance=0.7 if fact.explicit else 0.5,
            confidence=0.95 if fact.eligible_for_auto_confirm else 0.5,
            confirmed=conflict is None and policy in {"high_confidence", "explicit"} and fact.eligible_for_auto_confirm,
            source_event_id=source_event_id,
            source_message_id=source_message_id,
            source_runtime_mode=runtime_mode,
            active_fact_key=key,
            supersedes_id=conflict.id if conflict is not None else None,
        ))
        return self._to_dto(record)

    async def index_personal(self, owner: UUID, memory: MemoryAtom, provider: EmbeddingProvider) -> None:
        try:
            vectors = await provider.aembed([memory.content])
            self.store_personal_vector(owner, memory, provider.model_id, vectors)
            self.session.commit()
        except (ProviderError, SQLAlchemyError, MemoryNotFoundError) as exc:
            self.session.rollback()
            logger.warning("Personal memory indexing did not complete memory=%s kind=%s", memory.id, type(exc).__name__)

    def store_personal_vector(
        self, owner: UUID, memory: MemoryAtom, model_id: str, vectors: list[list[float]],
    ) -> None:
        validate_embeddings(vectors, 1)
        self.lock_owner(owner)
        current = self._active_personal(owner, memory.id)
        if current.content != memory.content or current.version != memory.version:
            raise MemoryNotFoundError(str(memory.id))
        self.session.merge(PersonalMemoryEmbedding(
            memory_id=memory.id, embedding_model=model_id, embedding=vectors[0],
        ))

    def personal_memories(
        self, owner: UUID, *, query: str | None = None, limit: int = 50, include_history: bool = False,
    ) -> list[MemoryAtom]:
        statement = select(MemoryAtomRecord).where(
            MemoryAtomRecord.subject_id == str(owner),
            MemoryAtomRecord.scope == "personal",
            MemoryAtomRecord.forgotten_fact_key.is_(None),
        )
        if not include_history:
            statement = statement.where(MemoryAtomRecord.valid_to.is_(None))
        if query:
            statement = statement.where(MemoryAtomRecord.content.icontains(query, autoescape=True))
        statement = statement.order_by(MemoryAtomRecord.updated_at.desc(), MemoryAtomRecord.id).limit(limit)
        return [self._to_dto(record) for record in self.session.scalars(statement)]

    def confirm_personal(self, owner: UUID, memory_id: UUID) -> MemoryAtom:
        self.lock_owner(owner)
        record = self._active_personal(owner, memory_id)
        if not record.confirmed:
            previous = self._conflicting_fact(owner, record.persona_id, record.type, record.content)
            if (previous.id if previous is not None else None) != record.supersedes_id:
                raise MemoryWriteError("The prior fact changed; resolve the conflict with the current fact")
            if previous is not None:
                previous.valid_to = datetime.now(UTC)
                previous.active_fact_key = None
                record.version = previous.version + 1
        record.confirmed = True
        self.session.flush()
        return self._to_dto(record)

    def correct_personal(self, owner: UUID, memory_id: UUID, content: str) -> MemoryAtom:
        if not may_store(content):
            raise MemoryWriteError("Memory is empty, too large, or may contain credentials")
        self.lock_owner(owner)
        old = self._active_personal(owner, memory_id)
        if not old.confirmed and old.supersedes_id is not None:
            raise MemoryWriteError("Confirm or discard the conflicting candidate before correcting it")
        key = self._fact_key(owner, old.persona_id, content)
        if key == old.active_fact_key and old.confirmed and old.content == content:
            return self._to_dto(old)
        if key != old.active_fact_key and self._has_fact(key):
            raise MemoryWriteError("A matching fact already exists or was forgotten")
        competing = self._conflicting_fact(owner, old.persona_id, old.type, content)
        if competing is not None and competing.id != old.id:
            raise MemoryWriteError("Correct the existing confirmed fact instead")
        old.valid_to = datetime.now(UTC)
        old.active_fact_key = None
        if settings.personal_background_work_enabled:
            cancel_memory_work(self.session, owner, old.id)
        self.session.flush()
        return self._to_dto(self.repository.add(MemoryAtomRecord(
            type=old.type, subject_id=str(owner), persona_id=old.persona_id, session_id=old.session_id,
            content=content, scope="personal", importance=old.importance, confidence=1.0, confirmed=True,
            source_runtime_mode="human", active_fact_key=key, supersedes_id=old.id, version=old.version + 1,
        )))

    def forget_personal(self, owner: UUID, memory_id: UUID) -> None:
        self.lock_owner(owner)
        record: MemoryAtomRecord | None = self._active_personal(owner, memory_id)
        while record is not None:
            ancestor = record.supersedes_id if record.confirmed else None
            record.forgotten_fact_key = self._fact_key(owner, record.persona_id, record.content)
            record.content = ""
            record.confirmed = False
            record.valid_to = datetime.now(UTC)
            record.active_fact_key = None
            if settings.personal_background_work_enabled:
                cancel_memory_work(self.session, owner, record.id)
                if record.source_message_id is not None:
                    cancel_memory_work(self.session, owner, record.source_message_id)
            self.session.execute(delete(PersonalMemoryEmbedding).where(PersonalMemoryEmbedding.memory_id == record.id))
            record = self.session.scalar(select(MemoryAtomRecord).where(
                MemoryAtomRecord.id == ancestor,
                MemoryAtomRecord.scope == "personal",
                MemoryAtomRecord.subject_id == str(owner),
            )) if ancestor else None
        self.session.flush()

    def lock_owner(self, owner: UUID) -> None:
        if self.session.scalar(select(User.id).where(User.id == owner, User.is_active.is_(True)).with_for_update()) is None:
            raise MemoryNotFoundError(str(owner))

    def personal_for_index(self, owner: UUID, memory_id: UUID, version: int) -> MemoryAtom:
        record = self._active_personal(owner, memory_id)
        if record.version != version:
            raise MemoryNotFoundError(str(memory_id))
        return self._to_dto(record)

    def _active_personal(self, owner: UUID, memory_id: UUID) -> MemoryAtomRecord:
        record = self.session.scalar(select(MemoryAtomRecord).where(
            MemoryAtomRecord.id == memory_id,
            MemoryAtomRecord.scope == "personal",
            MemoryAtomRecord.subject_id == str(owner),
            MemoryAtomRecord.valid_to.is_(None),
        ))
        if record is None:
            raise MemoryNotFoundError(str(memory_id))
        return record

    def _conflicting_fact(
        self, owner: UUID, persona_id: str | None, fact_type: str, content: str,
    ) -> MemoryAtomRecord | None:
        slot = fact_slot(content)
        if slot is None:
            return None
        active = self.session.scalars(select(MemoryAtomRecord).where(
            MemoryAtomRecord.subject_id == str(owner),
            MemoryAtomRecord.persona_id == persona_id,
            MemoryAtomRecord.scope == "personal",
            MemoryAtomRecord.type == fact_type,
            MemoryAtomRecord.confirmed.is_(True),
            MemoryAtomRecord.valid_to.is_(None),
        ).order_by(MemoryAtomRecord.created_at.desc(), MemoryAtomRecord.id))
        return next((record for record in active if fact_slot(record.content) == slot), None)

    def _has_fact(self, key: str) -> bool:
        return self.session.scalar(select(MemoryAtomRecord.id).where(
            (MemoryAtomRecord.active_fact_key == key) | (MemoryAtomRecord.forgotten_fact_key == key)
        ).limit(1)) is not None

    @staticmethod
    def _fact_key(owner: UUID, persona_id: str | None, content: str) -> str:
        return hashlib.sha256(json.dumps([str(owner), persona_id, fact_text(content)]).encode()).hexdigest()

    def export_records(
        self,
        *,
        persona_id: str | None = None,
        subject_id: str | None = None,
        active_only: bool = True,
        confirmed_only: bool = True,
    ) -> list[MemoryImportAtom]:
        return [
            MemoryImportAtom(
                **self._to_dto(record).model_dump(),
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
            for record in self.repository.export_records(
                persona_id=persona_id,
                subject_id=subject_id,
                confirmed_only=confirmed_only,
                active_only=active_only,
            )
        ]

    def import_record(self, atom: MemoryImportAtom, *, on_conflict: str = "error") -> str:
        if atom.scope == "personal":
            raise MemoryWriteError("Personal memory cannot be restored from a legacy export")
        existing = self.repository.get(atom.id)
        if existing is not None:
            if existing.content == atom.content:
                return "skipped"
            if on_conflict == "skip":
                return "conflicted"
            raise ValueError(f"memory conflict for stable ID {atom.id}")
        if atom.supersedes_id is not None and self.repository.get(atom.supersedes_id) is None:
            raise ValueError(f"supersedes_id {atom.supersedes_id} does not exist")
        self.repository.add(
            MemoryAtomRecord(
                id=atom.id,
                type=atom.type,
                subject_id=atom.subject_id,
                object_id=atom.object_id,
                persona_id=atom.persona_id,
                session_id=atom.session_id,
                content=atom.content,
                scope=atom.scope,
                importance=atom.importance,
                confidence=atom.confidence,
                confirmed=atom.confirmed,
                source_event_id=atom.source_event_id,
                source_runtime_mode=atom.source_runtime_mode,
                valid_from=atom.valid_from,
                valid_to=atom.valid_to,
                version=atom.version,
                supersedes_id=atom.supersedes_id,
                created_at=atom.created_at,
                updated_at=atom.updated_at,
            )
        )
        return "inserted"

    def _require(self, memory_id: UUID) -> MemoryAtomRecord:
        record = self.repository.get(memory_id)
        if record is None or record.scope == "personal":
            raise MemoryNotFoundError(str(memory_id))
        return record

    @staticmethod
    def _to_dto(record: MemoryAtomRecord) -> MemoryAtom:
        return MemoryAtom(
            id=record.id,
            type=record.type,
            subject_id=record.subject_id,
            object_id=record.object_id,
            persona_id=record.persona_id,
            session_id=record.session_id,
            content=record.content,
            scope=record.scope,
            importance=record.importance,
            confidence=record.confidence,
            confirmed=record.confirmed,
            source_event_id=record.source_event_id,
            source_message_id=record.source_message_id,
            source_runtime_mode=record.source_runtime_mode,
            valid_from=record.valid_from,
            valid_to=record.valid_to,
            version=record.version,
            supersedes_id=record.supersedes_id,
        )