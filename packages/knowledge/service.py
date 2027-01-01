import hashlib
import math
import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from packages.embedding_contract import GTE_MODEL_ID
from packages.knowledge.embedding import (
    EmbeddingProvider, ExternalOpenAIEmbeddingProvider, cosine_similarity, validate_embeddings,
)
from packages.knowledge.repository import KnowledgeRepository
from packages.persistence.models import KnowledgeChunk as KnowledgeChunkRecord
from packages.persistence.models import KnowledgeCollection, KnowledgeDocument
from packages.schemas.chat import KnowledgeChunk
from packages.schemas.knowledge import KnowledgeDocumentCreate, KnowledgeDocumentRead


class KnowledgeNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class PreparedDocument:
    source_uri: str
    content: str
    sha256: str
    chunks: list[str]
    embeddings: list[list[float]]


class KnowledgeService:
    MAX_SEARCH_LIMIT = 20
    GTE_INSTRUCT_MODEL = GTE_MODEL_ID
    GTE_QUERY_PREFIX = (
        "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: "
    )
    MIN_SEMANTIC_SCORE = 0.42
    EMBEDDING_BATCH_SIZE = 8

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

    def for_user_chat(self, owner_id: UUID, selected_document_id: UUID | None = None) -> "KnowledgeService":
        scoped = KnowledgeService(self.session, self.embedding_provider)
        scoped.repository = KnowledgeRepository(
            self.session, reader_user_id=owner_id, selected_document_id=selected_document_id,
        )
        return scoped

    def ingest(
        self, request: KnowledgeDocumentCreate, force_reindex: bool = False, *,
        expected_document_id: UUID | None = None,
    ) -> KnowledgeDocumentRead:
        content = self._normalize(request.content)
        sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        current = self.repository.active_by_source(request.source_uri)
        if current is not None and current.sha256 == sha256 and not force_reindex:
            return self._to_document_dto(current)
        chunks = self._split(content)
        embeddings: list[list[float]] = []
        for start in range(0, len(chunks), self.EMBEDDING_BATCH_SIZE):
            batch = chunks[start:start + self.EMBEDDING_BATCH_SIZE]
            vectors = self.embedding_provider.embed(batch)
            validate_embeddings(vectors, len(batch))
            embeddings.extend(vectors)
        return self._store_document(
            request.source_uri, content, sha256, chunks, embeddings, force_reindex, expected_document_id,
        )

    async def aingest(
        self, request: KnowledgeDocumentCreate, force_reindex: bool = False, *,
        expected_document_id: UUID | None = None,
    ) -> KnowledgeDocumentRead:
        content = self._normalize(request.content)
        sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
        current = self.repository.active_by_source(request.source_uri)
        if current is not None and current.sha256 == sha256 and not force_reindex:
            return self._to_document_dto(current)
        prepared = await self.prepare_document(request, self.embedding_provider)
        return self.store_prepared(prepared, force_reindex=force_reindex, expected_document_id=expected_document_id)

    @classmethod
    async def prepare_document(cls, request: KnowledgeDocumentCreate, provider: EmbeddingProvider) -> PreparedDocument:
        content = cls._normalize(request.content)
        chunks = cls._split(content)
        embeddings: list[list[float]] = []
        for start in range(0, len(chunks), cls.EMBEDDING_BATCH_SIZE):
            batch = chunks[start:start + cls.EMBEDDING_BATCH_SIZE]
            vectors = await provider.aembed(batch)
            validate_embeddings(vectors, len(batch))
            embeddings.extend(vectors)
        return PreparedDocument(request.source_uri, content, hashlib.sha256(content.encode("utf-8")).hexdigest(),
                                chunks, embeddings)

    def document_baseline(self, source_uri: str) -> tuple[str | None, int]:
        current = self.repository.active_by_source(source_uri)
        return (str(current.id) if current else None, self.repository.next_version_for_source(source_uri))

    def store_prepared(
        self, prepared: PreparedDocument, *, force_reindex: bool, expected_document_id: UUID | None = None,
        baseline: tuple[str | None, int] | None = None,
    ) -> KnowledgeDocumentRead:
        return self._store_document(
            prepared.source_uri, prepared.content, prepared.sha256, prepared.chunks,
            prepared.embeddings, force_reindex, expected_document_id, baseline=baseline,
        )

    def _store_document(
        self, source_uri: str, content: str, sha256: str, chunks: list[str],
        embeddings: list[list[float]], force_reindex: bool, expected_document_id: UUID | None,
        *, baseline: tuple[str | None, int] | None = None,
    ) -> KnowledgeDocumentRead:
        self._lock_collection()
        current = self.repository.active_by_source(source_uri, for_update=True)
        if expected_document_id is not None and (current is None or current.id != expected_document_id):
            raise KnowledgeNotFoundError(str(expected_document_id))
        version = self.repository.next_version_for_source(source_uri)
        if baseline is not None and baseline != (str(current.id) if current else None, version):
            raise KnowledgeNotFoundError(source_uri)
        if current is not None and current.sha256 == sha256 and not force_reindex:
            return self._to_document_dto(current)
        self.repository.deactivate_source(source_uri)
        document = self.repository.add_document(
            KnowledgeDocument(
                collection_id=self.collection_id,
                is_active=self.collection_id is None,
                collection_active=self.collection_id is not None,
                source_uri=source_uri,
                sha256=sha256,
                version=version,
                content=content,
            )
        )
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
            expected_document_id=document_id,
        )

    async def areindex(self, document_id: UUID) -> KnowledgeDocumentRead:
        document = self.repository.get_active(document_id)
        if document is None:
            raise KnowledgeNotFoundError(str(document_id))
        return await self.aingest(
            KnowledgeDocumentCreate(source_uri=document.source_uri, content=document.content),
            force_reindex=True,
            expected_document_id=document_id,
        )

    def list_documents(self) -> list[KnowledgeDocumentRead]:
        return [self._to_document_dto(document) for document in self.repository.list_active()]

    def search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        vectors = self.embedding_provider.embed([self._query_input(query)])
        validate_embeddings(vectors, 1)
        query_vector = vectors[0]
        return self._search(query, query_vector, limit)

    async def asearch(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        return self.search_with_vector(query, await self.embed_query(query), limit)

    async def embed_query(self, query: str) -> list[float]:
        provider, text = self.embedding_provider, self._query_input(query)
        if isinstance(provider, ExternalOpenAIEmbeddingProvider):
            vectors = await provider.aembed_query(text)
        else:
            vectors = await provider.aembed([text])
        validate_embeddings(vectors, 1)
        return vectors[0]

    def search_with_vector(self, query: str, query_vector: list[float], limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        return self._search(query, query_vector, limit)

    def keyword_search(self, query: str, limit: int = 5) -> list[KnowledgeChunk]:
        self._validate_limit(limit)
        return self._search(query, None, limit)

    def _query_input(self, query: str) -> str:
        if self.embedding_provider.model_id == self.GTE_INSTRUCT_MODEL:
            return self.GTE_QUERY_PREFIX + query
        return query

    def _search(self, query: str, query_vector: list[float] | None, limit: int) -> list[KnowledgeChunk]:
        terms = self._terms(query)
        candidates = self.repository.keyword_candidates(terms, limit * 8)
        ranked: dict[UUID, tuple[KnowledgeChunkRecord, float]] = {
            chunk.id: (chunk, 0.0) for chunk in candidates
        }
        if query_vector is not None:
            if self.repository.supports_vector_search:
                semantic = self.repository.search(query_vector, self.embedding_provider.model_id, limit * 4)
            else:
                semantic = [
                    (chunk, cosine_similarity(query_vector, embedding.embedding))
                    for chunk, embedding in self.repository.active_chunk_embeddings()
                    if embedding.embedding_model == self.embedding_provider.model_id
                ]
            ranked.update((chunk.id, (chunk, score)) for chunk, score in semantic if math.isfinite(score))
        scored = []
        for chunk, semantic_score in ranked.values():
            text = chunk.content.casefold()
            matches = sum(term in text for term in terms)
            keyword = matches / len(terms) if terms else 0.0
            if semantic_score < self.MIN_SEMANTIC_SCORE and keyword < 0.3:
                continue
            scored.append((chunk, semantic_score + 0.55 * keyword))
        ordered = sorted(scored, key=lambda item: (-item[1], item[0].id))[:limit]
        sources = self.repository.sources({chunk.document_id for chunk, _ in ordered})
        return [
            KnowledgeChunk(
                id=chunk.id, document_id=chunk.document_id, content=chunk.content, score=score,
                source_uri=sources[chunk.document_id].source_uri, document_version=sources[chunk.document_id].version,
                ordinal=chunk.ordinal,
            )
            for chunk, score in ordered if chunk.document_id in sources
        ]

    @staticmethod
    def _terms(query: str) -> list[str]:
        words = re.findall(r"[a-z0-9]{2,}|[\u3400-\u9fff]+", query.casefold())
        terms = []
        for word in words:
            if word in {"the", "what", "which", "how", "please", "about", "where", "was", "does", "for", "and", "me", "is", "of", "in", "to"}:
                continue
            if "\u3400" <= word[0] <= "\u9fff":
                terms.extend(word[i:i + 2] for i in range(len(word) - 1))
            else:
                terms.append(word)
        return list(dict.fromkeys(terms))[:32]

    @classmethod
    def _validate_limit(cls, limit: int) -> None:
        if not 0 < limit <= cls.MAX_SEARCH_LIMIT:
            raise ValueError(f"limit must be between 1 and {cls.MAX_SEARCH_LIMIT}")

    def delete(self, document_id: UUID) -> None:
        self._lock_collection()
        document = self.repository.get_active(document_id)
        if document is None:
            raise KnowledgeNotFoundError(str(document_id))
        if self.collection_id is None:
            document.is_active = False
        else:
            document.collection_active = False
        self.session.flush()

    def _lock_collection(self) -> None:
        if self.collection_id is not None and self.session.scalar(select(KnowledgeCollection.id).where(
            KnowledgeCollection.id == self.collection_id,
        ).with_for_update()) is None:
            raise KnowledgeNotFoundError(str(self.collection_id))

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
    def _to_document_dto(document: KnowledgeDocument) -> KnowledgeDocumentRead:
        return KnowledgeDocumentRead(
            id=document.id,
            source_uri=document.source_uri,
            sha256=document.sha256,
            version=document.version,
            is_active=document.is_active if document.collection_id is None else document.collection_active,
        )