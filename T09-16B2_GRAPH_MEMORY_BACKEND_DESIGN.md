# T09-16B2 Graph Memory Backend Design

## Artifact Contract

`GraphMemoryImportRequest` remains an allowlisted, character-scoped sanitized artifact. It accepts stable local keys, fixed node and relationship kinds, bounded summaries, and bounded topics. Unknown fields are rejected. Shared validation rejects sensitive markers and long numeric identifiers before either in-memory or Neo4j persistence.

## Context Provider Boundary

`GraphContextProvider` defines the small Dialogue Debug dependency: `context(character_key, query)`. It returns either no context or a bounded redacted projection containing only `source_marker`, node count, relationship count, and summaries.

`GraphMemoryService` implements this protocol and remains the default provider. `Neo4jGraphContextProvider` delegates to an explicit `Neo4jGraphMemoryRepository`; it does not expose the Neo4j driver or raw properties.

## Dialogue Debug Integration

`DialogueDebugService` accepts an optional graph context provider. Omitting it preserves existing in-memory behavior. Fixed QA remains first: a match returns before graph/provider work. On a miss, unavailable or empty graph context is represented as no graph context, while the existing LLM provider behavior remains unchanged.

## Neo4j Runtime Contract

The Neo4j repository performs character-partition replacement with parameterized Cypher and returns bounded topic-filtered summaries. The disposable test fixture uses a local operator-supplied image, a loopback-only port, no mounts, a temporary credential, and deterministic cleanup. Real repository import, re-import, isolation, redaction, and Dialogue Debug projection validation are PASS.

Historical graph migration remains `BLOCKED_EXPORT_REQUIRED`; no approved sanitized historical export exists. Production systems are not configured or contacted by this adapter.