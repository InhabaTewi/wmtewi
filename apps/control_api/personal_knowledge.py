import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from apps.control_api import dependencies
from apps.control_api.personal_memory import Database, Owner
from apps.control_api.personal_work import WorkRead
from packages.knowledge.documents import DocumentParseError, MAX_DOCUMENT_CHARACTERS, MAX_FILE_BYTES, parse_document
from packages.knowledge.repository import KnowledgeRepository
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.memory.work_queue import enqueue
from packages.persistence.models import KnowledgeCollection
from packages.providers.base import ProviderError
from packages.schemas.chat import KnowledgeChunk
from packages.schemas.knowledge import KnowledgeDocumentCreate, KnowledgeDocumentRead

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/user/knowledge/collections", tags=["personal-knowledge"])
source_router = APIRouter(prefix="/user/knowledge/sources", tags=["personal-knowledge"])
Knowledge = Annotated[KnowledgeService, Depends(dependencies.get_knowledge_service)]


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=128)


class CollectionRead(CollectionCreate):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_uri: str = Field(min_length=1, max_length=256)
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARACTERS)


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=384)


def _owned(collection_id: UUID, owner: Owner, session: Database) -> UUID:
    if session.scalar(select(KnowledgeCollection.id).where(
        KnowledgeCollection.id == collection_id, KnowledgeCollection.owner_user_id == owner.id,
    )) is None:
        raise HTTPException(404, "Knowledge collection not found")
    return collection_id


Collection = Annotated[UUID, Depends(_owned)]


def _require_private_embedding(knowledge: Knowledge) -> KnowledgeService:
    if not dependencies.personal_gte_available(knowledge):
        raise HTTPException(503, "Private GTE indexing is not configured")
    return knowledge


PrivateEmbedding = Annotated[KnowledgeService, Depends(_require_private_embedding)]


@source_router.get("/{chunk_id}")
def source_excerpt(chunk_id: UUID, owner: Owner, session: Database) -> KnowledgeChunk:
    source = KnowledgeRepository(session, reader_user_id=owner.id).visible_source(chunk_id)
    if source is None:
        raise HTTPException(404, "Knowledge source not found")
    chunk, document = source
    return KnowledgeChunk(
        id=chunk.id, document_id=document.id, source_uri=document.source_uri,
        document_version=document.version, ordinal=chunk.ordinal, content=chunk.content,
    )


def _queue_document(
    session: Database, owner: Owner, store: KnowledgeService, collection: UUID, source: str, *,
    content: str | None = None, document_id: UUID | None = None,
) -> WorkRead:
    if not dependencies.settings.personal_background_work_enabled:
        raise HTTPException(409, "Background document indexing is not enabled")
    current_id, next_version = store.document_baseline(source)
    if document_id is not None and current_id != str(document_id):
        raise HTTPException(404, "Document not found")
    work = enqueue(
        session, owner.id, "index_document" if document_id is None else "reindex_document", collection,
        {"source": source, "content": content, "base_id": current_id, "next_version": next_version},
    )
    session.commit()
    return WorkRead.model_validate(work)


@router.get("")
def list_collections(owner: Owner, session: Database) -> list[CollectionRead]:
    return [
        CollectionRead.model_validate(row) for row in session.scalars(select(KnowledgeCollection).where(
            KnowledgeCollection.owner_user_id == owner.id,
        ).order_by(KnowledgeCollection.name))
    ]


@router.post("", status_code=201)
def create_collection(body: CollectionCreate, owner: Owner, session: Database) -> CollectionRead:
    record = KnowledgeCollection(owner_user_id=owner.id, name=body.name)
    session.add(record)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Knowledge collection conflicts with an existing entry") from exc
    return CollectionRead.model_validate(record)


@router.get("/{collection_id}/documents")
def list_documents(collection: Collection, session: Database, knowledge: Knowledge) -> list[KnowledgeDocumentRead]:
    store = KnowledgeService(session, knowledge.embedding_provider, collection)
    return store.list_documents()


@router.post("/{collection_id}/documents", status_code=201, responses={202: {"model": WorkRead}})
async def ingest_document(
    body: DocumentCreate, collection: Collection, session: Database, knowledge: PrivateEmbedding, owner: Owner,
    response: Response, background: bool = False,
) -> KnowledgeDocumentRead | WorkRead:
    store = KnowledgeService(session, knowledge.embedding_provider, collection)
    if background:
        work = _queue_document(session, owner, store, collection, body.source_uri, content=body.content)
        response.status_code = 202
        return work
    try:
        document = await store.aingest(KnowledgeDocumentCreate(**body.model_dump()))
        session.commit()
    except ProviderError as exc:
        session.rollback()
        logger.warning("Personal knowledge index failed: %s", type(exc).__name__)
        raise HTTPException(503, "Embedding unavailable") from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Document changed concurrently; retry") from exc
    return document


@router.post("/{collection_id}/files", status_code=201, responses={202: {"model": WorkRead}})
async def import_file(
    request: Request, collection: Collection, session: Database, knowledge: PrivateEmbedding, owner: Owner,
    response: Response, filename: Annotated[str, Query(min_length=1, max_length=256)], background: bool = False,
) -> KnowledgeDocumentRead | WorkRead:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FILE_BYTES:
            raise HTTPException(413, "Document exceeds the 2 MiB upload limit")
        data.extend(chunk)
    try:
        content = await run_in_threadpool(parse_document, filename.strip(), bytes(data))
    except DocumentParseError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await ingest_document(DocumentCreate(source_uri=filename, content=content), collection, session, knowledge,
                                 owner, response, background)


@router.post("/{collection_id}/documents/{document_id}/reindex", responses={202: {"model": WorkRead}})
async def reindex_document(
    document_id: UUID, collection: Collection, session: Database, knowledge: PrivateEmbedding, owner: Owner,
    response: Response, background: bool = False,
) -> KnowledgeDocumentRead | WorkRead:
    store = KnowledgeService(session, knowledge.embedding_provider, collection)
    if background:
        document = store.repository.get_active(document_id)
        if document is None:
            raise HTTPException(404, "Document not found")
        work = _queue_document(session, owner, store, collection, document.source_uri, document_id=document_id)
        response.status_code = 202
        return work
    try:
        indexed = await store.areindex(document_id)
        session.commit()
    except KnowledgeNotFoundError as exc:
        raise HTTPException(404, "Document not found") from exc
    except ProviderError as exc:
        session.rollback()
        logger.warning("Personal knowledge reindex failed: %s", type(exc).__name__)
        raise HTTPException(503, "Embedding unavailable") from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Document changed concurrently; retry") from exc
    return indexed


@router.delete("/{collection_id}/documents/{document_id}", status_code=204)
def delete_document(
    document_id: UUID, collection: Collection, session: Database, knowledge: Knowledge,
) -> Response:
    try:
        KnowledgeService(session, knowledge.embedding_provider, collection).delete(document_id)
        session.commit()
    except KnowledgeNotFoundError as exc:
        raise HTTPException(404, "Document not found") from exc
    return Response(status_code=204)


@router.post("/{collection_id}/search")
async def search(
    body: SearchRequest, collection: Collection, session: Database, knowledge: PrivateEmbedding,
) -> list[KnowledgeChunk]:
    try:
        return await KnowledgeService(session, knowledge.embedding_provider, collection).asearch(body.query)
    except ProviderError as exc:
        logger.warning("Personal knowledge search failed: %s", type(exc).__name__)
        raise HTTPException(503, "Embedding unavailable") from exc
