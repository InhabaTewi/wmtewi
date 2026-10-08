# Graphiti Compatibility Mapping

Graphiti episodes map to `Event` nodes, facts to `Memory` nodes, entities to `Entity`/`Topic`/`Trait`/`Alias` nodes, and graph links to the existing relationship allowlist. The candidate mapper partitions every import by character key and exposes only bounded summaries.

Synthetic Graphiti artifact import, admin RBAC, and Dialogue Debug `graph_memory` projection are PASS. Fixed QA remains the first response path.

Historical graph migration is `BLOCKED_EXPORT_REQUIRED`: no approved sanitized historical artifact exists. Neo4j runtime validation is `BLOCKED_IMAGE_UNAVAILABLE`; disposable Neo4j tests are `NOT_RUN`.