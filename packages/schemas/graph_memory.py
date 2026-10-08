from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GraphNodeImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    kind: Literal["Character", "Memory", "Preference", "Event", "Entity", "Topic", "Trait", "Alias"]
    summary: str = Field(min_length=1, max_length=512)
    topics: list[str] = Field(default_factory=list, max_length=12)


class GraphRelationshipImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    target_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    relation: Literal["HAS_MEMORY", "PREFERS", "RELATED_TO", "PARTICIPATED_IN", "MENTIONS", "HAS_TRAIT", "ALIAS_OF", "KNOWS", "ASSOCIATED_WITH"]


class GraphMemoryImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    import_version: str = Field(min_length=1, max_length=64)
    source: Literal["qqbot_sanitized"]
    character_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    nodes: list[GraphNodeImport] = Field(min_length=1, max_length=128)
    relationships: list[GraphRelationshipImport] = Field(default_factory=list, max_length=256)
    sensitive_fields_excluded: Literal[True]
    qq_identifiers_excluded: Literal[True]


class GraphMemorySummaryRead(BaseModel):
    character_key: str
    node_count: int
    relationship_count: int
    summaries: list[str]
    source_marker: Literal["graph_memory"]
    adapter_status: Literal["in_memory_candidate_only", "neo4j"]


class GraphitiItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    summary: str = Field(min_length=1, max_length=512)
    topics: list[str] = Field(default_factory=list, max_length=12)
    entity_ids: list[str] = Field(default_factory=list, max_length=24)
    redacted_metadata: dict[str, str] = Field(default_factory=dict, max_length=12)


class GraphitiEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    name: str = Field(min_length=1, max_length=256)
    type: Literal["Character", "Entity", "Topic", "Trait", "Alias"]
    aliases: list[str] = Field(default_factory=list, max_length=12)
    redacted_metadata: dict[str, str] = Field(default_factory=dict, max_length=12)


class GraphitiStyleGraphImportDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")
    import_version: str = Field(min_length=1, max_length=64)
    source_system: Literal["qqbot_graphiti"]
    character_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    exported_at: str = Field(min_length=1, max_length=64)
    sensitive_fields_excluded: Literal[True]
    qq_identifiers_excluded: Literal[True]
    episodes: list[GraphitiItem] = Field(default_factory=list, max_length=128)
    facts: list[GraphitiItem] = Field(default_factory=list, max_length=256)
    entities: list[GraphitiEntity] = Field(default_factory=list, max_length=128)
    relationships: list[GraphRelationshipImport] = Field(default_factory=list, max_length=256)
    source_mapping: list[str] = Field(default_factory=list, max_length=24)
    redaction_summary: str = Field(min_length=1, max_length=512)