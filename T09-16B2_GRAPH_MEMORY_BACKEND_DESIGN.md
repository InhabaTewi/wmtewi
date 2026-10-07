# T09-16B2 Graph Memory Backend Design

## Contract

`GraphMemoryImportRequest` is an allowlisted artifact contract:

- A character key identifies the isolated graph partition.
- Nodes accept only a stable local key, a fixed kind, a short summary, and short topics.
- Relationships accept only source key, target key, and an allowlisted relation.
- The source is the sanitized conversion path and both exclusion attestations must be true.
- Unknown fields are rejected.

Text is rejected when it contains sensitive field markers or long numeric identifiers. Relationship endpoints must exist in the submitted graph.

## Candidate Adapter

`GraphMemoryService` keeps a graph per character in process memory. Import replaces that character's prior graph atomically. Summary queries expose only bounded summaries, counts, and the marker `graph_memory`; they do not return raw artifacts or internal identifiers.

The adapter deliberately reports `in_memory_candidate_only`. It makes no network connection and has no Neo4j fallback configuration.

## API

- `POST /admin/graph-memory/import`
- `GET /admin/graph-memory/{character_key}`

Both require an authenticated administrator. The query supports an optional topic filter and returns a bounded safe projection.

## Future Neo4j Adapter Requirements

An approved future adapter must provide an explicit repository interface, allowlisted configuration injection, disposable integration tests, character-scoped Cypher parameters, transaction-safe import, and safe graph projections. It must not obtain settings from legacy runtime files or infer any production endpoint.

Required tests include import, query by character/topic/entity, selected-character isolation, rejection of prohibited artifact content, redacted projection, and clean failure when unavailable.