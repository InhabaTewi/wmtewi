import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.control_api import dependencies
from apps.control_api.main import app
from packages.auth import hash_auth_token
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persistence.models import (
    Base,
    KnowledgeCollection,
    KnowledgeDocument,
    R12C13ServiceCredential,
    WorkerNode,
)
from packages.schemas.knowledge import KnowledgeDocumentCreate

SCOPE = "r12c16.knowledge.synthetic"


def make_r12c16_token() -> str:
    return "r12c16_" + secrets.token_urlsafe(36)


class InvalidDimensionEmbeddingProvider(HashEmbeddingProvider):
    async def aembed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0, 1.0] for _ in texts]


class RecordingGTEEmbeddingProvider(HashEmbeddingProvider):
    model_id = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"

    def __init__(self) -> None:
        super().__init__()
        self.inputs: list[str] = []

    async def aembed(self, texts: list[str]) -> list[list[float]]:
        self.inputs.extend(texts)
        return [[1.0] + [0.0] * 1535 for _ in texts]


@pytest.fixture
def api(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    provider = HashEmbeddingProvider()
    previous_overrides = app.dependency_overrides.copy()

    def override_session():
        with factory() as session:
            yield session

    def override_knowledge(session: Session = Depends(dependencies.get_session)):
        yield KnowledgeService(session, provider)

    monkeypatch.setattr(dependencies.settings, "app_env", "test")
    monkeypatch.setattr(dependencies.settings, "service_token", None)
    monkeypatch.setattr(dependencies.settings, "worker_service_token_file", None)
    app.dependency_overrides[dependencies.get_session] = override_session
    app.dependency_overrides[dependencies.get_knowledge_service] = override_knowledge
    try:
        with TestClient(app) as client:
            yield client, factory, provider
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
        engine.dispose()


def _issue(factory: sessionmaker, token: str, principal_id: UUID | None = None, **overrides) -> UUID:
    principal_id = principal_id or uuid4()
    credential = R12C13ServiceCredential(
        principal_id=principal_id,
        token_hash=hash_auth_token(token),
        scope=overrides.get("scope", SCOPE),
        expires_at=overrides.get("expires_at", datetime.now(UTC) + timedelta(minutes=10)),
        revoked_at=overrides.get("revoked_at"),
    )
    with factory() as session:
        session.add(credential)
        session.commit()
    return principal_id


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_knowledge_collections_are_principal_scoped_over_http(api) -> None:
    client, factory, _ = api
    owner_token = make_r12c16_token()
    other_token = make_r12c16_token()
    _issue(factory, owner_token)
    _issue(factory, other_token)
    with factory() as session:
        KnowledgeService(session, HashEmbeddingProvider()).ingest(
            KnowledgeDocumentCreate(
                source_uri="legacy://global/engineering",
                content="# Legacy\nA global engineering knowledge note.",
            )
        )
        session.commit()

    created = client.post(
        "/api/knowledge/collections",
        headers=_headers(owner_token),
        json={"name": "synthetic-test"},
    )
    assert created.status_code == 201
    collection_id = created.json()["id"]

    payload = {
        "source_uri": "synthetic://c16/topic-a",
        "content": "# Topic A\nA synthetic passage about astronomy and lunar observation.",
    }
    first = client.post(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(owner_token),
        json=payload,
    )
    assert first.status_code == 201
    first_document = first.json()
    assert first_document["chunk_ids"]

    duplicate = client.post(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(owner_token),
        json=payload,
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["id"] == first_document["id"]
    assert duplicate.json()["chunk_ids"] == first_document["chunk_ids"]
    assert first_document["is_active"] is True
    search = client.post(
        f"/api/knowledge/collections/{collection_id}/search",
        headers=_headers(owner_token),
        json={"query": "astronomy lunar observation"},
    )
    assert search.status_code == 200
    assert search.json()["chunks"][0]["document_id"] == first_document["id"]
    assert "astronomy" in search.json()["chunks"][0]["content"]

    assert client.get(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(owner_token),
    ).status_code == 200
    assert client.get(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(other_token),
    ).status_code == 404
    assert client.get("/api/knowledge/collections", headers=_headers(other_token)).json() == []
    assert client.get(
        f"/api/knowledge/collections/{collection_id}/documents/{first_document['id']}",
        headers=_headers(other_token),
    ).status_code == 404
    assert client.put(
        f"/api/knowledge/collections/{collection_id}/documents/{first_document['id']}",
        headers=_headers(other_token),
        json={"content": "unauthorized update"},
    ).status_code == 404
    assert client.delete(
        f"/api/knowledge/collections/{collection_id}/documents/{first_document['id']}",
        headers=_headers(other_token),
    ).status_code == 404
    assert client.post(
        f"/api/knowledge/collections/{collection_id}/search",
        headers=_headers(other_token),
        json={"query": "astronomy"},
    ).status_code == 404
    assert client.post(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(owner_token),
        json={**payload, "owner_id": str(uuid4())},
    ).status_code == 422

    with factory() as session:
        assert session.scalar(select(KnowledgeCollection).where(KnowledgeCollection.id == UUID(collection_id)))
        scoped_document = session.scalar(
            select(KnowledgeDocument).where(KnowledgeDocument.id == UUID(first_document["id"]))
        )
        assert scoped_document is not None
        assert scoped_document.is_active is False
        assert scoped_document.collection_active is True
        assert session.scalar(
            select(KnowledgeDocument.id).where(
                KnowledgeDocument.id == UUID(first_document["id"]),
                KnowledgeDocument.is_active.is_(True),
            )
        ) is None
        global_service = KnowledgeService(session, HashEmbeddingProvider())
        assert [item.source_uri for item in global_service.repository.list_active()] == [
            "legacy://global/engineering"
        ]
        assert all("astronomy" not in hit.content for hit in global_service.search("astronomy"))


def test_deleted_collection_source_can_be_recreated_with_next_version(api) -> None:
    client, factory, _ = api
    token = make_r12c16_token()
    _issue(factory, token)
    collection = client.post(
        "/api/knowledge/collections",
        headers=_headers(token),
        json={"name": "delete-recreate"},
    )
    assert collection.status_code == 201
    collection_id = collection.json()["id"]
    source_uri = "synthetic://c16/delete-recreate"

    first = client.post(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(token),
        json={"source_uri": source_uri, "content": "# First\nOriginal synthetic content."},
    )
    assert first.status_code == 201
    assert first.json()["version"] == 1
    assert client.delete(
        f"/api/knowledge/collections/{collection_id}/documents/{first.json()['id']}",
        headers=_headers(token),
    ).status_code == 204

    recreated = client.post(
        f"/api/knowledge/collections/{collection_id}/documents",
        headers=_headers(token),
        json={"source_uri": source_uri, "content": "# Second\nReplacement synthetic content."},
    )
    assert recreated.status_code == 201
    assert recreated.json()["version"] == 2
    assert recreated.json()["id"] != first.json()["id"]


def test_knowledge_collection_requires_live_scoped_credential(api) -> None:
    client, factory, _ = api
    assert client.get("/api/knowledge/collections").status_code == 401

    expired = make_r12c16_token()
    _issue(factory, expired, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    assert client.get("/api/knowledge/collections", headers=_headers(expired)).status_code == 401

    revoked = make_r12c16_token()
    _issue(factory, revoked, revoked_at=datetime.now(UTC))
    assert client.get("/api/knowledge/collections", headers=_headers(revoked)).status_code == 401

    wrong_scope = make_r12c16_token()
    _issue(factory, wrong_scope, scope="r12c13.synthetic")
    assert client.get("/api/knowledge/collections", headers=_headers(wrong_scope)).status_code == 401

    worker_token = make_r12c16_token()
    _issue(factory, worker_token)
    with factory() as session:
        session.add(
            WorkerNode(
                worker_id="c16-test-worker",
                node_name="c16-test-worker",
                worker_token_hash=hash_auth_token(worker_token),
            )
        )
        session.commit()
    assert client.get("/api/knowledge/collections", headers=_headers(worker_token)).status_code == 401


def test_scoped_credentials_do_not_depend_on_missing_worker_token_file(api, tmp_path, monkeypatch) -> None:
    client, factory, _ = api
    monkeypatch.setattr(
        dependencies.settings,
        "worker_service_token_file",
        tmp_path / "missing-worker-token",
    )

    service_token = make_r12c16_token()
    _issue(factory, service_token)
    assert client.get("/api/knowledge/collections", headers=_headers(service_token)).status_code == 200

    worker_token = make_r12c16_token()
    _issue(factory, worker_token, scope="r12c13.synthetic")
    with factory() as session:
        session.add(
            WorkerNode(
                worker_id="c20-missing-token-file-worker",
                node_name="c20-missing-token-file-worker",
                worker_token_hash=hash_auth_token(worker_token),
            )
        )
        session.commit()
    assert client.get("/api/knowledge/collections", headers=_headers(worker_token)).status_code == 401
    assert client.get("/r12c13/identity", headers=_headers(worker_token)).status_code == 401


def test_invalid_embedding_dimensions_are_rejected_without_persisting_document(api) -> None:
    client, factory, provider = api
    token = make_r12c16_token()
    _issue(factory, token)
    collection = client.post(
        "/api/knowledge/collections",
        headers=_headers(token),
        json={"name": "bad-embedding"},
    )
    provider.aembed = InvalidDimensionEmbeddingProvider().aembed

    response = client.post(
        f"/api/knowledge/collections/{collection.json()['id']}/documents",
        headers=_headers(token),
        json={"source_uri": "synthetic://c16/bad-vector", "content": "A test document"},
    )
    assert response.status_code == 502
    with factory() as session:
        assert session.scalar(
            select(KnowledgeDocument).where(KnowledgeDocument.source_uri == "synthetic://c16/bad-vector")
        ) is None


def test_c16_service_token_does_not_authorize_global_knowledge_route(api) -> None:
    client, factory, _ = api
    token = make_r12c16_token()
    _issue(factory, token)
    assert client.get("/api/knowledge/search?q=synthetic", headers=_headers(token)).status_code == 401


def test_global_document_version_uniqueness_is_preserved(api) -> None:
    _, factory, _ = api
    with factory() as session:
        session.add_all(
            [
                KnowledgeDocument(
                    source_uri="legacy://global/unique-version",
                    sha256="a" * 64,
                    version=1,
                    content="First global version",
                ),
                KnowledgeDocument(
                    source_uri="legacy://global/unique-version",
                    sha256="b" * 64,
                    version=1,
                    content="Duplicate global version",
                ),
            ]
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()


def test_gte_instruction_prefix_is_applied_only_to_query_input(api) -> None:
    _, factory, _ = api
    provider = RecordingGTEEmbeddingProvider()
    prefix = KnowledgeService.GTE_QUERY_PREFIX
    with factory() as session:
        service = KnowledgeService(session, provider)
        asyncio.run(
            service.aingest(
                KnowledgeDocumentCreate(
                    source_uri="synthetic://c16/prefix-check",
                    content="# Prefix check\nA synthetic document passage.",
                )
            )
        )
        asyncio.run(service.asearch("synthetic query"))

    assert len(provider.inputs) == 2
    assert not provider.inputs[0].startswith(prefix)
    assert provider.inputs[1] == prefix + "synthetic query"


def test_alembic_config_preserves_percent_encoded_database_url() -> None:
    database_url = "postgresql+psycopg://user:p%2Fq@db.example:5432/isolated"
    config = Config()

    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

    assert config.get_main_option("sqlalchemy.url") == database_url
