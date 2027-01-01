"""Principal-scoped synthetic knowledge collections for R12-C staging."""

import hashlib
import re
import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from packages.auth import hash_auth_token
from packages.chat.request_reservations import AuthenticatedPrincipal
from packages.knowledge.service import KnowledgeNotFoundError, KnowledgeService
from packages.knowledge.maintenance import GTEGateUnavailable, GTEMaintenanceError
from packages.persistence.models import (
    AuthSession,
    KnowledgeChunk,
    KnowledgeCollection,
    KnowledgeDocument,
    R12C13ServiceCredential,
    WorkerNode,
)
from packages.providers.base import ProviderError, ProviderResponseError
from packages.schemas.knowledge import KnowledgeDocumentCreate

SCOPE = "r12c16.knowledge.synthetic"
router = APIRouter(prefix="/api/knowledge/collections", tags=["staging-knowledge"])


def require_r12c16_knowledge_service(
    authorization: str | None = Header(default=None),
    session: Session = Depends(dependencies.get_session),
) -> AuthenticatedPrincipal:
    if dependencies.settings.app_env != "test":
        raise HTTPException(status_code=404, detail="Not found")
    scheme, separator, token = (authorization or "").partition(" ")
    if (
        scheme != "Bearer"
        or separator != " "
        or not re.fullmatch(r"r12c16_[A-Za-z0-9._~-]{32,128}", token)
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})

    service_token = dependencies.settings.service_token
    if service_token is not None and secrets.compare_digest(
        token.encode("ascii"), service_token.get_secret_value().encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})

    digest = hash_auth_token(token)
    credential = session.scalar(
        select(R12C13ServiceCredential).where(R12C13ServiceCredential.token_hash == digest)
    )
    if (
        credential is None
        or credential.revoked_at is not None
        or credential.scope != SCOPE
        or session.scalar(select(WorkerNode.id).where(WorkerNode.worker_token_hash == digest)) is not None
        or session.scalar(select(AuthSession.id).where(AuthSession.token_hash == digest)) is not None
    ):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    expires_at = credential.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return AuthenticatedPrincipal(kind="service", identifier=str(credential.principal_id))


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")


class CollectionRead(BaseModel):
    id: UUID
    name: str
    created_at: datetime


class CollectionDocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_uri: str = Field(min_length=1, max_length=512)
    content: str = Field(min_length=1, max_length=50000)


class CollectionDocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=50000)


class CollectionDocumentRead(BaseModel):
    id: UUID
    collection_id: UUID
    source_uri: str
    sha256: str
    version: int
    is_active: bool
    content: str
    chunk_ids: list[UUID]


class CollectionSearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    source_uri: str
    content: str
    score: float | None


class CollectionSearchResponse(BaseModel):
    chunks: list[CollectionSearchHit]


class CollectionSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=4096)
    limit: int = Field(default=5, ge=1, le=20)


def _owned_collection(
    session: Session,
    collection_id: UUID,
    principal: AuthenticatedPrincipal,
) -> KnowledgeCollection:
    collection = session.scalar(
        select(KnowledgeCollection).where(
            KnowledgeCollection.id == collection_id,
            KnowledgeCollection.owner_principal_id == UUID(principal.identifier),
            KnowledgeCollection.owner_user_id.is_(None),
        )
    )
    if collection is None:
        raise HTTPException(status_code=404, detail="Knowledge collection not found")
    return collection


def _collection_service(
    session: Session,
    knowledge: KnowledgeService,
    collection_id: UUID,
) -> KnowledgeService:
    return KnowledgeService(session, knowledge.embedding_provider, collection_id=collection_id)


def _document_read(session: Session, document: KnowledgeDocument) -> CollectionDocumentRead:
    chunk_ids = list(
        session.scalars(
            select(KnowledgeChunk.id)
            .where(KnowledgeChunk.document_id == document.id)
            .order_by(KnowledgeChunk.ordinal)
        )
    )
    if document.collection_id is None:
        raise RuntimeError("Scoped document has no collection")
    return CollectionDocumentRead(
        id=document.id,
        collection_id=document.collection_id,
        source_uri=document.source_uri,
        sha256=document.sha256,
        version=document.version,
        is_active=document.collection_active,
        content=document.content,
        chunk_ids=chunk_ids,
    )


def _provider_http_error(session: Session, error: ProviderError) -> HTTPException:
    session.rollback()
    if isinstance(error, GTEMaintenanceError):
        return HTTPException(status_code=503, detail="GTE_MAINTENANCE")
    if isinstance(error, GTEGateUnavailable):
        return HTTPException(status_code=503, detail="GTE_GATE_UNAVAILABLE")
    if isinstance(error, ProviderResponseError):
        return HTTPException(status_code=502, detail="Embedding provider response is invalid")
    return HTTPException(status_code=503, detail="Embedding provider is unavailable")


@router.post("", response_model=CollectionRead, status_code=201)
def create_collection(
    payload: CollectionCreate,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
) -> CollectionRead:
    collection = KnowledgeCollection(owner_principal_id=UUID(principal.identifier), name=payload.name)
    session.add(collection)
    try:
        session.commit()
        session.refresh(collection)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Collection name already exists") from exc
    return CollectionRead(id=collection.id, name=collection.name, created_at=collection.created_at)


@router.get("", response_model=list[CollectionRead])
def list_collections(
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
) -> list[CollectionRead]:
    collections = session.scalars(
        select(KnowledgeCollection)
        .where(KnowledgeCollection.owner_principal_id == UUID(principal.identifier))
        .order_by(KnowledgeCollection.created_at, KnowledgeCollection.id)
    )
    return [CollectionRead(id=item.id, name=item.name, created_at=item.created_at) for item in collections]


@router.get("/{collection_id}/documents", response_model=list[CollectionDocumentRead])
def list_documents(
    collection_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> list[CollectionDocumentRead]:
    _owned_collection(session, collection_id, principal)
    scoped = _collection_service(session, knowledge, collection_id)
    return [_document_read(session, item) for item in scoped.repository.list_active()]


@router.post("/{collection_id}/documents", response_model=CollectionDocumentRead, status_code=201)
async def create_document(
    collection_id: UUID,
    payload: CollectionDocumentCreate,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> CollectionDocumentRead:
    _owned_collection(session, collection_id, principal)
    scoped = _collection_service(session, knowledge, collection_id)
    normalized = KnowledgeService._normalize(payload.content)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    current = scoped.repository.active_by_source(payload.source_uri)
    unchanged = current is not None and current.sha256 == digest
    try:
        document = await scoped.aingest(
            KnowledgeDocumentCreate(source_uri=payload.source_uri, content=payload.content)
        )
        session.commit()
    except ProviderError as exc:
        raise _provider_http_error(session, exc) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="A document with this source is being updated") from exc
    response.status_code = 200 if unchanged else 201
    record = session.get(KnowledgeDocument, document.id)
    if record is None:
        raise HTTPException(status_code=500, detail="Created document could not be loaded")
    return _document_read(session, record)


@router.get("/{collection_id}/documents/{document_id}", response_model=CollectionDocumentRead)
def get_document(
    collection_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> CollectionDocumentRead:
    _owned_collection(session, collection_id, principal)
    document = _collection_service(session, knowledge, collection_id).repository.get_active(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    return _document_read(session, document)


@router.put("/{collection_id}/documents/{document_id}", response_model=CollectionDocumentRead)
async def update_document(
    collection_id: UUID,
    document_id: UUID,
    payload: CollectionDocumentUpdate,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> CollectionDocumentRead:
    _owned_collection(session, collection_id, principal)
    scoped = _collection_service(session, knowledge, collection_id)
    current = scoped.repository.get_active(document_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Knowledge document not found")
    try:
        result = await scoped.aingest(
            KnowledgeDocumentCreate(source_uri=current.source_uri, content=payload.content),
            force_reindex=True,
        )
        session.commit()
    except ProviderError as exc:
        raise _provider_http_error(session, exc) from exc
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="A document with this source is being updated") from exc
    record = session.get(KnowledgeDocument, result.id)
    if record is None:
        raise HTTPException(status_code=500, detail="Updated document could not be loaded")
    return _document_read(session, record)


@router.delete("/{collection_id}/documents/{document_id}", status_code=204)
def delete_document(
    collection_id: UUID,
    document_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> Response:
    _owned_collection(session, collection_id, principal)
    scoped = _collection_service(session, knowledge, collection_id)
    try:
        scoped.delete(document_id)
    except KnowledgeNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge document not found") from None
    session.commit()
    return Response(status_code=204)


@router.post("/{collection_id}/search", response_model=CollectionSearchResponse)
async def search_collection(
    collection_id: UUID,
    payload: CollectionSearchRequest,
    principal: AuthenticatedPrincipal = Depends(require_r12c16_knowledge_service),
    session: Session = Depends(dependencies.get_session),
    knowledge: KnowledgeService = Depends(dependencies.get_knowledge_service),
) -> CollectionSearchResponse:
    _owned_collection(session, collection_id, principal)
    scoped = _collection_service(session, knowledge, collection_id)
    try:
        chunks = await scoped.asearch(payload.query, payload.limit)
    except ProviderError as exc:
        raise _provider_http_error(session, exc) from exc
    source_uris = dict(
        session.execute(
            select(KnowledgeDocument.id, KnowledgeDocument.source_uri).where(
                KnowledgeDocument.collection_id == collection_id,
                KnowledgeDocument.collection_active.is_(True),
                KnowledgeDocument.id.in_({chunk.document_id for chunk in chunks}),
            )
        ).all()
    ) if chunks else {}
    if len(source_uris) != len({chunk.document_id for chunk in chunks}):
        raise HTTPException(status_code=500, detail="Scoped search returned an unowned document")
    return CollectionSearchResponse(
        chunks=[
            CollectionSearchHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                source_uri=source_uris[chunk.document_id],
                content=chunk.content,
                score=chunk.score,
            )
            for chunk in chunks
        ]
    )
