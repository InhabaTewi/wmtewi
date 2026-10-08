# T09-17 Legacy Inaba Data Migration Design

## Decision Boundary

This design covers a read-only legacy export, isolated persistent-graph dry-run, and a later separately authorized production import. It does not authorize a production Core/Web cutover, production Neo4j deployment, or production data write.

Legacy account, group, and user identifiers are low-risk migration data. Credential material remains excluded from every export, report, checksum manifest, and import payload.

## Source Inventory

| Legacy source | Observed records | Target domain | Proposed handling |
| --- | ---: | --- | --- |
| Character cards | 3 | Character cards and revisions | Convert each card into the target character-card write model; preserve user-visible card fields and unknown non-credential metadata |
| Dialogue state | 4 top-level sections | Card bindings and shared dialogue configuration | Convert only approved default/binding fields; do not import provider credentials or endpoint values |
| Memory atoms | 94 | Memory atoms | Convert to portable memory-import records with deterministic stable identifiers and mapped semantic types |
| Dialogue turns | 36 | Sessions and messages | Add a dedicated importer with deterministic session/message identities; import only after a target-user mapping policy is approved |
| Dialogue traces | 10 | Trace/audit evidence | Preserve as provenance-only migration evidence by default; no direct production trace import until target schema mapping is implemented |
| Memory traces | 29 | Memory provenance | Preserve as provenance-only migration evidence by default |
| Legacy Graphiti source | Count unknown | Persistent graph memory | Export through a dedicated read-only exporter, transform to Graphiti-style artifact, then rehearse against isolated Neo4j |

## Mapping Rules

### Character Cards

1. Map `card_id`, display fields, prompts, greetings, tags, examples, non-credential extensions, and non-credential metadata into the target character-card write contract.
2. Generate an initial target revision with migration provenance.
3. Do not automatically publish, set a debug default, set a bot default, or create scope bindings in production.
4. Preserve source identifiers only inside the data-disk artifact and migration ledger, not user-facing reports.

### Memory Atoms

1. Map legacy semantic types into target memory types using a versioned table:
   `preference`, `stable_fact`, `relationship`, `promise`, `state_change`, `plot_point`, and `episodic_summary` map directly; unsupported types are reported and skipped.
2. Derive deterministic UUIDv5 values from the legacy atom identity and migration namespace so reruns are idempotent.
3. Map scope, source, timestamps, confidence, importance, validity, replacement lineage, subject, object, and content when valid.
4. Use `source_runtime_mode=import`; never infer confirmation. Preserve a legacy confirmed state only when it is explicitly represented.
5. Import supersession parents before children. Report conflicts by count and stable migration key, never by sensitive content.

### Sessions, Messages, and Traces

1. Implement a dedicated importer before dry-run; there is no current general legacy session/message importer.
2. Use deterministic IDs and a migration ledger so partial runs can be replayed safely.
3. Require an explicit target-user mapping policy before production import. Low-risk identifiers may be retained in source artifacts, but must not grant authentication or administrator roles.
4. Keep raw traces as data-disk provenance by default. Importing them into target audit tables requires a separate schema-compatible design and dry-run.

### Persistent Graph Memory

1. Use the T09-16E Neo4j runtime only after a production service exists and normal Core has explicit graph configuration.
2. Export legacy Graphiti data read-only with a dedicated process that reads managed configuration internally and never prints it.
3. Transform to the target Graphiti-style artifact and validate against an isolated persistent Neo4j instance first.
4. Require graph counts, query checks, source marker validation, and restart durability before production graph import.

## Credential Exclusion

The exporter must recursively omit fields whose keys indicate credentials and redact values that match credential or full-connection-string patterns. The filter applies to cards, state, atoms, turns, traces, graph records, and provenance metadata.

The exporter may retain low-risk account, group, and user identifiers. It must never use migration input to create login credentials, service credentials, or elevated user roles.

## Artifact Layout

All migration artifacts are created beneath `/mnt/data/inaba-t09-16e/`:

| Directory | Content |
| --- | --- |
| `export/t09-17/` | Read-only sanitized source artifacts and checksum manifest |
| `import/t09-17/` | Normalized target artifacts, validation report, and conflict report |
| `reports/t09-17/` | Public-safe counts, provenance summary, and dry-run report |
| `rollback/t09-17/` | Run ledger and target-side IDs required for an approved rollback decision |

## Dry-Run Procedure

1. Verify the production backup remains valid and no production import target is selected.
2. Export each legacy source read-only into the data-disk export directory.
3. Run the recursive credential filter and write only sanitized artifacts.
4. Compute checksums and a provenance manifest containing source path labels, counts, mapping version, and timestamps.
5. Transform artifacts into target contracts.
6. Start isolated PostgreSQL and persistent Neo4j test services on loopback-only ports with data directories beneath the data disk.
7. Apply target migrations only to the isolated PostgreSQL service.
8. Import cards, memory atoms, sessions/messages when their importer exists, and graph artifacts into isolated services.
9. Verify idempotent re-run behavior, counts, conflicts, graph queries, Dialogue Debug graph context, Fixed QA precedence, and credential leakage scan.
10. Emit `T09-17_LEGACY_MIGRATION_DRYRUN_REPORT.md` with counts and checksums only.

## Production Import Gates

Production import is blocked until all gates pass:

1. Persistent production Neo4j service is deployed on the data disk with loopback-only exposure.
2. Production Core is configured for the explicit Neo4j runtime and its readiness check reports graph memory available.
3. Legacy exporter, card importer, memory importer, session/message importer, and graph transformer pass the isolated dry-run.
4. A fresh production backup, checksum verification, migration ledger, exact conflict policy, and rollback decision are approved.
5. Production import order is approved: cards, bindings/configuration, memories, sessions/messages, graph data, then optional trace provenance.
6. Post-import validation covers Core restart durability, graph query behavior, admin UI access, viewer chat-only access, and credential leakage.

## Frontend Authorization Policy

- Administrators can reach the Dialogue Lab and management routes through stable URLs and retain access to the existing admin API surface.
- Non-administrators remain chat-only in the UI and remain blocked by server-side admin dependencies.
- No UI change may bypass server-side confirmation, redaction, credential handling, or operation safety controls.

## Approval Point

This design requires review before implementing or running the T09-17 dry-run.