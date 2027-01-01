from uuid import UUID

import math

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from packages.persistence.models import KnowledgeChunk, KnowledgeCollection, KnowledgeDocument, KnowledgeEmbedding


class KnowledgeRepository:
    def __init__(
        self, session: Session, collection_id: UUID | None = None, *, reader_user_id: UUID | None = None,
        selected_document_id: UUID | None = None,
    ) -> None:
        self.session = session
        self.collection_id = collection_id
        self.reader_user_id = reader_user_id
        self.selected_document_id = selected_document_id

    def _scope_condition(self):
        if self.collection_id is None:
            return KnowledgeDocument.collection_id.is_(None)
        return KnowledgeDocument.collection_id == self.collection_id

    def _active_condition(self):
        if self.collection_id is None:
            return KnowledgeDocument.is_active.is_(True)
        return KnowledgeDocument.collection_active.is_(True)

    def _visible(self):
        if self.reader_user_id is None:
            return and_(self._active_condition(), self._scope_condition())
        owned = select(KnowledgeCollection.id).where(KnowledgeCollection.owner_user_id == self.reader_user_id)
        owned_visible = and_(KnowledgeDocument.collection_id.in_(owned), KnowledgeDocument.collection_active.is_(True))
        if self.selected_document_id is not None:
            return and_(owned_visible, KnowledgeDocument.id == self.selected_document_id)
        return or_(
            and_(KnowledgeDocument.collection_id.is_(None), KnowledgeDocument.is_active.is_(True)),
            owned_visible,
        )

    def active_by_source(self, source_uri: str, *, for_update: bool = False) -> KnowledgeDocument | None:
        statement = select(KnowledgeDocument).where(
            KnowledgeDocument.source_uri == source_uri,
            self._active_condition(),
            self._scope_condition(),
        )
        return self.session.scalar(statement.with_for_update() if for_update else statement)

    def next_version_for_source(self, source_uri: str) -> int:
        current_max = self.session.scalar(
            select(func.max(KnowledgeDocument.version)).where(
                KnowledgeDocument.source_uri == source_uri,
                self._scope_condition(),
            )
        )
        return (current_max or 0) + 1

    def get_active(self, document_id: UUID) -> KnowledgeDocument | None:
        return self.session.scalar(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id == document_id,
                self._active_condition(),
                self._scope_condition(),
            )
        )

    def has_active_documents(self) -> bool:
        return self.session.scalar(select(KnowledgeDocument.id).where(
            self._visible()).limit(1)) is not None

    def list_active(self, source_uri: str | None = None) -> list[KnowledgeDocument]:
        statement = select(KnowledgeDocument).where(
            self._visible(),
        )
        if source_uri is not None:
            statement = statement.where(KnowledgeDocument.source_uri == source_uri)
        return list(self.session.scalars(statement.order_by(KnowledgeDocument.source_uri)))

    def deactivate_source(self, source_uri: str) -> None:
        active_value = {"is_active": False} if self.collection_id is None else {"collection_active": False}
        self.session.execute(
            update(KnowledgeDocument)
            .where(
                KnowledgeDocument.source_uri == source_uri,
                self._scope_condition(),
            )
            .values(**active_value)
        )

    def add_document(self, document: KnowledgeDocument) -> KnowledgeDocument:
        self.session.add(document)
        self.session.flush()
        return document

    def add_chunk(self, chunk: KnowledgeChunk, embedding: list[float], model_id: str) -> None:
        self.session.add(chunk)
        self.session.flush()
        self.session.add(
            KnowledgeEmbedding(chunk_id=chunk.id, embedding=embedding, embedding_model=model_id)
        )

    def active_chunk_embeddings(self) -> list[tuple[KnowledgeChunk, KnowledgeEmbedding]]:
        statement = (
            select(KnowledgeChunk, KnowledgeEmbedding)
            .join(KnowledgeEmbedding, KnowledgeEmbedding.chunk_id == KnowledgeChunk.id)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(self._visible())
        )
        return list(self.session.execute(statement).all())

    def keyword_candidates(self, terms: list[str], limit: int) -> list[KnowledgeChunk]:
        if not terms:
            return []
        conditions = [KnowledgeChunk.content.icontains(term, autoescape=True) for term in terms]
        return list(self.session.scalars(select(KnowledgeChunk).join(KnowledgeDocument).where(
            self._visible(), or_(*conditions),
        ).order_by(KnowledgeChunk.ordinal, KnowledgeChunk.id).limit(limit)))

    def sources(self, document_ids: set[UUID]) -> dict[UUID, KnowledgeDocument]:
        if not document_ids:
            return {}
        return {item.id: item for item in self.session.scalars(
            select(KnowledgeDocument).where(
                KnowledgeDocument.id.in_(document_ids), self._visible(),
            ),
        )}

    def visible_source(self, chunk_id: UUID) -> tuple[KnowledgeChunk, KnowledgeDocument] | None:
        row = self.session.execute(select(KnowledgeChunk, KnowledgeDocument).join(
            KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id,
        ).where(KnowledgeChunk.id == chunk_id, self._visible())).one_or_none()
        return (row[0], row[1]) if row is not None else None

    @property
    def supports_vector_search(self) -> bool:
        bind = self.session.get_bind()
        return bind.dialect.name == "postgresql"

    def search(self, query_embedding: list[float], model_id: str, limit: int) -> list[tuple[KnowledgeChunk, float]]:
        if len(query_embedding) != 1536 or not all(math.isfinite(value) for value in query_embedding):
            raise ValueError("query embedding must contain 1536 finite values")
        distance = KnowledgeEmbedding.embedding.cosine_distance(query_embedding).label("distance")
        statement = (
            select(KnowledgeChunk, distance)
            .join(KnowledgeEmbedding, KnowledgeEmbedding.chunk_id == KnowledgeChunk.id)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                self._visible(),
                KnowledgeEmbedding.embedding_model == model_id,
            )
            .order_by(distance, KnowledgeChunk.id)
            .limit(limit)
        )
        return [(chunk, 1.0 - float(distance)) for chunk, distance in self.session.execute(statement)]