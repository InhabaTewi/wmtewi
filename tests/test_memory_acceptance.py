from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from apps.control_api.personal_memory import ManualMemory, create_memory
from packages.memory.extraction import extract_fact, fact_slot, fact_text
from packages.memory.service import MemoryService, MemoryWriteError
from packages.persistence.models import Base, Message, SessionRecord, User
from packages.schemas.memory import MemoryCandidateCreate, MemorySearchRequest


def _confirmed_memory(
    service: MemoryService,
    *,
    persona_id: str,
    user_id: str,
    session_id: str,
    content: str,
    scope: str = "shared",
) -> None:
    memory = service.create_candidate(
        MemoryCandidateCreate(
            type="preference",
            content=content,
            scope=scope,
            persona_id=persona_id,
            subject_id=user_id,
            session_id=session_id,
            source_runtime_mode="human",
        )
    )
    service.confirm(memory.id)


def test_memory_persists_when_database_is_reopened(tmp_path) -> None:
    database_path = tmp_path / "acceptance.db"
    engine = create_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)

    with sessions() as first_process:
        service = MemoryService(first_process)
        _confirmed_memory(
            service, persona_id="inaba", user_id="user-1", session_id="session-1", content="prefers tea"
        )
        first_process.commit()

    engine.dispose()
    restarted_engine = create_engine(f"sqlite:///{database_path}")
    restarted_sessions = sessionmaker(bind=restarted_engine)
    with restarted_sessions() as restarted_process:
        memories = MemoryService(restarted_process).search(
            MemorySearchRequest(persona_id="inaba", subject_id="user-1", session_id="session-1")
        )

    assert [memory.content for memory in memories] == ["prefers tea"]


def test_legacy_shared_memory_remains_in_its_source_session(session) -> None:
    service = MemoryService(session)
    _confirmed_memory(service, persona_id="inaba", user_id="user-1", session_id="session-1", content="visible")
    _confirmed_memory(service, persona_id="other", user_id="user-1", session_id="session-1", content="other persona")
    _confirmed_memory(service, persona_id="inaba", user_id="user-2", session_id="session-1", content="other user")
    _confirmed_memory(
        service, persona_id="inaba", user_id="user-1", session_id="session-2", content="shared across sessions"
    )
    _confirmed_memory(
        service,
        persona_id="inaba",
        user_id="user-1",
        session_id="session-2",
        content="not shared from another session",
        scope="group",
    )
    _confirmed_memory(
        service,
        persona_id="inaba",
        user_id="user-1",
        session_id="session-1",
        content="current-session group memory",
        scope="group",
    )
    session.commit()

    memories = service.by_context(persona_id="inaba", subject_id="user-1", session_id="session-1")

    assert {memory.content for memory in memories} == {
        "visible",
        "current-session group memory",
    }


@pytest.mark.parametrize("text", ["记住：我家的猫叫豆包", "我家猫叫豆包", "我的猫叫豆包"])
def test_explicit_pet_name_variants_share_one_confirmable_slot(text: str) -> None:
    fact = extract_fact(text, [])

    assert fact is not None and fact.type == "stable_fact" and fact.eligible_for_auto_confirm
    assert fact_slot(fact.content) == "cat_name"
    assert fact_text(fact.content) == "我的猫叫豆包"


def test_conflict_requires_owner_confirmation_or_can_be_discarded(session):
    owner = User(display_name="Synthetic owner")
    session.add(owner)
    session.flush()
    source = SessionRecord(id="personal-conflict", channel="web", user_id=str(owner.id), owner_user_id=owner.id)
    session.add(source)
    session.flush()
    service = MemoryService(session)
    service.set_policy(owner.id, "high_confidence")
    session.flush()

    def extract(text: str):
        message = Message(session_id=source.id, role="user", content=text)
        session.add(message)
        session.flush()
        service.extract_personal(
            owner=owner.id, persona_id="inaba", session_id=source.id, source_message_id=message.id,
            source_event_id=uuid4(), text=text, proposals=[], runtime_mode="local",
        )
        return next(memory for memory in service.personal_memories(owner.id) if memory.content == text)

    old = extract("My cat is named CalciteMoth")
    discarded = extract("My cat is named AmberBirch")
    assert old.confirmed and not discarded.confirmed and discarded.supersedes_id == old.id
    service.forget_personal(owner.id, discarded.id)
    assert [memory.id for memory in service.personal_memories(owner.id)] == [old.id]
    pending = extract("My cat is named StoneLark")
    stale = extract("My cat is named OpalDove")
    confirmed = service.confirm_personal(owner.id, pending.id)
    assert confirmed.version == 2 and confirmed.supersedes_id == old.id
    with pytest.raises(MemoryWriteError, match="prior fact changed"):
        service.confirm_personal(owner.id, stale.id)
    assert [memory.id for memory in service.by_context(
        persona_id="inaba", subject_id=str(owner.id), session_id=source.id, allow_personal=True,
    )] == [confirmed.id]


def test_manually_created_personal_memory_is_confirmed_and_respects_conflicts_and_forget(session):
    owner = User(display_name="Manual memory owner")
    session.add(owner)
    session.flush()
    service = MemoryService(session)

    original = service.create_personal(
        owner.id, fact_type="stable_fact", content="My cat is named CalciteMoth",
    )
    assert original.scope == "personal" and original.confirmed
    assert original.source_runtime_mode == "human"
    with pytest.raises(MemoryWriteError, match="matching fact"):
        service.create_personal(owner.id, fact_type="stable_fact", content=original.content)
    with pytest.raises(MemoryWriteError, match="credentials"):
        service.create_personal(owner.id, fact_type="stable_fact", content="My api_key is abc123")

    replacement = service.create_personal(
        owner.id, fact_type="stable_fact", content="My cat is named AmberBirch",
    )
    assert not replacement.confirmed and replacement.supersedes_id == original.id
    confirmed = service.confirm_personal(owner.id, replacement.id)
    assert confirmed.confirmed and confirmed.version == 2
    assert [memory.id for memory in service.personal_memories(owner.id)] == [replacement.id]


@pytest.mark.asyncio
async def test_personal_memory_endpoint_creates_manual_memory_without_gte(session, monkeypatch):
    owner = User(display_name="Manual endpoint owner")
    session.add(owner)
    session.flush()
    monkeypatch.setattr("packages.persistence.config.settings.personal_gte_enabled", False)
    monkeypatch.setattr("packages.persistence.config.settings.personal_background_work_enabled", False)

    memory = await create_memory(
        ManualMemory(type="preference", content="I prefer copper puzzles"),
        owner,
        session,
        None,
    )

    assert memory.scope == "personal" and memory.confirmed
    assert memory.source_runtime_mode == "human"

    other = User(display_name="Independent memory owner")
    session.add(other)
    session.flush()
    for account, sid in ((owner, "new-manual-memory-session"), (other, "unrelated-session")):
        session.add(SessionRecord(id=sid, channel="web", user_id=str(account.id), owner_user_id=account.id))
    session.flush()
    service = MemoryService(session)
    query = "Do I prefer copper puzzles?"
    assert [item.id for item in service.by_context(
        persona_id="inaba", subject_id=str(owner.id), session_id="new-manual-memory-session",
        allow_personal=True, query=query,
    )] == [memory.id]
    assert not service.by_context(
        persona_id="other-persona", subject_id=str(owner.id), session_id="new-manual-memory-session",
        allow_personal=True, query=query,
    )
    assert not service.by_context(
        persona_id="inaba", subject_id=str(other.id), session_id="unrelated-session",
        allow_personal=True, query=query,
    )


def test_group_candidates_follow_persisted_group_not_sender(session):
    service = MemoryService(session)
    for group, user in (("101", "8001"), ("101", "8002"), ("202", "8001")):
        session.add(SessionRecord(
            id=f"qq:group:{group}:user:{user}", channel="qq", user_id=user, channel_user_key=user,
        ))
    session.flush()
    _confirmed_memory(
        service, persona_id="inaba", user_id="8001", session_id="qq:group:101:user:8001",
        content="Group one task: count the synthetic stars", scope="group",
    )
    assert len(service.by_context(persona_id="inaba", subject_id="8002", session_id="qq:group:101:user:8002")) == 1
    assert not service.by_context(persona_id="inaba", subject_id="8001", session_id="qq:group:202:user:8001")
    assert not service.by_context(persona_id="inaba", subject_id="8001", session_id="qq:group:101:user:8002")
    with pytest.raises(MemoryWriteError, match="does not match"):
        _confirmed_memory(
            service, persona_id="inaba", user_id="8002", session_id="qq:group:101:user:8001",
            content="Invalid group claim", scope="group",
        )