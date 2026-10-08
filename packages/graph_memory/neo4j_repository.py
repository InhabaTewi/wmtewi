from typing import Any, Protocol

from packages.graph_memory.service import validate_graph_memory_request
from packages.schemas.graph_memory import GraphMemoryImportRequest, GraphMemorySummaryRead


class Neo4jDriver(Protocol):
    def session(self, **kwargs: Any) -> Any: ...

    def close(self) -> None: ...


class Neo4jGraphMemoryRepository:
    """Explicitly configured Neo4j storage; no ambient settings or connections."""

    def __init__(self, driver: Neo4jDriver, database: str = "neo4j") -> None:
        self.driver = driver
        self.database = database

    def import_artifact(self, request: GraphMemoryImportRequest) -> GraphMemorySummaryRead:
        validate_graph_memory_request(request)
        with self.driver.session(database=self.database) as session:
            session.run("MATCH (n:GraphMemory {character_key: $character_key}) DETACH DELETE n", character_key=request.character_key).consume()
            for node in request.nodes:
                session.run(
                    "MERGE (n:GraphMemory {character_key: $character_key, key: $key}) "
                    "SET n.kind = $kind, n.summary = $summary, n.topics = $topics",
                    character_key=request.character_key, key=node.key, kind=node.kind, summary=node.summary.strip(), topics=node.topics,
                ).consume()
            for relationship in request.relationships:
                session.run(
                    "MATCH (source:GraphMemory {character_key: $character_key, key: $source_key}) "
                    "MATCH (target:GraphMemory {character_key: $character_key, key: $target_key}) "
                    "MERGE (source)-[:GRAPH_RELATION {relation: $relation}]->(target)",
                    character_key=request.character_key, source_key=relationship.source_key, target_key=relationship.target_key, relation=relationship.relation,
                ).consume()
        return self.summary(request.character_key)

    def summary(self, character_key: str, topic: str | None = None) -> GraphMemorySummaryRead:
        with self.driver.session(database=self.database) as session:
            record = session.run(
                "MATCH (n:GraphMemory {character_key: $character_key}) "
                "OPTIONAL MATCH (n)-[r:GRAPH_RELATION]->() "
                "WITH collect(DISTINCT n) AS nodes, count(DISTINCT r) AS relationship_count "
                "RETURN size(nodes) AS node_count, relationship_count, "
                "[n IN nodes WHERE $topic IS NULL OR toLower(n.summary) CONTAINS toLower($topic) OR any(item IN n.topics WHERE toLower(item) CONTAINS toLower($topic)) | n.summary][..8] AS summaries",
                character_key=character_key, topic=topic,
            ).single()
        return GraphMemorySummaryRead(character_key=character_key, node_count=int(record["node_count"]), relationship_count=int(record["relationship_count"]), summaries=list(record["summaries"]), source_marker="graph_memory", adapter_status="neo4j")

    def ping(self) -> bool:
        with self.driver.session(database=self.database) as session:
            record = session.run("RETURN 1 AS ready").single()
        return record is not None and record["ready"] == 1

    def close(self) -> None:
        self.driver.close()


class Neo4jGraphContextProvider:
    """Redacted context adapter for a configured Neo4j graph repository."""

    def __init__(self, repository: Neo4jGraphMemoryRepository) -> None:
        self.repository = repository

    def context(self, character_key: str | None, query: str) -> dict[str, object] | None:
        if not character_key:
            return None
        summary = self.repository.summary(character_key, query)
        if not summary.summaries:
            return None
        return {
            "source_marker": summary.source_marker,
            "node_count": summary.node_count,
            "relationship_count": summary.relationship_count,
            "summaries": summary.summaries,
        }