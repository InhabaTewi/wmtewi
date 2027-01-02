import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from apps.control_api import dependencies
from apps.control_api.main import app, get_knowledge_service, get_provider_router
from packages.chat.service import ChatService
from packages.context_builder.builder import ContextBuilder
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.memory.service import MemoryService
from packages.persistence.models import Message, SessionRecord, User
from packages.persona.repository import PersonaRepository
from packages.providers.router import ProviderRouter
from packages.schemas.chat import AgentResponse, ChatEvent, ChatRequest
from packages.schemas.knowledge import KnowledgeDocumentCreate
from packages.schemas.memory import MemoryCandidateCreate
from packages.schemas.persona import PersonaPackage


class CapturingProvider:
    name = "acceptance-api"
    model_id = "acceptance-model"

    def __init__(self) -> None:
        self.messages: list[dict[str, str]] = []

    async def health(self) -> bool:
        return True

    async def generate(self, messages, response_schema: type[BaseModel], trace_id: str) -> BaseModel:
        self.messages = messages
        return AgentResponse(speech="Context received.")


@pytest.mark.asyncio
async def test_private_chat_routes_when_embedding_exceeds_its_budget(session, monkeypatch):
    cancelled = asyncio.Event()

    class WaitForEmbedding(HashEmbeddingProvider):
        async def aembed(self, texts):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

    owner = User(display_name="Synthetic deadline owner", auth_type="local", is_active=True)
    session.add(owner)
    session.flush()
    session.add(SessionRecord(id="deadline", channel="web", user_id=str(owner.id), owner_user_id=owner.id))
    PersonaRepository(session).upsert_version(PersonaPackage(
        persona_id="inaba", version="deadline", display_name="Synthetic", system_prompt="Reply normally.",
    ))
    knowledge = KnowledgeService(session, WaitForEmbedding())
    knowledge.ingest(KnowledgeDocumentCreate(source_uri="deadline.md", content="Citrine uses a copper bracket."))
    session.commit()
    monkeypatch.setattr(dependencies.settings, "personal_gte_chat_timeout_seconds", 0.025)
    provider = CapturingProvider()
    chat = ChatService(session, ProviderRouter(external=None, local=provider, mode="local_worker"), knowledge)
    async with asyncio.timeout(2):
        result = await chat.chat(
            ChatRequest(channel="web", user_id=str(owner.id), session_id="deadline", text="Which copper bracket?"),
            memory_owner=owner.id,
        )
    assert cancelled.is_set()
    assert result.response.speech == "Context received."
    assert result.knowledge_sources[0].source_uri == "deadline.md"


@pytest.mark.asyncio
async def test_ownerless_group_chat_uses_keyword_knowledge_when_embedding_is_down(session):
    from packages.providers.base import ProviderError

    class OfflineEmbedding(HashEmbeddingProvider):
        async def aembed(self, texts):
            raise ProviderError("synthetic GTE outage")

    PersonaRepository(session).upsert_version(PersonaPackage(
        persona_id="inaba", version="outage", display_name="Synthetic", system_prompt="Reply normally.",
    ))
    KnowledgeService(session, HashEmbeddingProvider()).ingest(
        KnowledgeDocumentCreate(source_uri="outage.md", content="Citrine uses a copper bracket."))
    session.commit()
    chat = ChatService(
        session, ProviderRouter(external=None, local=CapturingProvider(), mode="local_worker"),
        KnowledgeService(session, OfflineEmbedding()),
    )
    result = await chat.chat(ChatRequest(
        channel="qq", user_id="1900008101", session_id="qq:group:1900000100", text="Which copper bracket?",
    ))
    assert result.response.speech == "Context received."
    assert [source.source_uri for source in result.knowledge_sources] == ["outage.md"]


@pytest.mark.asyncio
async def test_chat_combines_persona_matching_memory_and_knowledge(session) -> None:
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="inaba-2",
            display_name="Inaba",
            system_prompt="Unique persona instruction.",
        )
    )
    owner = User(display_name="Synthetic owner", auth_type="local", is_active=True)
    session.add(owner)
    session.flush()
    for session_id in ("prior-session", "session-1"):
        session.add(SessionRecord(id=session_id, channel="web", user_id=str(owner.id), owner_user_id=owner.id))
    knowledge = KnowledgeService(session, HashEmbeddingProvider())
    knowledge.ingest(
        KnowledgeDocumentCreate(source_uri="knowledge/tea.md", content="# Tea\nJasmine tea is fragrant.")
    )
    provider = CapturingProvider()
    memory_service = MemoryService(session)
    memory_service.set_policy(owner.id, "high_confidence")
    session.commit()
    chat_service = ChatService(session, ProviderRouter(external=None, local=provider, mode="local_worker"), knowledge)
    await chat_service.chat(
        ChatRequest(channel="web", session_id="prior-session", user_id=str(owner.id), text="I prefer jasmine tea"),
        memory_owner=owner.id,
    )
    result = await chat_service.chat(
        ChatRequest(channel="web", session_id="session-1", user_id=str(owner.id), text="Tell me about jasmine tea"),
        memory_owner=owner.id,
    )
    joined_prompt = "\n".join(message["content"] for message in provider.messages)

    assert result.response.speech == "Context received."
    assert "Unique persona instruction." in joined_prompt
    assert "I prefer jasmine tea" in joined_prompt
    assert "Jasmine tea is fragrant." in joined_prompt
    assert result.knowledge_sources[0].source_uri == "knowledge/tea.md"
    assert result.knowledge_sources[0].document_version == 1
    assert "content" not in result.knowledge_sources[0].model_dump()

    external = CapturingProvider()
    external_chat = ChatService(session, ProviderRouter(external=external), knowledge)
    for prompt in ("Tell me about jasmine tea", "What did I just ask?"):
        await external_chat.chat(
            ChatRequest(channel="web", session_id="prior-session", user_id=str(owner.id), text=prompt),
            memory_owner=owner.id,
        )
    external_prompt = "\n".join(message["content"] for message in external.messages)
    assert "Tell me about jasmine tea" in external_prompt
    assert "I prefer jasmine tea" not in external_prompt
    assert "Jasmine tea is fragrant." not in external_prompt
    with pytest.raises(LookupError, match="Session not found"):
        await external_chat.chat(
            ChatRequest(channel="web", session_id="prior-session", user_id=str(owner.id), text="No authenticated owner"),
        )


def test_chat_endpoint_passes_persona_memory_and_knowledge_to_provider(session, monkeypatch) -> None:
    service_token = "unit-test-service-token"
    monkeypatch.setattr(dependencies.settings, "service_token", SecretStr(service_token))
    PersonaRepository(session).upsert_version(
        PersonaPackage(
            persona_id="inaba",
            version="inaba-api",
            display_name="Inaba",
            system_prompt="Endpoint persona instruction.",
        )
    )
    memory = MemoryService(session).create_candidate(
        MemoryCandidateCreate(
            type="preference",
            content="Endpoint memory.",
            scope="shared",
            persona_id="inaba",
            subject_id="api-user",
            session_id="api-session",
            source_runtime_mode="human",
        )
    )
    MemoryService(session).confirm(memory.id)
    knowledge = KnowledgeService(session, HashEmbeddingProvider())
    knowledge.ingest(
        KnowledgeDocumentCreate(source_uri="knowledge/endpoint.md", content="# Endpoint\nEndpoint knowledge.")
    )
    session.commit()
    provider = CapturingProvider()

    def override_session():
        yield session

    def override_router():
        return ProviderRouter(external=provider)

    def override_knowledge():
        return knowledge

    app.dependency_overrides = {
        dependencies.get_session: override_session,
        get_provider_router: override_router,
        get_knowledge_service: override_knowledge,
    }
    try:
        response = TestClient(app).post(
            "/api/chat",
            json={"channel": "web", "session_id": "api-session", "user_id": "api-user", "text": "Endpoint"},
            headers={"Authorization": f"Bearer {service_token}"},
        )
    finally:
        app.dependency_overrides.clear()

    prompt = "\n".join(message["content"] for message in provider.messages)
    assert response.status_code == 200
    assert "Endpoint persona instruction." in prompt
    assert "Endpoint memory." in prompt
    assert "Endpoint knowledge." in prompt


def test_local_summary_has_bounded_source_only_from_its_session(session):
    PersonaRepository(session).upsert_version(PersonaPackage(
        persona_id="inaba", version="unit", display_name="Synthetic", system_prompt="Reply using supplied evidence.",
    ))
    start = datetime.now(UTC)
    for thread, owner in (("summary-test", "owner"), ("other-summary", "other")):
        session.add(SessionRecord(id=thread, channel="web", user_id=owner))
    session.flush()
    goal = Message(
        session_id="summary-test", role="user", content="This session we are cataloging synthetic meteors.",
        created_at=start,
    )
    session.add_all([goal, Message(
        session_id="other-summary", role="user", content="This session is a different user's task.",
        created_at=start,
    )])
    for turn in range(1, 14):
        session.add(Message(
            session_id="summary-test", role="user", content="Intervening detail. " * 50,
            created_at=start + timedelta(seconds=turn),
        ))
    session.flush()
    event = ChatEvent(
        event_id=uuid4(), trace_id=uuid4(), channel="web", session_id="summary-test",
        user_id="owner", text="What are we cataloging?", timestamp=start + timedelta(seconds=14),
    )
    builder = ContextBuilder(session, context_window=3072, answer_reserve=1024)
    context = builder.build(event, "local", allow_personal=True)
    assert [entry.source_message_id for entry in context.session_summary] == [goal.id]
    messages = builder.to_messages(context, event)
    assert "cataloging synthetic meteors" in messages[-1]["content"]
    assert "different user" not in str(messages)
    assert sum(len(message["content"].encode("utf-8")) + 12 for message in messages) <= 2048


@pytest.mark.asyncio
async def test_grounded_chat_abstains_without_an_in_scope_source(session):
    PersonaRepository(session).upsert_version(PersonaPackage(
        persona_id="inaba", version="unit", display_name="Synthetic", system_prompt="Use evidence.",
    ))
    provider = CapturingProvider()
    router = ProviderRouter(external=None, local=provider, mode="local_worker")
    result = await ChatService(session, router).chat(ChatRequest(
        channel="web", session_id="grounded-empty", user_id="owner",
        text="Which record identifies a fictional object?", require_knowledge_sources=True,
    ))
    assert result.provider == "core-grounding"
    assert "未找到" in result.response.speech
    assert not result.knowledge_sources and provider.messages == []
