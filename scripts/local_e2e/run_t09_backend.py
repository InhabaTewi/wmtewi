"""Run the local T09 API composition with deterministic, test-only dependencies."""

import argparse
import json

import httpx
import uvicorn
from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.persona.repository import PersonaRepository
from packages.auth import PASSWORD_ALGORITHM, hash_password
from packages.persistence.models import Base, CharacterCard, DialogueProviderConfig, DialogueProviderProfile, DialogueSharedConfig, MemoryAtomRecord, MemoryLink, SearchCrawlTask, SearchSource, User, UserPasswordCredential
from packages.providers.external_openai import ExternalOpenAIProvider
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse
from packages.schemas.persona import PersonaPackage


def _mock_external_request(request: httpx.Request) -> httpx.Response:
    if request.method == "GET":
        return httpx.Response(200, json={"data": [{"id": "t09-deterministic-model"}, {"id": "t09-debug-override-model"}]})
    json.loads(request.content)
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"speech": "T09 deterministic assistant reply."})}}]})


async def get_t09_router():
    yield ProviderRouter(external=ExternalOpenAIProvider(base_url="https://t09-local.invalid", api_key="local-test-only", model_id="t09-deterministic-model", transport=httpx.MockTransport(_mock_external_request)))


async def get_t09_knowledge_service(session: Session = Depends(dependencies.get_session)):
    yield KnowledgeService(session, HashEmbeddingProvider())


async def get_t09_llm_readiness() -> str:
    return "healthy"


async def get_t09_embedding_readiness() -> str:
    return "healthy"


def bootstrap() -> None:
    Base.metadata.create_all(dependencies.engine)
    with dependencies.SessionLocal() as session:
        for username, is_admin in (("t09-password-admin", True), ("t09-password-user", False)):
            user = session.query(User).filter_by(username=username).first()
            if user is None:
                user = User(display_name=username, username=username, auth_type="password", is_active=True, is_admin=is_admin, role="admin" if is_admin else "viewer")
                session.add(user)
                session.flush()
            if session.query(UserPasswordCredential).filter_by(user_id=user.id).first() is None:
                session.add(UserPasswordCredential(
                    user_id=user.id,
                    password_hash=hash_password("t09-test-only-password"),
                    password_algorithm=PASSWORD_ALGORITHM,
                ))
        PersonaRepository(session).upsert_version(
            PersonaPackage(
                persona_id="inaba",
                version="t09-local-e2e",
                display_name="Inaba",
                system_prompt="Respond using the deterministic local test provider.",
            )
        )
        if not session.query(MemoryAtomRecord).first():
            first = MemoryAtomRecord(type="preference", scope="group", subject_id="t09-e2e-user", session_id="t09-e2e-memory", content="Local deterministic memory preview " + "x" * 180, importance=0.8, confidence=0.9, confirmed=True, source_runtime_mode="fixture")
            second = MemoryAtomRecord(type="stable_fact", scope="group", subject_id="t09-e2e-user", session_id="t09-e2e-memory", content="Local deterministic linked memory preview", importance=0.7, confidence=0.8, confirmed=True, source_runtime_mode="fixture")
            session.add_all([first, second])
            session.flush()
            session.add(MemoryLink(source_id=first.id, target_id=second.id, relation="supports"))
        if not session.query(CharacterCard).filter_by(card_id="t09-debug-card").first():
            session.add(CharacterCard(card_id="t09-debug-card", name="Local Debug Card", description="Local deterministic E2E card", status="published"))
        profile = session.query(DialogueProviderProfile).filter_by(profile_id="t09-e2e-debug").first()
        if profile is None:
            profile = DialogueProviderProfile(profile_id="t09-e2e-debug", name="Local E2E Debug", is_active=True, status="active")
            session.add(profile)
            session.flush()
        if not session.query(DialogueSharedConfig).first():
            session.add(DialogueSharedConfig(active_profile_id=profile.id, default_provider="external-openai", default_model="t09-deterministic-model"))
        if not session.query(DialogueProviderConfig).filter_by(profile_id=profile.id, provider_id="external-openai").first():
            session.add(DialogueProviderConfig(profile_id=profile.id, provider_id="external-openai", default_model="t09-deterministic-model", model_catalog=["t09-deterministic-model", "t09-debug-override-model"]))
        source = session.query(SearchSource).filter_by(name="local-search-source").first()
        if source is None:
            source = SearchSource(name="local-search-source", source_type="local", url_masked="https://local-search.invalid/fixture", enabled=True, schedule_config={"interval": "daily"})
            session.add(source)
            session.flush()
        if not session.query(SearchCrawlTask).filter_by(source_id=source.id).first():
            session.add(SearchCrawlTask(source_id=source.id, mode="quick_search", status="pending", result_summary={"fixture": True}))
        session.commit()


app.dependency_overrides[get_provider_router] = get_t09_router
app.dependency_overrides[get_knowledge_service] = get_t09_knowledge_service
dependencies.check_database_readiness = lambda: True
dependencies.check_llm_readiness = get_t09_llm_readiness
dependencies.check_embedding_readiness = get_t09_embedding_readiness


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    arguments = parser.parse_args()
    bootstrap()
    uvicorn.run(app, host="127.0.0.1", port=arguments.port)