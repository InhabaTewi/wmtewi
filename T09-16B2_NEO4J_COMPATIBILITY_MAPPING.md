# T09-16B2 Neo4j Compatibility Mapping

## Legacy Public Interface

The read-only legacy source review found a `GraphitiAdapter` around `graphiti_core`. Its public operations are:

- add an episode with name, content, source description, reference time, and group key;
- update or delete an episode;
- search facts within a group key;
- retrieve recent episodes within a group key.

The group key is composed from a logical scope and optional character-card key. The legacy source exposes Graphiti facts with source and target node identifiers plus an optional validity time. It does not declare a stable application-owned Neo4j label or relationship schema in the reviewed public code.

## New Candidate Correspondence

| Legacy concept | Candidate equivalent | Status |
| --- | --- | --- |
| Character-scoped group key | `character_key` graph partition | Partial |
| Graph facts | bounded node summaries and allowed relationships | Partial |
| Source and target nodes | `source_key` and `target_key` | Covered |
| Fact search | topic-filtered summary lookup | Partial |
| Relationship context | allowed relationship list | Partial |
| Episode storage | no equivalent | Missing |
| Fact validity time | no equivalent | Missing |
| Episode update/delete | import replacement only | Missing |
| Graphiti node identifiers | intentionally not exposed | Missing by design |
| Persistent graph backend | candidate in-memory only | Missing |

## Candidate Relationship Coverage

The candidate allowlist covers memory, preference, general association, participation, mention, trait, alias, acquaintance, and related-entity links. It does not reproduce Graphiti-generated relationship semantics because the reviewed legacy wrapper delegates extraction and schema generation to Graphiti.

## Required Follow-up

Implementing compatibility requires an approved Neo4j driver/runtime, a disposable Neo4j image, a defined application-owned schema, migration policy for graph facts/episodes, redacted projection rules, and end-to-end adapter tests. Until then the status is `BLOCKED_DEPENDENCY_REQUIRED`; the in-memory candidate adapter is not equivalent to Neo4j or Graphiti.