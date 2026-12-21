from packages.graph_memory.service import GraphMemoryValidationError
from packages.schemas.graph_memory import GraphMemoryImportRequest, GraphNodeImport, GraphitiStyleGraphImportDTO


class GraphitiToGraphMemoryMapper:
    def map(self, artifact: GraphitiStyleGraphImportDTO) -> GraphMemoryImportRequest:
        nodes = [GraphNodeImport(key=artifact.character_key, kind="Character", summary="Character graph memory")]
        nodes.extend(GraphNodeImport(key=item.id, kind="Event", summary=item.summary, topics=item.topics) for item in artifact.episodes)
        nodes.extend(GraphNodeImport(key=item.id, kind="Memory", summary=item.summary, topics=item.topics) for item in artifact.facts)
        nodes.extend(GraphNodeImport(key=item.id, kind=item.type, summary=item.name, topics=item.aliases) for item in artifact.entities)
        keys = {node.key for node in nodes}
        if any(edge.source_key not in keys or edge.target_key not in keys for edge in artifact.relationships):
            raise GraphMemoryValidationError("Graphiti artifact relationship references an unknown item")
        return GraphMemoryImportRequest(import_version=artifact.import_version, source="qqbot_sanitized", character_key=artifact.character_key, nodes=nodes, relationships=artifact.relationships, sensitive_fields_excluded=True, qq_identifiers_excluded=True)