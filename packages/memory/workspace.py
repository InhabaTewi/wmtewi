from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from packages.persistence.models import BehaviorExample, CharacterCard, CharacterScopeBinding, MemoryAtomRecord, MemoryLink, Message, SessionRecord, TrainingCandidate
from packages.persistence.ordering import message_order_asc, message_order_desc
from packages.schemas.admin import MemoryWorkspaceAtomRead, MemoryWorkspaceRelationshipRead, MemoryWorkspaceTimelineRead, MemoryWorkspaceTrainingRead, MemoryWorkspaceTurnRead


def preview(value: str | None, limit: int = 160) -> str:
    normalized = " ".join((value or "").split())
    return normalized if len(normalized) <= limit else f"{normalized[:limit - 1]}..."


@dataclass(frozen=True)
class MemoryWorkspaceFilters:
    scope: str | None = None
    card_id: str | None = None
    session_id: str | None = None
    user_id: str | None = None
    semantic_type: str | None = None
    role: str | None = None
    source: str | None = None
    keyword: str | None = None
    limit: int = 20
    page: int = 1


class MemoryWorkspaceService:
    def __init__(self, session: Session) -> None:
        self.session = session

    sort_fields = {
        "atoms": {"created_at", "semantic_type"},
        "timeline": {"occurred_at", "event_type"},
        "relationships": {"source_id", "target_id", "relation"},
        "turns": {"created_at", "role"},
        "training_examples": {"created_at", "kind", "status"},
    }

    def validate_sort(self, view: str, sort_by: str | None, sort_order: str) -> None:
        if view not in self.sort_fields or sort_order not in {"asc", "desc"} or sort_by and sort_by not in self.sort_fields[view]:
            raise ValueError("Unsupported Memory Workspace view or sort field.")

    def _atom_statement(self, filters: MemoryWorkspaceFilters):
        statement = select(MemoryAtomRecord).where(
            MemoryAtomRecord.valid_to.is_(None), MemoryAtomRecord.scope != "personal",
        )
        if filters.scope:
            statement = statement.where(MemoryAtomRecord.scope == filters.scope)
        if filters.card_id:
            card = self.session.scalar(select(CharacterCard).where(CharacterCard.card_id == filters.card_id))
            scopes = list(self.session.scalars(select(CharacterScopeBinding.scope).where(CharacterScopeBinding.card_id == card.id))) if card else []
            statement = statement.where(MemoryAtomRecord.scope.in_(scopes or ["__no_matching_scope__"]))
        if filters.session_id:
            statement = statement.where(MemoryAtomRecord.session_id == filters.session_id)
        if filters.user_id:
            statement = statement.where(MemoryAtomRecord.subject_id == filters.user_id)
        if filters.semantic_type:
            statement = statement.where(MemoryAtomRecord.type == filters.semantic_type)
        if filters.source:
            statement = statement.where(MemoryAtomRecord.source_runtime_mode == filters.source)
        if filters.keyword:
            statement = statement.where(MemoryAtomRecord.content.ilike(f"%{filters.keyword}%"))
        return statement

    def _turn_statement(self, filters: MemoryWorkspaceFilters):
        statement = select(Message).join(SessionRecord, Message.session_id == SessionRecord.id)
        if filters.session_id:
            statement = statement.where(Message.session_id == filters.session_id)
        if filters.user_id:
            statement = statement.where(SessionRecord.owner_user_id == filters.user_id)
        if filters.role:
            statement = statement.where(Message.role == filters.role)
        if filters.keyword:
            statement = statement.where(Message.content.ilike(f"%{filters.keyword}%"))
        return statement

    def _page(self, rows: list, filters: MemoryWorkspaceFilters) -> list:
        start = (filters.page - 1) * filters.limit
        return rows[start:start + filters.limit]

    def _sort_rows(self, rows: list, field: str, order: str) -> list:
        return sorted(rows, key=lambda row: str(getattr(row, field) or ""), reverse=order == "desc")

    def atoms(self, filters: MemoryWorkspaceFilters, sort_by: str | None = None, sort_order: str = "desc") -> list[MemoryWorkspaceAtomRead]:
        field = {"semantic_type": MemoryAtomRecord.type, "created_at": MemoryAtomRecord.created_at}.get(sort_by or "created_at", MemoryAtomRecord.created_at)
        ordering = field.asc() if sort_order == "asc" else field.desc()
        records = self.session.scalars(self._atom_statement(filters).order_by(ordering).offset((filters.page - 1) * filters.limit).limit(filters.limit)).all()
        return [MemoryWorkspaceAtomRead(id=record.id, semantic_type=record.type, scope=record.scope, subject_id=record.subject_id, session_id=record.session_id, source=record.source_runtime_mode, confirmed=record.confirmed, preview=preview(record.content), created_at=record.created_at) for record in records]

    def atom_ids(self, filters: MemoryWorkspaceFilters) -> list[UUID]:
        return list(self.session.scalars(self._atom_statement(filters).with_only_columns(MemoryAtomRecord.id)).all())

    def atom_count(self, filters: MemoryWorkspaceFilters) -> int:
        return int(self.session.scalar(select(func.count()).select_from(self._atom_statement(filters).subquery())) or 0)

    def relationships(self, atom_ids: list[UUID], filters: MemoryWorkspaceFilters | None = None, sort_by: str | None = None, sort_order: str = "asc") -> list[MemoryWorkspaceRelationshipRead]:
        if not atom_ids:
            return []
        rows = [MemoryWorkspaceRelationshipRead(source_id=link.source_id, target_id=link.target_id, relation=link.relation) for link in self.session.scalars(select(MemoryLink).where(MemoryLink.source_id.in_(atom_ids), MemoryLink.target_id.in_(atom_ids))).all()]
        rows = self._sort_rows(rows, sort_by or "relation", sort_order)
        return self._page(rows, filters) if filters else rows

    def turns(self, filters: MemoryWorkspaceFilters, sort_by: str | None = None, sort_order: str = "desc") -> list[MemoryWorkspaceTurnRead]:
        if sort_by == "role":
            order_columns = (Message.role.asc() if sort_order == "asc" else Message.role.desc(), *message_order_asc())
        else:
            order_columns = message_order_asc() if sort_order == "asc" else message_order_desc()
        records = self.session.scalars(self._turn_statement(filters).order_by(*order_columns).offset((filters.page - 1) * filters.limit).limit(filters.limit)).all()
        return [MemoryWorkspaceTurnRead(id=record.id, session_id=record.session_id, role=record.role, preview=preview(record.content), created_at=record.created_at) for record in records]

    def turn_count(self, filters: MemoryWorkspaceFilters) -> int:
        return int(self.session.scalar(select(func.count()).select_from(self._turn_statement(filters).subquery())) or 0)

    def training_examples(self, filters: MemoryWorkspaceFilters, sort_by: str | None = None, sort_order: str = "desc") -> list[MemoryWorkspaceTrainingRead]:
        examples = self.session.scalars(select(BehaviorExample)).all()
        candidates = self.session.scalars(select(TrainingCandidate)).all()
        rows = [MemoryWorkspaceTrainingRead(id=example.id, kind="behavior_example", status="available", preview=preview(f"{example.input_text} {example.output_text}"), created_at=example.created_at) for example in examples]
        rows.extend(MemoryWorkspaceTrainingRead(id=candidate.id, kind="training_candidate", status="approved" if candidate.approved else "pending", preview=preview(candidate.reason), created_at=candidate.created_at) for candidate in candidates)
        return self._page(self._sort_rows(rows, sort_by or "created_at", sort_order), filters)

    def training_count(self) -> int:
        return int(self.session.scalar(select(func.count()).select_from(BehaviorExample)) or 0) + int(self.session.scalar(select(func.count()).select_from(TrainingCandidate)) or 0)

    def timeline(self, atoms: list[MemoryWorkspaceAtomRead]) -> list[MemoryWorkspaceTimelineRead]:
        return [MemoryWorkspaceTimelineRead(id=atom.id, event_type="memory_atom", scope=atom.scope, preview=atom.preview, occurred_at=atom.created_at) for atom in atoms]