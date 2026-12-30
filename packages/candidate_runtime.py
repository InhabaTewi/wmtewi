from typing import Any

from packages.graph_memory.neo4j_repository import Neo4jGraphContextProvider, Neo4jGraphMemoryRepository
from packages.operations.service import OperationAction, OperationsRunner
from packages.runtime_composition import AppRuntimeComposition, configure_runtime_composition


class CandidateOperationsRunner:
    """Candidate-only runner that records no host action and has no side effects."""

    def read(self, action: str) -> dict[str, Any]:
        return {"state": "candidate", "action": action, "qq_outbound_enabled": False}

    def write(self, action: OperationAction) -> dict[str, Any]:
        return {"state": "candidate", "action": action, "qq_outbound_enabled": False}


def configure_candidate_runtime(driver: Any, database: str = "neo4j") -> Neo4jGraphMemoryRepository:
    repository = Neo4jGraphMemoryRepository(driver, database)
    configure_runtime_composition(
        AppRuntimeComposition(
            graph_context_provider=Neo4jGraphContextProvider(repository),
            graph_memory_store=repository,
            operations_runner=CandidateOperationsRunner(),
            candidate_mode=True,
        )
    )
    return repository