import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from apps.control_api.personal_knowledge import source_excerpt
from apps.control_api.personal_work import cancel, list_work
from packages.embedding_contract import GTE_MODEL_ID
from packages.inference_jobs.service import InferenceJobService
from packages.knowledge.embedding import HashEmbeddingProvider
from packages.knowledge.service import KnowledgeService
from packages.memory.extraction import SemanticExtraction, grounded_semantic_fact
from packages.memory.service import MemoryService
from packages.memory.work_queue import WORK_LEASE, claim, enqueue, leased
from packages.memory.work_runner import PersonalWorkRunner
from packages.persistence.config import settings
from packages.persistence.models import Base, KnowledgeCollection, Message, PersonalMemoryEmbedding, PersonalWork, SessionRecord, User
from packages.providers.base import ProviderTimeoutError, ProviderUnavailableError
from packages.schemas.inference import InferenceJobPayload, PERSONAL_EXTRACTION_JOB
from packages.schemas.knowledge import KnowledgeDocumentCreate


class SyntheticGTE(HashEmbeddingProvider):
    model_id = GTE_MODEL_ID

    def __init__(self) -> None:
        super().__init__()
        self.fail = False

    async def aembed(self, texts):
        if self.fail:
            raise ProviderUnavailableError("Synthetic disconnected service")
        return await super().aembed(texts)


@pytest.fixture
def store(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'synthetic.sqlite'}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(settings, "personal_background_work_enabled", True)
    with sessions.begin() as session:
        owner = User(display_name="Synthetic A", auth_type="local", is_active=True)
        other = User(display_name="Synthetic B", auth_type="local", is_active=True)
        session.add_all([owner, other])
        session.flush()
        session.add(SessionRecord(id="test-a", channel="web", user_id=str(owner.id), owner_user_id=owner.id))
        MemoryService(session).set_policy(owner.id, "high_confidence")
    yield sessions, owner.id, other.id
    engine.dispose()


def submit_message(session, owner, content="I prefer copper puzzles"):
    msg = Message(session_id="test-a", content=content, role="user")
    session.add(msg)
    session.flush()
    spec = {"persona": "inaba", "event": str(uuid4()), "runtime": "local", "local": True, "embed": True}
    work = enqueue(session, owner, "extract", msg.id, spec)
    assert enqueue(session, owner, "extract", msg.id, spec).id == work.id
    return work.id


def due(session, state="retry"):
    session.execute(update(PersonalWork).where(PersonalWork.state == state).values(
        available_at=datetime.now(UTC) - timedelta(seconds=1),
    ))


@pytest.mark.asyncio
async def test_embedding_disconnect_persists_and_resumes_after_new_runner(store):
    sessions, owner, other = store
    gte = SyntheticGTE()
    gte.fail = True
    with sessions.begin() as session:
        task = submit_message(session, owner)
    runner = PersonalWorkRunner(sessions, gte)
    assert await runner.step()
    assert await runner.step()
    with sessions.begin() as session:
        assert session.get(PersonalWork, task).state == "completed"
        vector_job = session.scalar(select(PersonalWork).where(PersonalWork.kind == "memory_vector"))
        assert (vector_job.state, vector_job.error, vector_job.attempts) == ("retry", "ProviderUnavailableError", 1)
        assert MemoryService(session).personal_memories(other) == []
        due(session)
    gte.fail = False
    assert await PersonalWorkRunner(sessions, gte).step()
    with sessions() as session:
        assert session.get(PersonalWork, vector_job.id).attempts == 2
        assert session.get(PersonalMemoryEmbedding, vector_job.target_id) is not None


@pytest.mark.asyncio
async def test_runner_does_not_claim_work_while_dependencies_are_unavailable(store):
    sessions, owner, _ = store
    with sessions.begin() as session:
        task_id = submit_message(session, owner)

    async def unavailable():
        return False

    runner = PersonalWorkRunner(
        sessions, SyntheticGTE(), dependency_readiness=unavailable,
    )
    assert not await runner.step()
    with sessions() as session:
        task = session.get(PersonalWork, task_id)
        assert (task.state, task.attempts) == ("pending", 0)


@pytest.mark.asyncio
async def test_runner_pauses_after_a_dependency_fails_during_processing(store):
    sessions, owner, _ = store
    with sessions.begin() as session:
        submit_message(session, owner)

    async def available():
        return True

    gte = SyntheticGTE()
    runner = PersonalWorkRunner(
        sessions, gte, dependency_readiness=available, dependency_failure_pause_seconds=30,
    )
    assert await runner.step()
    gte.fail = True
    assert await runner.step()
    with sessions() as session:
        vector_work = session.scalar(select(PersonalWork).where(PersonalWork.kind == "memory_vector"))
        assert vector_work is not None
        assert (vector_work.state, vector_work.attempts) == ("retry", 1)
    assert not await runner.step()
    with sessions() as session:
        vector_work = session.scalar(select(PersonalWork).where(PersonalWork.kind == "memory_vector"))
        assert vector_work is not None
        assert (vector_work.state, vector_work.attempts) == ("retry", 1)


@pytest.mark.asyncio
async def test_extraction_timeout_retries_as_one_review_candidate(store):
    sessions, owner, _ = store
    statement = "搬到桂林以后我已经不开车通勤了。"

    class SemanticProvider:
        name = "synthetic"
        model_id = "synthetic-qwen"

        def __init__(self, fail: bool) -> None:
            self.fail = fail

        async def health(self) -> bool:
            return not self.fail

        async def aclose(self) -> None:
            pass

        async def generate(
            self, messages: list[dict[str, str]], response_schema: type[BaseModel], trace_id: str,
        ) -> BaseModel:
            assert messages[-1]["content"] == statement
            if self.fail:
                raise ProviderTimeoutError("Synthetic read timeout")
            return response_schema.model_validate({"fact": {
                "evidence": "我已经不开车通勤了", "type": "state_change", "subject": "self",
                "time": "current", "transition": "negation", "confidence": "high",
            }})

    with sessions.begin() as session:
        job = submit_message(session, owner, statement)
    gte = SyntheticGTE()
    assert await PersonalWorkRunner(sessions, gte, SemanticProvider(True)).step()
    with sessions.begin() as session:
        task = session.get(PersonalWork, job)
        assert (task.state, task.attempts, task.error, task.result_id) == ("retry", 1, "ProviderTimeoutError", None)
        due(session)
    assert await PersonalWorkRunner(sessions, gte, SemanticProvider(False)).step()
    with sessions() as session:
        task = session.get(PersonalWork, job)
        assert (task.state, task.attempts) == ("completed", 2)
        assert [(item.id, item.content, item.confirmed) for item in
                MemoryService(session).personal_memories(owner)] == [(task.result_id, statement, False)]


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["forget", "correct", "off"])
async def test_running_vector_cannot_commit_after_invalidation(store, operation):
    sessions, owner, _ = store
    entered, unblock = asyncio.Event(), asyncio.Event()

    class BlockingGTE(SyntheticGTE):
        async def aembed(self, texts):
            entered.set()
            await unblock.wait()
            return await super().aembed(texts)

    with sessions.begin() as session:
        extract_id = submit_message(session, owner)
    runner = PersonalWorkRunner(sessions, BlockingGTE())
    await runner.step()
    processing = asyncio.create_task(runner.step())
    await asyncio.wait_for(entered.wait(), timeout=2)
    with sessions.begin() as session:
        memory_id = session.get(PersonalWork, extract_id).result_id
        service = MemoryService(session)
        if operation == "forget":
            service.forget_personal(owner, memory_id)
        elif operation == "correct":
            service.correct_personal(owner, memory_id, "I prefer indigo puzzles")
        else:
            service.set_policy(owner, "off")
    unblock.set()
    assert await processing
    with sessions() as session:
        assert session.get(PersonalMemoryEmbedding, memory_id) is None
        assert session.scalar(select(PersonalWork.state).where(PersonalWork.kind == "memory_vector")) == "cancelled"


def test_expired_claim_cannot_write_under_replacement_lease(store):
    sessions, owner, _ = store
    with sessions.begin() as session:
        target = submit_message(session, owner)
        now = datetime.now(UTC)
        job, first = claim(session, now)
        assert job == target
    with sessions.begin() as session:
        assert claim(session, now + timedelta(seconds=1)) is None
        job, replacement = claim(session, now + WORK_LEASE + timedelta(seconds=1))
        assert job == target and first != replacement
        assert leased(session, job, first, lock=True) is None
        assert leased(session, job, replacement, lock=True).attempts == 2


def test_sqlite_concurrent_consumers_claim_one_lease(store):
    sessions, owner, _ = store
    with sessions.begin() as session:
        target = submit_message(session, owner)
    now = datetime.now(UTC)
    ready = Barrier(2, timeout=5)

    def try_claim():
        with sessions.begin() as session:
            ready.wait()
            return claim(session, now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.submit(try_claim), pool.submit(try_claim)
        claimed = [result for result in (first.result(), second.result()) if result is not None]
    assert len(claimed) == 1
    job, token = claimed[0]
    assert job == target
    with sessions() as session:
        assert leased(session, job, token).attempts == 1


@pytest.mark.asyncio
async def test_old_document_reindex_is_cancelled_after_delete(store):
    sessions, owner, _ = store
    gte = SyntheticGTE()
    with sessions.begin() as session:
        collection = KnowledgeCollection(owner_user_id=owner, name="Synthetic docs")
        session.add(collection)
        session.flush()
        service = KnowledgeService(session, gte, collection.id)
        doc = service.ingest(KnowledgeDocumentCreate(source_uri="note.md", content="Synthetic citrine workflow."))
        job = enqueue(session, owner, "reindex_document", collection.id, {
            "source": doc.source_uri, "base_id": str(doc.id), "next_version": 2, "content": None,
        })
        service.delete(doc.id)
    await PersonalWorkRunner(sessions, gte).step()
    with sessions() as session:
        assert session.get(PersonalWork, job.id).state == "cancelled"
        assert KnowledgeService(session, gte, collection.id).list_documents() == []


def test_semantic_extraction_can_only_stage_the_exact_user_statement():
    statement = "搬到桂林以后我已经不开车通勤了。"
    result = SemanticExtraction.model_validate({"fact": {
        "evidence": "我已经不开车通勤了", "type": "state_change", "subject": "self",
        "time": "current", "transition": "negation", "confidence": "high",
    }})
    fact = grounded_semantic_fact(statement, result)
    assert fact.content == statement and not fact.eligible_for_auto_confirm
    assert grounded_semantic_fact("开玩笑，" + statement, result) is None
    assert grounded_semantic_fact("我仍然开车通勤。", result) is None


def test_work_and_original_source_are_owner_scoped(store):
    sessions, owner, other = store
    gte = SyntheticGTE()
    with sessions.begin() as session:
        job = submit_message(session, owner)
        collection = KnowledgeCollection(owner_user_id=owner, name="Synthetic source fixture")
        session.add(collection)
        session.flush()
        knowledge = KnowledgeService(session, gte, collection.id)
        doc = knowledge.ingest(KnowledgeDocumentCreate(source_uri="fixture.md", content="Citrine uses a copper bracket."))
        hit = knowledge.keyword_search("citrine copper")[0]
    with sessions() as session:
        a, b = session.get(User, owner), session.get(User, other)
        assert [row.id for row in list_work(a, session)] == [job]
        assert list_work(b, session) == []
        with pytest.raises(HTTPException) as cross_owner:
            cancel(job, b, session)
        assert cross_owner.value.status_code == 404
        with pytest.raises(HTTPException) as denied_source:
            source_excerpt(hit.id, b, session)
        assert denied_source.value.status_code == 404
        assert source_excerpt(hit.id, a, session).content == "Citrine uses a copper bracket."
        KnowledgeService(session, gte, collection.id).delete(doc.id)
        session.commit()
        with pytest.raises(HTTPException) as deleted_source:
            source_excerpt(hit.id, a, session)
        assert deleted_source.value.status_code == 404


def test_foreground_job_claim_precedes_pending_extraction(store):
    sessions, _, _ = store
    worker = "synthetic-priority-worker"
    with sessions.begin() as session:
        service = InferenceJobService(session)
        background = service.create(
            request_id=uuid4(), trace_id=uuid4(), target_worker_id=worker, model_alias="qwen-test",
            model_version_requirement=None,
            payload=InferenceJobPayload(
                messages=[{"role": "user", "content": "fixture"}],
                response_schema={"name": "SemanticExtraction"}, job_type=PERSONAL_EXTRACTION_JOB,
            ),
        )
        chat = service.create(
            request_id=uuid4(), trace_id=uuid4(), target_worker_id=worker, model_alias="qwen-test",
            model_version_requirement=None,
            payload=InferenceJobPayload(
                messages=[{"role": "user", "content": "foreground chat"}], response_schema={"name": "AgentResponse"},
            ),
        )
        first = service.claim(worker)
        second = service.claim(worker)
        assert first is not None and first.id == chat.id
        assert second is not None and second.id == background.id
