from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from packages.persistence.models import MemoryAtomRecord, PersonalMemoryEmbedding
from packages.schemas.chat import DEFAULT_CHAT_PERSONA_ID


def _personal_persona_scope(persona_id: str) -> ColumnElement[bool]:
    bound = MemoryAtomRecord.persona_id == persona_id
    if persona_id != DEFAULT_CHAT_PERSONA_ID:
        return bound
    # The Web manual-write API has no persona selector; its unbound records belong to the default persona.
    return or_(bound, and_(MemoryAtomRecord.persona_id.is_(None), MemoryAtomRecord.source_runtime_mode == "human"))


class MemoryRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, memory_id: UUID) -> MemoryAtomRecord | None:
        return self.session.get(MemoryAtomRecord, memory_id)

    def find_duplicate(
        self, *, content: str, scope: str, subject_id: str | None, persona_id: str | None,
        session_id: str | None,
    ) -> MemoryAtomRecord | None:
        statement = select(MemoryAtomRecord).where(
            MemoryAtomRecord.content == content,
            MemoryAtomRecord.scope == scope,
            MemoryAtomRecord.subject_id == subject_id,
            MemoryAtomRecord.persona_id == persona_id,
            MemoryAtomRecord.session_id == session_id,
            MemoryAtomRecord.valid_to.is_(None),
        )
        return self.session.scalar(statement)

    def search(
        self,
        *,
        scope: str | None,
        subject_id: str | None,
        persona_id: str | None,
        session_id: str | None,
        query: str | None,
        include_unconfirmed: bool,
        limit: int,
    ) -> list[MemoryAtomRecord]:
        statement: Select[tuple[MemoryAtomRecord]] = select(MemoryAtomRecord).where(
            MemoryAtomRecord.valid_to.is_(None),
            MemoryAtomRecord.scope != "personal",
        )
        if not include_unconfirmed:
            statement = statement.where(MemoryAtomRecord.confirmed.is_(True))
        if scope is not None:
            statement = statement.where(MemoryAtomRecord.scope == scope)
        if subject_id is not None:
            statement = statement.where(MemoryAtomRecord.subject_id == subject_id)
        if persona_id is not None:
            statement = statement.where(MemoryAtomRecord.persona_id == persona_id)
        if session_id is not None:
            statement = statement.where(MemoryAtomRecord.session_id == session_id)
        if query:
            statement = statement.where(MemoryAtomRecord.content.icontains(query, autoescape=True))
        statement = statement.order_by(MemoryAtomRecord.importance.desc()).limit(limit)
        return list(self.session.scalars(statement))

    def search_for_context(
        self,
        *,
        persona_id: str,
        subject_id: str,
        session_id: str,
        allow_personal: bool,
        group_key: str | None,
        limit: int = 20,
    ) -> list[MemoryAtomRecord]:
        visibility = [
            and_(
                MemoryAtomRecord.subject_id == subject_id,
                MemoryAtomRecord.session_id == session_id,
                MemoryAtomRecord.scope != "personal",
                MemoryAtomRecord.group_key.is_(None),
                MemoryAtomRecord.persona_id == persona_id,
            )
        ]
        if group_key is not None:
            visibility.append(and_(MemoryAtomRecord.scope == "group", MemoryAtomRecord.group_key == group_key,
                                   MemoryAtomRecord.persona_id == persona_id))
        elif allow_personal:
            visibility.append(and_(MemoryAtomRecord.scope == "personal", MemoryAtomRecord.subject_id == subject_id,
                                   _personal_persona_scope(persona_id)))
        now = datetime.now(UTC)
        statement: Select[tuple[MemoryAtomRecord]] = (
            select(MemoryAtomRecord)
            .where(
                or_(MemoryAtomRecord.valid_from.is_(None), MemoryAtomRecord.valid_from <= now),
                or_(MemoryAtomRecord.valid_to.is_(None), MemoryAtomRecord.valid_to > now),
                MemoryAtomRecord.confirmed.is_(True),
                or_(*visibility),
            )
            .order_by(MemoryAtomRecord.importance.desc(), MemoryAtomRecord.created_at.desc(), MemoryAtomRecord.id)
            .limit(limit)
        )
        return list(self.session.scalars(statement))

    def add(self, record: MemoryAtomRecord) -> MemoryAtomRecord:
        self.session.add(record)
        self.session.flush()
        return record

    def has_personal_embedding(self, subject_id: str, persona_id: str, model_id: str) -> bool:
        return self.session.scalar(select(PersonalMemoryEmbedding.memory_id).join(
            MemoryAtomRecord, PersonalMemoryEmbedding.memory_id == MemoryAtomRecord.id,
        ).where(
            MemoryAtomRecord.scope == "personal", MemoryAtomRecord.subject_id == subject_id,
            _personal_persona_scope(persona_id), MemoryAtomRecord.confirmed.is_(True),
            MemoryAtomRecord.valid_to.is_(None), PersonalMemoryEmbedding.embedding_model == model_id,
        ).limit(1)) is not None

    def personal_embeddings(self, ids: set[UUID], model_id: str) -> dict[UUID, list[float]]:
        if not ids:
            return {}
        rows = self.session.execute(select(
            PersonalMemoryEmbedding.memory_id, PersonalMemoryEmbedding.embedding,
        ).where(
            PersonalMemoryEmbedding.memory_id.in_(ids), PersonalMemoryEmbedding.embedding_model == model_id,
        ))
        return {memory_id: vector for memory_id, vector in rows}

    def export_records(
        self,
        *,
        persona_id: str | None,
        subject_id: str | None,
        confirmed_only: bool,
        active_only: bool,
    ) -> list[MemoryAtomRecord]:
        statement: Select[tuple[MemoryAtomRecord]] = select(MemoryAtomRecord).where(
            MemoryAtomRecord.scope != "personal",
        )
        if persona_id is not None:
            statement = statement.where(MemoryAtomRecord.persona_id == persona_id)
        if subject_id is not None:
            statement = statement.where(MemoryAtomRecord.subject_id == subject_id)
        if confirmed_only:
            statement = statement.where(MemoryAtomRecord.confirmed.is_(True))
        if active_only:
            statement = statement.where(MemoryAtomRecord.valid_to.is_(None))
        statement = statement.order_by(MemoryAtomRecord.created_at, MemoryAtomRecord.id)
        return list(self.session.scalars(statement))