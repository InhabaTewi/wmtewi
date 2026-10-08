import asyncio

from packages.dialogue_debug import DialogueDebugService
from packages.operations.service import OperationsService, SafeOperationsRunner
from packages.runtime_composition import AppRuntimeComposition, configure_runtime_composition, get_runtime_composition, operations_runner
from packages.candidate_runtime import CandidateOperationsRunner, configure_candidate_runtime
from packages.persistence.models import CharacterCard, User
from packages.fixed_qa.service import FixedQAService
from packages.schemas.fixed_qa import FixedQAImportRequest


class ObservedGraphProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []

    def context(self, character_key: str | None, query: str) -> dict[str, object] | None:
        self.calls.append((character_key, query))
        return {"source_marker": "graph_memory", "node_count": 1, "relationship_count": 0, "summaries": ["Candidate graph"]}


class FakeOperationsRunner:
    def read(self, action: str) -> dict[str, object]:
        return {"state": "candidate", "action": action}

    def write(self, action: str) -> dict[str, object]:
        return {"state": "candidate", "action": action}


def test_runtime_composition_defaults_are_safe() -> None:
    configure_runtime_composition()
    assert get_runtime_composition().graph_context_provider is None
    assert isinstance(operations_runner(), SafeOperationsRunner)


def test_runtime_composition_injects_graph_provider_without_changing_fixed_qa(session) -> None:
    graph = ObservedGraphProvider()
    configure_runtime_composition(AppRuntimeComposition(graph_context_provider=graph, candidate_mode=True))
    try:
        actor = User(display_name="Admin", username="runtime-admin", is_active=True, is_admin=True)
        session.add_all([actor, CharacterCard(card_id="inaba", name="Inaba")])
        session.commit()
        service = DialogueDebugService(session, router=None, knowledge_service=None, graph_context_provider=get_runtime_composition().graph_context_provider)
        assert service.graph_context_provider is graph
        FixedQAService(session).import_artifact(FixedQAImportRequest.model_validate({"import_version": "runtime-v1", "source": "qqbot_sanitized", "character_key": "inaba", "sensitive_fields_excluded": True, "qq_identifiers_excluded": True, "entries": [{"question": "fixed", "answer": "answer", "match_type": "exact"}]}))
        debug = service.create(actor, "dialogue-debug", "inaba")
        fixed = asyncio.run(service.send(str(debug.id), "fixed", None, None, False, actor))
        assert fixed.response_source == "fixed_qa"
        assert graph.calls == []
    finally:
        configure_runtime_composition()


def test_runtime_composition_injects_fake_operations_runner(session) -> None:
    runner = FakeOperationsRunner()
    configure_runtime_composition(AppRuntimeComposition(operations_runner=runner, candidate_mode=True))
    try:
        assert OperationsService(session, operations_runner()).read("napcat.status")["state"] == "candidate"
    finally:
        configure_runtime_composition()


def test_candidate_runtime_wires_explicit_neo4j_repository_and_runner() -> None:
    class Driver:
        def close(self) -> None:
            return None

    repository = configure_candidate_runtime(Driver())
    try:
        composition = get_runtime_composition()
        assert composition.candidate_mode is True
        assert composition.graph_memory_store is repository
        assert composition.graph_context_provider is not None
        assert isinstance(operations_runner(), CandidateOperationsRunner)
    finally:
        configure_runtime_composition()