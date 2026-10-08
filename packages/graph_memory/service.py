import re
from dataclasses import dataclass, field
from typing import Protocol

from packages.schemas.graph_memory import GraphMemoryImportRequest, GraphMemorySummaryRead


SENSITIVE = re.compile(r"token|cookie|session|password|secret|authorization|private.?key|qq|group|user", re.IGNORECASE)
IDENTIFIER = re.compile(r"\d{5,}")


class GraphMemoryValidationError(ValueError):
    pass


def validate_graph_memory_request(request: GraphMemoryImportRequest) -> None:
    for node in request.nodes:
        validate_graph_memory_text(node.summary)
        for topic in node.topics:
            validate_graph_memory_text(topic)


def validate_graph_memory_text(value: str) -> None:
    if SENSITIVE.search(value) or IDENTIFIER.search(value):
        raise GraphMemoryValidationError("Graph artifact contains a prohibited sensitive field")


class GraphContextProvider(Protocol):
    def context(self, character_key: str | None, query: str) -> dict[str, object] | None: ...


@dataclass
class CandidateGraph:
    nodes: dict[str, tuple[str, str, list[str]]] = field(default_factory=dict)
    relationships: list[tuple[str, str, str]] = field(default_factory=list)


class GraphMemoryService:
    """Candidate-only in-memory graph adapter; no external graph connection exists."""

    def __init__(self) -> None:
        self._graphs: dict[str, CandidateGraph] = {}

    def context(self, character_key: str | None, query: str) -> dict[str, object] | None:
        if not character_key:
            return None
        summary = self.summary(character_key, query)
        if not summary.summaries:
            return None
        return {"source_marker": summary.source_marker, "node_count": summary.node_count, "relationship_count": summary.relationship_count, "summaries": summary.summaries}

    def import_artifact(self, request: GraphMemoryImportRequest) -> GraphMemorySummaryRead:
        self._validate_request(request)
        graph = CandidateGraph()
        for node in request.nodes:
            graph.nodes[node.key] = (node.kind, node.summary.strip(), node.topics)
        for relationship in request.relationships:
            if relationship.source_key not in graph.nodes or relationship.target_key not in graph.nodes:
                raise GraphMemoryValidationError("Graph relationship references an unknown node")
            graph.relationships.append((relationship.source_key, relationship.target_key, relationship.relation))
        self._graphs[request.character_key] = graph
        return self.summary(request.character_key)

    def summary(self, character_key: str, topic: str | None = None) -> GraphMemorySummaryRead:
        graph = self._graphs.get(character_key, CandidateGraph())
        topic_lower = topic.lower() if topic else None
        summaries = [summary for _, summary, topics in graph.nodes.values() if topic_lower is None or topic_lower in summary.lower() or any(topic_lower in item.lower() for item in topics)]
        return GraphMemorySummaryRead(character_key=character_key, node_count=len(graph.nodes), relationship_count=len(graph.relationships), summaries=summaries[:8], source_marker="graph_memory", adapter_status="in_memory_candidate_only")

    def _validate_request(self, request: GraphMemoryImportRequest) -> None:
        validate_graph_memory_request(request)


graph_memory_service = GraphMemoryService()