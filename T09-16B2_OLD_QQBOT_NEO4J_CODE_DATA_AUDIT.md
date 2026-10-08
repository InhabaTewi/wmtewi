# T09-16B2 Old qqBot Neo4j Code and Data Audit

## Scope and Safety

This audit read public source code and non-sensitive manifest filenames only. It did not start a service, connect to a graph database, open runtime configuration, inspect data directories, or read logs.

## Code Locations

| Source area | Function summary |
| --- | --- |
| `Services/memory_adapters.py` | `GraphitiAdapter` wraps the optional `graphiti_core` client. |
| `Services/graph_context.py` | Creates graph context from dialogue events and retrieves facts for a dialogue/card scope. |
| `Services/memory_runtime.py` | Contains the broader memory/relationship expansion path and graph-related integration symbols. |
| Dialogue/context modules | Reference graph-aware memory behavior and context construction. |
| Web configuration surface | Exposes a graph-context enablement control, without defining the graph schema. |

## Logical Graph Model

The legacy source does not define an application-owned Neo4j label/relationship schema or standalone Cypher files. Instead it delegates extraction and storage to Graphiti.

- Import unit: an episode with a name, message body, source description, and reference time.
- Partition: a generated group key from a logical scope and optional card key.
- Query unit: Graphiti facts returned for a query and group key.
- Returned metadata: fact identifier, fact text, optional validity time, and source/target node references.
- Lifecycle: add, update/upsert, delete, search facts, and retrieve recent episodes.

Node labels and relationship semantics are therefore Graphiti-generated, not stable legacy application constants. The new adapter's explicit allowlist is a deliberate application-owned replacement rather than a byte-for-byte schema migration.

## Import and Query Flow

`GraphContextProvider.write_graph_event` records a local trace and, when enabled, passes a dialogue-derived event into Graphiti as an episode. `search_graph_context` searches facts in the selected scope/card group. A relationship-context helper issues a relationship-oriented fact query for the same partition.

This establishes that graph memory is dialogue-derived, card-scoped, and query-time contextual. It does not establish the contents of any historic graph database.

## Character Source Assessment

The reviewed code accepts a selected card key at runtime. No static character-specific Neo4j artifact, Cypher seed file, or sanitized graph export was found outside excluded runtime-data paths. Consequently there is no identified safe static graph-data source for the named character in this audit.

## Sensitive Exclusion Result

- Environment/configuration references: present in source, not opened.
- Graph connection references: present in source, values not opened.
- Runtime identifiers or historical graph facts: not inspected.
- Migratable non-sensitive graph artifact: not found.

## Adapter Mapping Readiness

The audit is sufficient to map logical operations: episode import, group partitioning, fact search, recency retrieval, update, and delete. A real data migration remains blocked until an approved sanitized export contract exists; raw legacy graph data must not be used as an import source.