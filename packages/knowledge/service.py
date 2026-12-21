import hashlib
import math
import re
from uuid import UUID

from sqlalchemy.orm import Session

from packages.knowledge.embedding import EmbeddingProvider
from packages.knowledge.repository import KnowledgeRepository
from packages.persistence.config import DEFAULT_EMBEDDING_DIMENSION
from packages.persistence.models import KnowledgeChunk as KnowledgeChunkRecord
from packages.persistence.models import KnowledgeDocument
from packages.schemas.chat import KnowledgeChunk
from packages.schemas.knowledge import KnowledgeDocumentCreate, KnowledgeDocumentRead
from packages.providers.base import ProviderResponseError


class KnowledgeNotFoundError(Exception):
    pass


class KnowledgeService:
    MAX_SEARCH_LIMIT = 20
    GTE_INSTRUCT_MODEL = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
    GTE_QUERY_PREFIX = (
        "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: "
    )

    def __init__(
        self,
        session: Session,
        embedding_provider: EmbeddingProvider,
        collection_id: UUID | None = None,
    ) -> None:
        self.session = session
        self.embedding_provider = embedding_provider
        self.collection_id = collection_id
        self.repository = KnowledgeRepository(session, collection_id)

    def ingest(self, request: KnowledgeDocumentCreate, force_reindex: bool = False) -> KnowledgeDocumentRead:
        content = self._normalize(request.content)
        sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        current = self.repository.active_by_source(request.source_uri)
        if current is not None and current.sha256 == sha256 and not force_reindex:
            return self._to_document_dto(current)
        version = self.repository.next_version_for_source(request.source_uri)
        self.repository.deactivate_source(request.source_uri)
        document = self.repository.add_document(
            KnowledgeDocument(
                collection_id=self.collection_id,
                is_active=self.collection_id is None,
                collection_active=self.collection_id is not None,
                source_uri=request.source_uri,
                sha256=sha256,
                version=version,
                content=content,
            )
        )
        chunks = self._split(content)
        embeddings = self.embedding_provider.embed(chunks)
        self._validate_vectors(embeddings, len(chunks))
        for ordinal, (chunk_content, embedding) in enumerate(zip(chunks, embeddings, strict=True)):
            self.repository.add_chunk(
                KnowledgeChunkRecord(document_id=document.id, ordinal=ordinal, content=chunk_content),
                embedding,
                self.embedding_provider.model_id,
            )
        self.session.flush()
        return self._to_document_dto(document)

    async def aingest(self, request: KnowledgeDocumentCreate, force_reindex: bool = False) -> KnowledgeDocumentRead:
        content = self._normalize(request.content)
        sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        current = self.repository.active_by_source(request.source_uri)
        if current is not None and current.sha256 == sha256 and not force_reindex:
            return self._to_document_dto(current)
        version = self.repository.next_version_for_source(request.source_uri)
        self.repository.deactivate_source(request.source_uri)
        document = self.repository.add_document(
            KnowledgeDocument(
                collection_id=self.collection_id,
                is_active=self.collection_id is None,
                collection_active=self.collection_id is not None,
                source_uri=request.source_uri,
                sha256=sha256,
                version=version,
                content=content,
            )
        )
        chunks = self._split(content)
        embeddings = await self.embedding_provider.aembed(chunks)
        self._validate_vectors(embeddings, len(chunks))
        for ordinal, (chunk_content, embedding) in enumerate(zip(chunks, embeddings, strict=True)):
            self.repository.add_chunk(
                KnowledgeChunkRecord(document_id=document.id, ordinal=ordinal, content=chunk_content),
                embedding,
                self.embedding_provider.model_id,
            )
        self.session.flush()
        return self._to_document_dto(document)

    def reindex(self, document_id: UUID) -> KnowledgeDocumentRead:
        document = self.repository.get_active(document_id)
        if document is None:
            raise KnowledgeNotFoundError(str(document_id))
        return self.ingest(
            KnowledgeDocumentCreate(source_uri=document.source_uri, content=document.content),
            force_reindex=True,
        )

    async def areindex(self, document_id: UUID) -> KnowledgeDocumentRead:
        document = self.repository.get_active(document_id)
        if document is None:
            raise KnowledgeNotFoundError(str(document_id))
        return await self.aingest(
            KnowledgeDocumentCreate(source_uri=document.source_uri, content=document.content),
            force_reindex=True,
        )

    def search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        vectors = self.embedding_provider.embed([self._query_input(query)])
        self._validate_vectors(vectors, 1)
        query_vector = vectors[0]
        return self._search(query_vector, limit)

    async def asearch(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        vectors = await self.embedding_provider.aembed([self._query_input(query)])
        self._validate_vectors(vectors, 1)
        query_vector = vectors[0]
        return self._search(query_vector, limit)

    @staticmethod
    def _validate_vectors(vectors: list[list[float]], expected_count: int) -> None:
        if len(vectors) != expected_count or any(
            not isinstance(vector, list)
            or len(vector) != DEFAULT_EMBEDDING_DIMENSION
            or any(not isinstance(value, (int, float)) or not math.isfinite(value) for value in vector)
            for vector in vectors
        ):
            raise ProviderResponseError("Embedding provider returned invalid vectors")

    def _query_input(self, query: str) -> str:
        if self.embedding_provider.model_id == self.GTE_INSTRUCT_MODEL:
            return self.GTE_QUERY_PREFIX + query
        return query

    def _search(self, query_vector: list[float], limit: int) -> list[KnowledgeChunk]:
        if self.repository.supports_vector_search:
            return [
                KnowledgeChunk(id=chunk.id, document_id=chunk.document_id, content=chunk.content, score=score)
                for chunk, score in self.repository.search(query_vector, self.embedding_provider.model_id, limit)
            ]
        return self._score(query_vector, limit)

    def _score(self, query_vector: list[float], limit: int) -> list[KnowledgeChunk]:
        scored: list[KnowledgeChunk] = []
        for chunk, embedding in self.repository.active_chunk_embeddings():
            if embedding.embedding_model != self.embedding_provider.model_id:
                continue
            score = self._cosine(query_vector, embedding.embedding)
            scored.append(
                KnowledgeChunk(id=chunk.id, document_id=chunk.document_id, content=chunk.content, score=score)
            )
        return sorted(scored, key=lambda item: item.score or 0, reverse=True)[:limit]

    @classmethod
    def _validate_limit(cls, limit: int) -> None:
        if not 0 < limit <= cls.MAX_SEARCH_LIMIT:
            raise ValueError(f"limit must be between 1 and {cls.MAX_SEARCH_LIMIT}")

    def delete(self, document_id: UUID) -> None:
        document = self.repository.get_active(document_id)
        if document is None:
            raise KnowledgeNotFoundError(str(document_id))
        if self.collection_id is None:
            document.is_active = False
        else:
            document.collection_active = False
        self.session.flush()

    @staticmethod
    def _normalize(content: str) -> str:
        return re.sub(r"\n{3,}", "\n\n", content.replace("\r\n", "\n").strip())

    @staticmethod
    def _split(content: str, max_length: int = 1600) -> list[str]:
        sections: list[str] = []
        current: list[str] = []
        for line in content.splitlines():
            if line.startswith("#") and current:
                sections.append("\n".join(current).strip())
                current = []
            current.append(line)
        if current:
            sections.append("\n".join(current).strip())
        return [section[index : index + max_length] for section in sections for index in range(0, len(section), max_length)]

    @staticmethod
    def _cosine(left: list[float], right: list[float]) -> float:
        numerator = sum(a * b for a, b in zip(left, right, strict=True))
        left_magnitude = math.sqrt(sum(value * value for value in left))
        right_magnitude = math.sqrt(sum(value * value for value in right))
        return numerator / (left_magnitude * right_magnitude or 1.0)

    @staticmethod
    def _to_document_dto(document: KnowledgeDocument) -> KnowledgeDocumentRead:
        return KnowledgeDocumentRead(
            id=document.id,
            source_uri=document.source_uri,
            sha256=document.sha256,
            version=document.version,
            is_active=document.is_active if document.collection_id is None else document.collection_active,
        )