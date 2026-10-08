import asyncio

import pytest

from packages.fixed_qa.service import FixedQAService, FixedQAValidationError
from packages.graph_memory.service import GraphMemoryService, GraphMemoryValidationError
from packages.graph_memory.neo4j_repository import Neo4jGraphMemoryRepository
from packages.dialogue_debug import DialogueDebugService
from packages.persistence.models import CharacterCard, User
from packages.schemas.fixed_qa import FixedQAImportRequest
from packages.schemas.graph_memory import GraphMemoryImportRequest


def _fixed_qa_request(**changes):
    payload = {
        "import_version": "candidate-v1",
        "source": "qqbot_sanitized",
        "character_key": "inaba",
        "sensitive_fields_excluded": True,
        "qq_identifiers_excluded": True,
        "entries": [
            {"question": "hello", "answer": "exact answer", "match_type": "exact", "priority": 1},
            {"question": "topic", "trigger": "tea", "answer": "keyword answer", "match_type": "keyword", "priority": 2},
        ],
    }
    payload.update(changes)
    return FixedQAImportRequest.model_validate(payload)


def test_fixed_qa_prefers_exact_then_keyword_and_priority(session):
    service = FixedQAService(session)
    summary = service.import_artifact(_fixed_qa_request())

    assert summary.entry_count == 2
    assert service.match("inaba", "hello").answer == "exact answer"
    assert service.match("inaba", "I want tea").answer == "keyword answer"
    assert not service.match("inaba", "unmatched").matched


def test_fixed_qa_ignores_inactive_entries_and_isolates_characters(session):
    service = FixedQAService(session)
    service.import_artifact(_fixed_qa_request(entries=[
        {"question": "active", "answer": "active answer", "match_type": "exact", "priority": 1},
        {"question": "inactive", "answer": "inactive answer", "match_type": "exact", "enabled": False},
    ]))
    service.import_artifact(_fixed_qa_request(
        import_version="candidate-v2",
        character_key="other",
        entries=[{"question": "active", "answer": "other answer", "match_type": "exact", "priority": 99}],
    ))

    assert service.match("inaba", "active").answer == "active answer"
    assert not service.match("inaba", "inactive").matched
    assert service.match("other", "active").answer == "other answer"


def test_fixed_qa_priority_is_deterministic_within_match_type(session):
    service = FixedQAService(session)
    service.import_artifact(_fixed_qa_request(entries=[
        {"question": "low", "trigger": "tea", "answer": "low priority", "match_type": "keyword", "priority": 1},
        {"question": "high", "trigger": "tea", "answer": "high priority", "match_type": "keyword", "priority": 10},
    ]))

    assert service.match("inaba", "tea please").answer == "high priority"


def test_fixed_qa_rejects_sensitive_artifacts(session):
    with pytest.raises(FixedQAValidationError, match="prohibited"):
        FixedQAService(session).import_artifact(_fixed_qa_request(entries=[{"question": "token please", "answer": "no", "match_type": "exact"}]))
    with pytest.raises(FixedQAValidationError, match="prohibited"):
        FixedQAService(session).import_artifact(_fixed_qa_request(entries=[{"question": "numeric identity 55555", "answer": "no", "match_type": "exact"}]))


def test_graph_memory_isolated_in_memory_and_validates_edges():
    service = GraphMemoryService()
    request = GraphMemoryImportRequest.model_validate({
        "import_version": "candidate-v1", "source": "qqbot_sanitized", "character_key": "inaba",
        "sensitive_fields_excluded": True, "qq_identifiers_excluded": True,
        "nodes": [{"key": "inaba", "kind": "Character", "summary": "Enjoys tea", "topics": ["tea"]}, {"key": "tea", "kind": "Topic", "summary": "A warm drink"}],
        "relationships": [{"source_key": "inaba", "target_key": "tea", "relation": "PREFERS"}],
    })
    summary = service.import_artifact(request)

    assert summary.adapter_status == "in_memory_candidate_only"
    assert summary.node_count == 2
    assert service.summary("inaba", "tea").summaries == ["Enjoys tea"]
    bad = GraphMemoryImportRequest.model_validate({
        **request.model_dump(),
        "relationships": [{"source_key": "inaba", "target_key": "missing", "relation": "PREFERS"}],
    })
    with pytest.raises(GraphMemoryValidationError, match="unknown"):
        service.import_artifact(bad)

    low_risk_identifier = GraphMemoryImportRequest.model_validate({
        **request.model_dump(),
        "nodes": [{"key": "inaba", "kind": "Character", "summary": "numeric identity 55555"}],
        "relationships": [],
    })
    assert service.import_artifact(low_risk_identifier).node_count == 1

    sensitive = GraphMemoryImportRequest.model_validate({
        **request.model_dump(),
        "nodes": [{"key": "inaba", "kind": "Character", "summary": "password value"}],
        "relationships": [],
    })
    with pytest.raises(GraphMemoryValidationError, match="prohibited"):
        service.import_artifact(sensitive)


def test_neo4j_repository_uses_parameterized_character_scoped_queries():
    calls = []

    class Result:
        def consume(self):
            return None

        def single(self):
            return {"node_count": 2, "relationship_count": 1, "summaries": ["Enjoys tea"]}

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def run(self, query, **parameters):
            calls.append((query, parameters))
            return Result()

    class Driver:
        def session(self, **_):
            return Session()

        def close(self):
            return None

    repository = Neo4jGraphMemoryRepository(Driver())
    summary = repository.import_artifact(GraphMemoryImportRequest.model_validate({
        "import_version": "neo4j-v1", "source": "qqbot_sanitized", "character_key": "inaba",
        "sensitive_fields_excluded": True, "qq_identifiers_excluded": True,
        "nodes": [{"key": "inaba", "kind": "Character", "summary": "Enjoys tea"}, {"key": "tea", "kind": "Topic", "summary": "A warm drink"}],
        "relationships": [{"source_key": "inaba", "target_key": "tea", "relation": "PREFERS"}],
    }))

    assert summary.adapter_status == "neo4j"
    assert summary.node_count == 2
    assert all("$character_key" in query or "RETURN size(nodes)" in query for query, _ in calls)
    assert all(parameters.get("character_key") == "inaba" for _, parameters in calls)


def test_dialogue_debug_returns_fixed_qa_without_a_provider(session):
    actor = User(display_name="Admin", username="admin", email=None, is_active=True, is_admin=True)
    card = CharacterCard(card_id="inaba", name="Inaba")
    session.add_all([actor, card])
    session.commit()
    FixedQAService(session).import_artifact(_fixed_qa_request())
    debug = DialogueDebugService(session, router=None, knowledge_service=None).create(actor, "dialogue-debug", "inaba")

    result = asyncio.run(DialogueDebugService(session, router=None, knowledge_service=None).send(str(debug.id), "hello", None, None, True, actor))

    assert result.response_source == "fixed_qa"
    assert result.provider == "fixed_qa"
    assert result.assistant_message == "exact answer"
    assert result.debug_payload == {"response_source": "fixed_qa"}