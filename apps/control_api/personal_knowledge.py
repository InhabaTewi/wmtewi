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
from packages.knowledge.documents import DocumentParseError, MAX_DOCUMENT_CHARACTERS, MAX_FILE_BYTES, parse_document
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.persistence.models import KnowledgeCollection
from packages.providers.base import ProviderError
from packages.schemas.chat import KnowledgeChunk
from packages.schemas.knowledge import KnowledgeDocumentCreate, KnowledgeDocumentRead

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/user/knowledge/collections", tags=["personal-knowledge"])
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


@router.get("")
def list_collections(owner: Owner, session: Database) -> list[CollectionRead]:
    return [
        CollectionRead.model_validate(row) for row in session.scalars(select(KnowledgeCollection).where(
            KnowledgeCollection.owner_user_id == owner.id,
        ).order_by(KnowledgeCollection.name))
    ]


@router.post("", status_code=201)
def create_collection(body: CollectionCreate, owner: Owner, session: Database) -> CollectionRead:
    record = KnowledgeCollection(owner_principal_id=owner.id, owner_user_id=owner.id, name=body.name)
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


@router.post("/{collection_id}/documents", status_code=201)
async def ingest_document(
    body: DocumentCreate, collection: Collection, session: Database, knowledge: PrivateEmbedding,
) -> KnowledgeDocumentRead:
    store = KnowledgeService(session, knowledge.embedding_provider, collection)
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


@router.post("/{collection_id}/files", status_code=201)
async def import_file(
    request: Request, collection: Collection, session: Database, knowledge: PrivateEmbedding,
    filename: Annotated[str, Query(min_length=1, max_length=256)],
) -> KnowledgeDocumentRead:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FILE_BYTES:
            raise HTTPException(413, "Document exceeds the 2 MiB upload limit")
        data.extend(chunk)
    try:
        content = await run_in_threadpool(parse_document, filename.strip(), bytes(data))
    except DocumentParseError as exc:
        raise HTTPException(422, str(exc)) from exc
    return await ingest_document(DocumentCreate(source_uri=filename, content=content), collection, session, knowledge)


@router.post("/{collection_id}/documents/{document_id}/reindex")
async def reindex_document(
    document_id: UUID, collection: Collection, session: Database, knowledge: PrivateEmbedding,
) -> KnowledgeDocumentRead:
    try:
        document = await KnowledgeService(session, knowledge.embedding_provider, collection).areindex(document_id)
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
    return document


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
